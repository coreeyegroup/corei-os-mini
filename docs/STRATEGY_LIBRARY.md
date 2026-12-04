# Strategy library (0.71.0)

Every strategy formula of COREI-OS-MINI lives in one registry: 100 today (the 12 core signal formulas and 88 more), built
so that 1,000+ can be added without touching the rest of the platform. Owner decision DEC-114.

## Workflow

| Step | Where | What happens |
| --- | --- | --- |
| 1 Library | Strategies › Strategy library | Search and filter; read the equation, the value range and how to read it; try it on any instrument |
| 2 Signal | Signals › Signal library / board | "Add to the signal library": scored live on every collected instrument, researched (does it predict?) |
| 3 Strategy | Setup › Strategies (or "Create a draft strategy") | A version with SIGNAL_BLEND: weighted signals, entry and exit, filter gates |
| 4 Backtest | Strategies › Backtest | History with costs, on the same code |
| 5 Paper | Strategies › Runtime | Deployed in PAPER mode |
| 6 Approve | Setup › Strategies | Evidence profile and four-eyes approval |
| 7 Live | Deployments | LIVE only with risk limits, LIVE gates and order sending on |

The chart in My workspaces draws any formula, including pair, benchmark and VIX formulas against a second symbol.

Also (0.71.2): **My workspaces › desk › Processing › From the strategy library** adds any READY signal to a desk (reused
or created as `LIB_<FORMULA>_<TF>` with a draft version; the desk runs it once a Risk approver approves the version), and
the calculation-graph **Signal score** node offers every READY signal and filter. Warm-up (bars before the first value) is
measured per formula on the strategy's timeframe, and a formula with no value on that timeframe is refused.

## Architecture

```
trading/strategy_lib/
  __init__.py     registry: @strategy(...), REGISTRY, compute, params_of, catalogue, status
  series.py       shared maths (averages, ATR, RSI, regression, sessions, alignment)
  core_map.py     how the 12 core formulas (trading/signal_library.py) appear in the list
  trend.py  breakout.py  oscillators.py  reversion.py  volatility.py
  volume.py  levels.py  quant.py  relative.py  options.py      one family per file
tests/test_strategy_library.py   the contract every formula must meet
```

- `signal_library.LIBRARY` (every formula) is what strategies, backtests, the signal board, research and the chart use;
  `signal_library.KINDS` stays the 12 core formulas, whose calculation graphs are proven equal to the code.
- A formula is `fn(bars, params, ctx) -> list[None | (score, inputs)]`: one entry per bar, using only bars up to it.
- **Roles**: SIGNAL (−100 short … +100 long; drives a strategy), FILTER (+100 trend / expansion / risk-on, −100 range /
  compression / risk-off; gates a strategy), SIZING and PORTFOLIO (outputs in the inputs, score 0), STRUCTURE (an options
  structure; score = how favourable).
- **Data**: `bars`, `volume`, `intraday` are collected today. Others come in `ctx`: `second`, `third` (other symbols,
  aligned bar by bar), `universe`, `rates`, `macro`, `funding`, `depth`, `options`, `oi`. Without its data a formula
  returns None on every bar (status NEEDS_DATA): it can be read and tried on the chart, and is refused in strategies with
  the reason, until a collector supplies that data.

## Adding a strategy

```python
# backend/src/corei_os_mini/trading/strategy_lib/trend.py (or any new file in the package)
@strategy(no=101, code='MY_FORMULA', label='My formula', family='Trend', role='SIGNAL', markets='FX Idx',
          params={'period': (20, 2, 400)},                       # default, minimum, maximum
          equation='score = …', range='−100…+100', reading='positive = …; negative = …',
          price_lines=('my_line',))                              # outputs drawn on the price pane
def my_formula(bars, p, ctx):
    _, h, lo, c, _ = cols(bars)
    m = ema(c, p['period'])
    return score_rows(len(c), lambda i: None if m[i] is None else (100 * (c[i] - m[i]) / m[i], {'my_line': m[i]}))
```

That is all: it is discovered automatically, appears in every screen, and `tests/test_strategy_library.py` checks it
(complete description, parameters within their ranges, scores within −100…+100, finite outputs, determinism, no
look-ahead, no score without its data, price lines present). No test to write.

Rules:
- A code never changes its maths: changing it would change every strategy that uses it. Write a new code (`…_V2`).
- Numbers 1–100 follow the reference list; new formulas continue from 101.
- Scores are dimensionless analytics. Money, prices and quantities in orders stay exact decimals elsewhere.

Other ways to add strategies without code: a calculation graph (Signals › Signal graphs, Strategies › Calculation
graphs) or a SIGNAL_BLEND recipe of existing formulas.

## Next steps (proposals)

- Collectors for the NEEDS_DATA formulas: NSE option chain and futures OI (Upstox), interest rates, crypto funding,
  order-book depth. Each one turns its formulas READY with no change to the formulas.
- A second symbol in strategy runtime (pairs, relative strength, India VIX gate) — today on the chart and in research.
- Formula graphs for the 88 new formulas (today the 12 core ones have them).

## Research campaigns (0.99.0)

Open **Strategies → Research campaigns → New campaign**. Choose catalogue defaults, saved versions, or both. Pick the
universe, timeframes, UTC history bounds, and the day the holdout begins. Each campaign uses the instrument minimum
quantity and the starting capital you specify in each instrument’s quote currency. Dates and inputs are independent
of live deployment settings. One account can be selected to restrict the source. Automatic mode selects one
collected source per active instrument deterministically. A missing source produces a recorded blocked case.

The worker freezes rules and source mappings on submission. It freezes closed bars, the source policy, and a SHA-256
fingerprint as each instrument/timeframe group is committed. Results and the cursor commit together, so a process
restart rolls back only the in-flight group. Pause and resume work at group boundaries. Each group reuses the same
bars and feature calculations. Evaluator changes leave existing results readable and require a new campaign.
Install migration 069 using the standard deploy script. Set `COREI_RESEARCH=off` for a worker-free workstation.

Cost profiles vary by asset class and are editable before launch. The five scenarios are Near zero, Low, Typical,
High and Extreme. Spread is in basis points of price and is charged on buys. Fees and slippage are per side.
These estimates support ranking. A production execution check still needs the destination broker's terms and
fill characteristics. Older single-backtest records retain the metrics recorded by their original evaluator.

For each applicable signal or saved recipe, screening first evaluates all five scenarios. Typical and High must
both pass minimum closed trades, positive net P&L and maximum drawdown before the holdout is evaluated. The
holdout starts flat and uses the same frozen parameters. READY filters are exercised in an EMA baseline recipe
where compatible. Components without an executable setup, incompatible markets, and missing-data cases are
visible in the results. Use **Optimise** for walk-forward parameter searches for shortlisted saved recipes.

Use **Suggest portfolio** to propose up to five distinct instruments, ranked by their high-cost screening scores,
or select two to twelve qualified results yourself. Use **Compare portfolio** to save the comparison. It compares an equal-capital allocation of
held-out daily equity against standalone returns, in a single quote currency and timeframe, with one recipe per
instrument. It reruns each sleeve with its portion of starting capital, at minimum instrument quantity, and
refuses entries the sleeve cannot afford. Results include typical and high costs. Sleeves do not share profits
or borrow idle cash from one another. This model does not include leverage, currency conversion, or broker
execution competition. Portfolio selection uses existing campaign evidence; confirm the chosen allocation on fresh history.

A Risk approver can record a **Candidate for Paper** decision. **Create Paper draft** creates a separate,
instrument-scoped strategy and pins a backtest built from the frozen history. The draft opens in **Setup →
Strategies** for the normal evidence gate and approval. Review and draft creation place no orders and activate
no deployment. The destination account, order sizing, and Paper activation go through the existing workflow.
