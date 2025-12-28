#!/usr/bin/env python3
from __future__ import annotations

import argparse
import math
import random
import statistics
from dataclasses import dataclass


@dataclass(frozen=True)
class Inputs:
    years: int
    sims: int
    seed: int

    cash: float
    rent_monthly: float
    home_price: float

    buy_closing_cost_pct: float
    sell_cost_pct: float

    hoa_monthly: float
    maintenance_annual_pct: float
    home_insurance_annual: float
    property_tax_rate: float
    property_tax_annual: float
    homestead_exemption: float

    washer_dryer_one_time: float

    renters_insurance_annual: float

    rent_inflation_annual: float
    home_appreciation_annual: float
    inflation_annual: float

    etf_return_annual: float
    etf_vol_annual: float

    etf_crash_prob_annual: float
    etf_crash_drawdown: float
    etf_crash_max_events: int

    home_vol_annual: float
    corr_home_etf: float

    monthly_budget_mode: str


def _monthly_log_params_from_arithmetic(r_annual: float, vol_annual: float) -> tuple[float, float]:
    """
    Convert an annual arithmetic expected return and annual volatility into
    a monthly lognormal model for (1+R_m).

    We treat vol_annual as the standard deviation of annual log returns.
    """
    if vol_annual < 0:
        raise ValueError("vol_annual must be >= 0")
    if r_annual <= -1:
        raise ValueError("etf_return_annual must be > -1")

    # If the user gives an arithmetic expected return, approximate the
    # corresponding annual log-mean as ln(1+r) - 0.5*sigma^2, then scale to month.
    sigma_a = vol_annual
    mu_a = math.log1p(r_annual) - 0.5 * sigma_a * sigma_a

    mu_m = mu_a / 12.0
    sigma_m = sigma_a / math.sqrt(12.0)
    return mu_m, sigma_m


def _monthly_log_params_from_geometric(g_annual: float, vol_annual: float) -> tuple[float, float]:
    """
    Convert an annual geometric expected return (median-like) and annual volatility
    into monthly lognormal parameters for (1+R_m).
    """
    if vol_annual < 0:
        raise ValueError("vol_annual must be >= 0")
    if g_annual <= -1:
        raise ValueError("expected return must be > -1")
    sigma_a = vol_annual
    mu_a = math.log1p(g_annual)
    mu_m = mu_a / 12.0
    sigma_m = sigma_a / math.sqrt(12.0)
    return mu_m, sigma_m


def _cholesky_2x2(corr: float) -> tuple[tuple[float, float], tuple[float, float]]:
    if not (-1.0 <= corr <= 1.0):
        raise ValueError("corr must be between -1 and 1")
    # [[1, 0], [corr, sqrt(1-corr^2)]]
    return (1.0, 0.0), (corr, math.sqrt(max(0.0, 1.0 - corr * corr)))


def _percentiles(values: list[float], ps: list[float]) -> dict[float, float]:
    xs = sorted(values)
    n = len(xs)
    out: dict[float, float] = {}
    for p in ps:
        if n == 0:
            out[p] = float("nan")
            continue
        if p <= 0:
            out[p] = xs[0]
            continue
        if p >= 100:
            out[p] = xs[-1]
            continue
        k = (n - 1) * (p / 100.0)
        f = math.floor(k)
        c = math.ceil(k)
        if f == c:
            out[p] = xs[int(k)]
        else:
            d0 = xs[f] * (c - k)
            d1 = xs[c] * (k - f)
            out[p] = d0 + d1
    return out


def _fmt_money(x: float) -> str:
    sign = "-" if x < 0 else ""
    x = abs(x)
    return f"{sign}${x:,.0f}"


def simulate(inp: Inputs) -> dict[str, object]:
    months = inp.years * 12

    if inp.property_tax_annual < 0:
        raise ValueError("--property-tax-annual must be >= 0")
    if inp.property_tax_rate < 0:
        raise ValueError("--property-tax-rate must be >= 0")
    if not (0.0 <= inp.etf_crash_prob_annual <= 1.0):
        raise ValueError("--etf-crash-prob-annual must be between 0 and 1")
    if not (0.0 <= inp.etf_crash_drawdown < 1.0):
        raise ValueError("--etf-crash-drawdown must be in [0, 1)")
    if inp.etf_crash_max_events < 0:
        raise ValueError("--etf-crash-max-events must be >= 0")

    # Investment process (halal equity ETF)
    etf_mu_m, etf_sigma_m = _monthly_log_params_from_arithmetic(inp.etf_return_annual, inp.etf_vol_annual)
    etf_crash_prob_month = 1.0 - (1.0 - inp.etf_crash_prob_annual) ** (1.0 / 12.0) if inp.etf_crash_prob_annual > 0 else 0.0

    # Home price process (still uncertain; model as a noisy appreciation rate)
    home_mu_m, home_sigma_m = _monthly_log_params_from_geometric(inp.home_appreciation_annual, inp.home_vol_annual)

    # Correlate shocks (optional)
    (a11, a12), (a21, a22) = _cholesky_2x2(inp.corr_home_etf)

    # One-time buy costs
    buy_closing = inp.home_price * inp.buy_closing_cost_pct
    one_time_buy = buy_closing + inp.washer_dryer_one_time
    invest0_buy = inp.cash - inp.home_price - one_time_buy
    if invest0_buy < 0:
        raise ValueError(
            "Not enough cash for this home_price + closing + washer/dryer. "
            f"Need {_fmt_money(-invest0_buy)} more, or lower --home-price / --buy-closing-cost-pct."
        )

    # One-time rent costs (none modeled). You still invest all cash in rent scenario.
    invest0_rent = inp.cash

    # Determine a budget rule for "invest the difference"
    # - max: assume you can afford the higher monthly housing outlay, invest the difference in the cheaper option.
    # - rent: treat rent as the fixed budget; if ownership costs exceed rent, you do NOT invest negative amounts.
    # - own: treat ownership costs as the fixed budget; rent invests savings vs ownership (matches your note).
    budget_mode = inp.monthly_budget_mode
    if budget_mode not in {"max", "rent", "own"}:
        raise ValueError("--monthly-budget-mode must be one of: max, rent, own")

    net_rent: list[float] = []
    net_buy: list[float] = []

    # If user provides property tax in dollars/year for the specific listing, convert to an effective rate
    # relative to the starting home price. We then apply that effective rate to (home_value - exemption).
    # (This keeps taxes proportional to value, without modeling appraisal caps / exemptions in detail.)
    if inp.property_tax_annual > 0:
        effective_tax_rate = inp.property_tax_annual / inp.home_price
    else:
        effective_tax_rate = inp.property_tax_rate

    for s in range(inp.sims):
        rng = random.Random(inp.seed + s)

        rent = inp.rent_monthly
        home_value = inp.home_price
        inv_rent = invest0_rent
        inv_buy = invest0_buy
        etf_crash_events = 0

        for m in range(months):
            # Correlated standard normals
            z1 = rng.gauss(0.0, 1.0)
            z2 = rng.gauss(0.0, 1.0)
            z_etf = a11 * z1 + a12 * z2
            z_home = a21 * z1 + a22 * z2

            # Apply monthly returns
            etf_gross = math.exp(etf_mu_m + etf_sigma_m * z_etf)
            home_gross = math.exp(home_mu_m + home_sigma_m * z_home)

            # Optional "bubble pop" style jump risk (fat tail) on the ETF.
            if etf_crash_prob_month > 0 and etf_crash_events < inp.etf_crash_max_events:
                if rng.random() < etf_crash_prob_month:
                    etf_gross *= (1.0 - inp.etf_crash_drawdown)
                    etf_crash_events += 1

            inv_rent *= etf_gross
            inv_buy *= etf_gross
            home_value *= home_gross

            # Costs this month
            # Property taxes approximated from (home value - homestead exemption) * rate / 12
            taxable = max(0.0, home_value - inp.homestead_exemption)
            prop_tax_m = taxable * effective_tax_rate / 12.0
            insurance_m = inp.home_insurance_annual / 12.0
            maintenance_m = (home_value * inp.maintenance_annual_pct) / 12.0

            own_monthly_cost = prop_tax_m + insurance_m + maintenance_m + inp.hoa_monthly

            if m % 12 == 0 and m > 0:
                rent *= (1.0 + inp.rent_inflation_annual)

            rent_total_monthly = rent + (inp.renters_insurance_annual / 12.0)

            # Budget rule and investing the difference
            if budget_mode == "max":
                budget = max(rent_total_monthly, own_monthly_cost)
            elif budget_mode == "rent":
                budget = rent_total_monthly
            else:  # "own"
                budget = own_monthly_cost

            inv_rent += max(0.0, budget - rent_total_monthly)
            inv_buy += max(0.0, budget - own_monthly_cost)

        # Liquidation values at horizon
        home_net = home_value * (1.0 - inp.sell_cost_pct)
        net_rent.append(inv_rent)
        net_buy.append(inv_buy + home_net)

    # Inflate-adjust to "real" dollars, if requested
    real_factor = (1.0 + inp.inflation_annual) ** inp.years
    net_rent_real = [x / real_factor for x in net_rent]
    net_buy_real = [x / real_factor for x in net_buy]

    diff = [b - r for b, r in zip(net_buy, net_rent)]
    diff_real = [b - r for b, r in zip(net_buy_real, net_rent_real)]

    prob_buy_wins = sum(1 for d in diff if d > 0) / len(diff)

    ps = [10, 25, 50, 75, 90]
    return {
        "inputs": inp,
        "nominal": {
            "rent": _percentiles(net_rent, ps),
            "buy": _percentiles(net_buy, ps),
            "diff_buy_minus_rent": _percentiles(diff, ps),
            "prob_buy_wins": prob_buy_wins,
            "mean_rent": statistics.fmean(net_rent),
            "mean_buy": statistics.fmean(net_buy),
        },
        "real": {
            "rent": _percentiles(net_rent_real, ps),
            "buy": _percentiles(net_buy_real, ps),
            "diff_buy_minus_rent": _percentiles(diff_real, ps),
            "mean_rent": statistics.fmean(net_rent_real),
            "mean_buy": statistics.fmean(net_buy_real),
        },
        "initials": {
            "invest0_rent": invest0_rent,
            "invest0_buy": invest0_buy,
            "one_time_buy": one_time_buy,
        },
    }


def _print_report(result: dict[str, object]) -> None:
    inp: Inputs = result["inputs"]  # type: ignore[assignment]
    initials = result["initials"]  # type: ignore[assignment]
    nominal = result["nominal"]  # type: ignore[assignment]
    real = result["real"]  # type: ignore[assignment]

    def pctl_block(title: str, pct: dict[float, float]) -> None:
        print(title)
        for p in [10, 25, 50, 75, 90]:
            print(f"  p{int(p):02d}: {_fmt_money(pct[p])}")

    print("Inputs")
    print(f"  Horizon: {inp.years} years, {inp.sims:,} sims")
    print(f"  Cash: {_fmt_money(inp.cash)}")
    print(f"  Rent: {_fmt_money(inp.rent_monthly)}/mo, rent inflation {inp.rent_inflation_annual:.1%}/yr")
    print(f"  Renters insurance: {_fmt_money(inp.renters_insurance_annual)}/yr")
    print(f"  Home price: {_fmt_money(inp.home_price)} (cash), appreciation {inp.home_appreciation_annual:.1%}/yr")
    if inp.property_tax_annual > 0:
        print(f"  Property tax (starting): {_fmt_money(inp.property_tax_annual)}/yr (modeled proportional to home value)")
    else:
        print(f"  Property tax rate: {inp.property_tax_rate:.2%}/yr (effective)")
    print(f"  Home insurance: {_fmt_money(inp.home_insurance_annual)}/yr, maintenance {inp.maintenance_annual_pct:.1%}/yr, HOA {_fmt_money(inp.hoa_monthly)}/mo")
    print(f"  Buy closing: {inp.buy_closing_cost_pct:.1%}, sell cost: {inp.sell_cost_pct:.1%}, washer/dryer: {_fmt_money(inp.washer_dryer_one_time)}")
    print(f"  ETF (HLAL/SPUS-like): return {inp.etf_return_annual:.1%}/yr, vol {inp.etf_vol_annual:.1%}/yr")
    if inp.etf_crash_prob_annual > 0 and inp.etf_crash_max_events > 0:
        print(f"  ETF crash risk: {inp.etf_crash_prob_annual:.1%}/yr chance of -{inp.etf_crash_drawdown:.0%} (max events: {inp.etf_crash_max_events})")
    print(f"  Home vol: {inp.home_vol_annual:.1%}/yr, corr(home,ETF): {inp.corr_home_etf:.2f}")
    print(f"  Inflation for 'real' dollars: {inp.inflation_annual:.1%}/yr")
    print(f"  Monthly budget mode: {inp.monthly_budget_mode}")
    print()

    print("One-time buy cashflow")
    print(f"  Closing + washer/dryer: {_fmt_money(initials['one_time_buy'])}")  # type: ignore[index]
    print(f"  Invested at start if you buy: {_fmt_money(initials['invest0_buy'])}")  # type: ignore[index]
    print(f"  Invested at start if you rent: {_fmt_money(initials['invest0_rent'])}")  # type: ignore[index]
    print()

    print("Results (Nominal $)")
    pctl_block("  Rent + invest net worth", nominal["rent"])  # type: ignore[index]
    pctl_block("  Buy (cash) net worth", nominal["buy"])  # type: ignore[index]
    pctl_block("  Difference (buy - rent)", nominal["diff_buy_minus_rent"])  # type: ignore[index]
    print(f"  P(buy beats rent): {nominal['prob_buy_wins']:.1%}")  # type: ignore[index]
    print(f"  Mean rent: {_fmt_money(nominal['mean_rent'])} | mean buy: {_fmt_money(nominal['mean_buy'])}")  # type: ignore[index]
    print()

    print("Results (Real $, inflation-adjusted)")
    pctl_block("  Rent + invest net worth (real)", real["rent"])  # type: ignore[index]
    pctl_block("  Buy (cash) net worth (real)", real["buy"])  # type: ignore[index]
    pctl_block("  Difference (buy - rent) (real)", real["diff_buy_minus_rent"])  # type: ignore[index]
    print(f"  Mean rent (real): {_fmt_money(real['mean_rent'])} | mean buy (real): {_fmt_money(real['mean_buy'])}")  # type: ignore[index]


def parse_args() -> Inputs:
    p = argparse.ArgumentParser(
        description="Monte Carlo compare: buy a home with cash vs rent + invest cash (halal equity ETF)."
    )
    p.add_argument("--years", type=int, default=15)
    p.add_argument("--sims", type=int, default=20000)
    p.add_argument("--seed", type=int, default=7)

    p.add_argument("--cash", type=float, default=350_000)
    p.add_argument("--rent-monthly", type=float, default=2200)
    # Default below cash so closing costs + washer/dryer fit within ~350k.
    p.add_argument("--home-price", type=float, default=340_000)

    p.add_argument("--buy-closing-cost-pct", type=float, default=0.02)
    p.add_argument("--sell-cost-pct", type=float, default=0.06)

    p.add_argument("--hoa-monthly", type=float, default=100)
    p.add_argument("--maintenance-annual-pct", type=float, default=0.01)
    p.add_argument("--home-insurance-annual", type=float, default=4500)
    p.add_argument("--property-tax-rate", type=float, default=0.024)
    p.add_argument(
        "--property-tax-annual",
        type=float,
        default=0.0,
        help="If set > 0, overrides --property-tax-rate using (property_tax_annual / home_price) as the effective rate.",
    )
    p.add_argument("--homestead-exemption", type=float, default=0.0)

    p.add_argument("--washer-dryer-one-time", type=float, default=1500)

    p.add_argument("--renters-insurance-annual", type=float, default=120)

    p.add_argument("--rent-inflation-annual", type=float, default=0.03)
    p.add_argument("--home-appreciation-annual", type=float, default=0.03)
    p.add_argument("--inflation-annual", type=float, default=0.025)

    p.add_argument("--etf-return-annual", type=float, default=0.07)
    p.add_argument("--etf-vol-annual", type=float, default=0.18)
    p.add_argument(
        "--etf-crash-prob-annual",
        type=float,
        default=0.0,
        help="Annual probability of an extra ETF crash 'jump' (fat-tail). 0 disables.",
    )
    p.add_argument(
        "--etf-crash-drawdown",
        type=float,
        default=0.5,
        help="ETF crash size as a fraction (0.5 means -50%%). Only used if crash prob > 0.",
    )
    p.add_argument(
        "--etf-crash-max-events",
        type=int,
        default=1,
        help="Max number of ETF crash events over the entire horizon per simulation (0 disables).",
    )

    p.add_argument("--home-vol-annual", type=float, default=0.06)
    p.add_argument("--corr-home-etf", type=float, default=0.25)

    p.add_argument(
        "--monthly-budget-mode",
        choices=["max", "rent", "own"],
        default="max",
        help="How to define the 'budget' used to invest monthly savings: "
             "own (rent invests vs owning), rent (owning invests vs rent), max (cheaper option invests).",
    )

    a = p.parse_args()
    return Inputs(
        years=a.years,
        sims=a.sims,
        seed=a.seed,
        cash=a.cash,
        rent_monthly=a.rent_monthly,
        home_price=a.home_price,
        buy_closing_cost_pct=a.buy_closing_cost_pct,
        sell_cost_pct=a.sell_cost_pct,
        hoa_monthly=a.hoa_monthly,
        maintenance_annual_pct=a.maintenance_annual_pct,
        home_insurance_annual=a.home_insurance_annual,
        property_tax_rate=a.property_tax_rate,
        property_tax_annual=a.property_tax_annual,
        homestead_exemption=a.homestead_exemption,
        washer_dryer_one_time=a.washer_dryer_one_time,
        renters_insurance_annual=a.renters_insurance_annual,
        rent_inflation_annual=a.rent_inflation_annual,
        home_appreciation_annual=a.home_appreciation_annual,
        inflation_annual=a.inflation_annual,
        etf_return_annual=a.etf_return_annual,
        etf_vol_annual=a.etf_vol_annual,
        etf_crash_prob_annual=a.etf_crash_prob_annual,
        etf_crash_drawdown=a.etf_crash_drawdown,
        etf_crash_max_events=a.etf_crash_max_events,
        home_vol_annual=a.home_vol_annual,
        corr_home_etf=a.corr_home_etf,
        monthly_budget_mode=a.monthly_budget_mode,
    )


def main() -> None:
    inp = parse_args()
    result = simulate(inp)
    _print_report(result)


if __name__ == "__main__":
    main()
