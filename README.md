# Buy (cash) vs Rent + Invest (Halal ETF)

This is a small **Monte Carlo** model to compare:

- **Buy a home with cash** (no mortgage), paying taxes/insurance/HOA/maintenance
- **Rent** and invest the cash in a **halal equity ETF** (e.g. HLAL, SPUS)

It models:

- **Market volatility** (random ETF returns)
- **Home price uncertainty** (random home appreciation)
- **“Invest the difference”** monthly cashflow logic

## Quick start

```bash
python3 housing_vs_rent/calc.py
```

## Outputs (how to read results)

- **Nominal**: future dollars (not inflation-adjusted)
- **Real**: inflation-adjusted back to “today dollars” using `--inflation-annual`
- **p10/p25/p50/p75/p90**: percentiles across simulations
  - `p50` is the median outcome
  - `p10` is a pessimistic-but-plausible outcome (10% of sims are worse)
  - `p90` is an optimistic-but-plausible outcome (10% of sims are better)
- **P(buy beats rent)**: fraction of simulations where buy net worth > rent net worth at the horizon

## All knobs / parameters

Run `python3 housing_vs_rent/calc.py --help` to see defaults. Here’s what each flag does.

### Simulation controls

- `--years` (int): horizon length in years (e.g. `5`)
- `--sims` (int): number of Monte Carlo simulations (higher = smoother percentiles, slower)
- `--seed` (int): base RNG seed (same inputs + same seed => same results)

### Starting point

- `--cash` ($): starting cash available today (invested if renting; partially invested if buying)
- `--rent-monthly` ($/mo): current rent (inflated over time by `--rent-inflation-annual`)
- `--home-price` ($): purchase price (cash)

### Transaction costs / one-time items

- `--buy-closing-cost-pct` (fraction): buyer closing costs as % of purchase price (e.g. `0.02` = 2%)
- `--sell-cost-pct` (fraction): selling costs as % of home value at sale (e.g. `0.06` = 6%)
- `--washer-dryer-one-time` ($): one-time cost added only in buy scenario

### Rent-side recurring costs

- `--renters-insurance-annual` ($/yr): renters insurance added on top of rent

### Owner recurring costs (Houston-style inputs)

- `--hoa-monthly` ($/mo): HOA dues
- `--maintenance-annual-pct` (fraction): annual maintenance as % of current home value (rule-of-thumb is ~1%/yr)
- `--home-insurance-annual` ($/yr): homeowners insurance (set this to your quote)

#### Property tax (two ways; pick one)

- `--property-tax-annual` ($/yr): starting property tax for the listing (if > 0, overrides `--property-tax-rate`)
  - The script converts this into an effective rate: `property_tax_annual / home_price`
  - That effective rate is applied to `(home_value - homestead_exemption)` each month
- `--property-tax-rate` (fraction): effective annual property tax rate (used only if `--property-tax-annual 0`)
- `--homestead-exemption` ($): simplified as a flat reduction in taxable value (not a full Texas homestead model)

### Macro assumptions (inflation + growth)

- `--rent-inflation-annual` (fraction): annual rent increase rate (e.g. `0.10` = 10%/yr)
- `--home-appreciation-annual` (fraction): expected home appreciation (geometric)
- `--inflation-annual` (fraction): used only for converting Nominal -> Real results

### Halal equity ETF assumptions (returns + risk)

- `--etf-return-annual` (fraction): assumed long-run expected return (not a single-year performance)
- `--etf-vol-annual` (fraction): annual volatility (bigger = wider distribution of outcomes)

#### Optional “bubble pop” / crash (fat-tail) knobs

Adds a jump-drawdown event on top of normal monthly volatility.

- `--etf-crash-prob-annual` (0..1): annual probability a crash happens (0 disables)
- `--etf-crash-drawdown` (0..1): crash size (e.g. `0.50` means -50% applied instantly)
- `--etf-crash-max-events` (int): max crash events per simulation over the full horizon (`0` disables)

### Home price uncertainty + correlation

- `--home-vol-annual` (fraction): annual volatility of home values (uncertainty around appreciation)
- `--corr-home-etf` (-1..1): correlation between home and ETF shocks

### “Invest the difference” rule

This controls what monthly “budget” we assume you can spend on housing, and therefore how much the cheaper option invests.

- `--monthly-budget-mode max` (default): budget = `max(rent_total, own_cost)`, cheaper option invests the difference
- `--monthly-budget-mode rent`: budget = `rent_total`; owning invests if it’s cheaper than rent
- `--monthly-budget-mode own`: budget = `own_cost`; renting invests if it’s cheaper than owning

## Examples

### Worked example (your exact command + output)

Command:

```bash
python3 housing_vs_rent/calc.py --years 10 --sims 50000 --home-price 330000 --property-tax-annual 11530 --hoa-monthly 81.6667 --renters-insurance-annual 120 --home-insurance-annual 2500 --etf-return-annual 0.10 --rent-monthly 2400 --rent-inflation-annual 0.05
```

Output:

```
Inputs
  Horizon: 10 years, 50,000 sims
  Cash: $350,000
  Rent: $2,400/mo, rent inflation 5.0%/yr
  Renters insurance: $120/yr
  Home price: $330,000 (cash), appreciation 3.0%/yr
  Property tax (starting): $11,530/yr (modeled proportional to home value)
  Home insurance: $2,500/yr, maintenance 1.0%/yr, HOA $82/mo
  Buy closing: 2.0%, sell cost: 6.0%, washer/dryer: $1,500
  ETF (HLAL/SPUS-like): return 10.0%/yr, vol 18.0%/yr
  Home vol: 6.0%/yr, corr(home,ETF): 0.25
  Inflation for 'real' dollars: 2.5%/yr
  Monthly budget mode: max

One-time buy cashflow
  Closing + washer/dryer: $8,100
  Invested at start if you buy: $11,900
  Invested at start if you rent: $350,000

Results (Nominal $)
  Rent + invest net worth
  p10: $370,747
  p25: $524,916
  p50: $770,110
  p75: $1,128,918
  p90: $1,591,102
  Buy (cash) net worth
  p10: $548,061
  p25: $606,198
  p50: $680,444
  p75: $767,245
  p90: $861,286
  Difference (buy - rent)
  p10: -$766,558
  p25: -$382,761
  p50: -$93,943
  p75: $98,876
  p90: $217,864
  P(buy beats rent): 38.6%
  Mean rent: $901,145 | mean buy: $695,189

Results (Real $, inflation-adjusted)
  Rent + invest net worth (real)
  p10: $289,627
  p25: $410,064
  p50: $601,609
  p75: $881,909
  p90: $1,242,966
  Buy (cash) net worth (real)
  p10: $428,144
  p25: $473,561
  p50: $531,562
  p75: $599,370
  p90: $672,835
  Difference (buy - rent) (real)
  p10: -$598,834
  p25: -$299,013
  p50: -$73,388
  p75: $77,242
  p90: $170,195
  Mean rent (real): $703,973 | mean buy (real): $543,081
```

How to interpret this specific run:

- **Why renting often wins here:** with `--etf-return-annual 0.10`, the rent scenario starts by investing **$350k** immediately, while the buy scenario ties up most cash in the house (and also pays closing + future sell costs + property tax/HOA/maintenance/insurance). That tends to favor “rent + invest” over 10 years unless home appreciation is much higher than assumed or rent is much higher than ownership costs.
- **Median outcome:** `p50` of (buy − rent) is **-$93,943 nominal** (and **-$73,388 real**) => in the typical simulation, renting ends with higher net worth.
- **Tail risk / upside:** the rent path has much wider spread (ETF volatility). That’s why `p10` is relatively low but `p90` is much higher than buying. Buying looks tighter because a home with 3% expected appreciation + lower vol is a less volatile asset than an equity ETF.
- **Chance buy wins:** `P(buy beats rent) = 38.6%` means buying wins in ~39% of simulations under these assumptions.
- **Nominal vs real:** “Nominal” is raw future dollars. “Real” discounts those dollars by `--inflation-annual 0.025` so you can compare purchasing power in today’s terms.
- **Budget mode:** `--monthly-budget-mode max` assumes you can afford the higher monthly housing cost each month; whichever option is cheaper invests the difference.

### Your baseline (5-year horizon)

```bash
python3 housing_vs_rent/calc.py --years 5
```

### Use a specific home price and insurance quote

```bash
python3 housing_vs_rent/calc.py --years 5 --home-price 330000 --home-insurance-annual 2500
```

### Use listing property tax ($/yr) instead of an estimated rate

```bash
python3 housing_vs_rent/calc.py --years 5 --home-price 330000 --property-tax-annual 11530
```

### Rent increases 10% per year (aggressive rent-growth scenario)

```bash
python3 housing_vs_rent/calc.py --years 5 --rent-inflation-annual 0.10
```

### Make percentiles smoother (more simulations)

```bash
python3 housing_vs_rent/calc.py --years 5 --sims 100000
```

### Sensitivity: higher property tax rate

```bash
python3 housing_vs_rent/calc.py --years 5 --property-tax-rate 0.028
```

### Stress test: lower expected return + higher volatility

```bash
python3 housing_vs_rent/calc.py --years 5 --etf-return-annual 0.05 --etf-vol-annual 0.25
```

### “Bubble pop” stress: one crash event within the horizon (fat-tail)

```bash
python3 housing_vs_rent/calc.py --years 5 --etf-crash-prob-annual 0.10 --etf-crash-drawdown 0.50 --etf-crash-max-events 1
```

### Turn off crash modeling (pure lognormal volatility only)

```bash
python3 housing_vs_rent/calc.py --years 5 --etf-crash-prob-annual 0 --etf-crash-max-events 0
```

### Try a different “invest the difference” rule

```bash
python3 housing_vs_rent/calc.py --years 5 --monthly-budget-mode rent
python3 housing_vs_rent/calc.py --years 5 --monthly-budget-mode own
```

## Notes / simplifications (important)

- Cash buy only; no mortgage, no bonds.
- No taxes on ETF dividends/capital gains are modeled (tax-deferred vs taxable accounts can change results).
- No itemized deductions / SALT are modeled.
- No appraisal caps, homestead % caps, MUD/special assessments, flood insurance, or lumpy repairs are modeled.
- Property tax is applied monthly as `(home_value - homestead_exemption) * effective_rate`.
- Maintenance is proportional to home value; real life is lumpy.
- Selling is approximated with `--sell-cost-pct` only.
# rent-vs-buy-montecarlo
