# OKX Agent AI

**A research lab for crypto trading strategies on OKX that cannot spend real money.**
Analysts propose, a deterministic risk gate decides, Freqtrade simulates, every decision is written down, and every strategy is measured against a baseline on data it was not tuned on.

[العربية](README.ar.md) · [Detailed manual (Arabic)](docs/MANUAL.ar.md) · [Lab notebook (Arabic)](docs/LAB-NOTEBOOK.md)

![The strategies page: every strategy measured against the baseline](docs/screenshots/strategies.png)

> **The honest result:** 18 strategies were built and 31 experiments recorded. **None shows an edge over the baseline that is distinguishable from chance after fees.** The value of this project is the method and the safety design, not a profitable strategy. Nothing here is financial advice.

## What it is

| | |
|---|---|
| Engine | [Freqtrade](https://www.freqtrade.io) 2026.11, dry-run only |
| Exchange | OKX spot, public market data only, no API keys |
| Pairs | BTC, ETH, SOL, XRP, DOGE, SHIB against USDT, one-hour candles |
| Language | Python 3.13, runs natively on Windows (no Docker) |
| Dashboard | FastAPI + plain JavaScript, Arabic (RTL) and English (LTR), bound to `127.0.0.1` |
| Tests | 693, run by one script together with the safety and configuration checks |

## How it works

```
OKX candles ──▶ analysts ──▶ gate ──▶ risk layer ──▶ Freqtrade (dry-run) ──▶ journal ──▶ measurement ──▶ dashboard
                propose      sizes     16 fixed rules   simulates             SQLite      experiments
                only         and asks  accept/refuse    the trade             every       registry
                                                                              decision
```

1. **Analysts** read the last 400 hours of candles and return a proposal: buy, sell or hold, with a confidence, a reason and the evidence. An analyst cannot place an order.
2. **The gate** (`okx_agent/gated.py`) is the only path to a purchase. Every strategy inherits from it and may define nothing but its analysts.
3. **The risk layer** (`okx_agent/risk.py`) applies 16 deterministic rules. No model, statistical or language, can override it.
4. **Freqtrade** simulates the accepted trade with pretend money.
5. **The journal** records every decision with its reason, accepted or refused, and every exit.
6. **Measurement tools** compare each strategy with the baseline and store the verdict in a registry that is never rewritten.

## Safety design

- `dry_run` is forced on twice: in the configuration and on the command line. A start script refuses to run if it finds a key, a secret or a live setting.
- No code path sends a real order. No trading API key is ever read.
- A kill switch stops every new purchase at once. Exits stay possible.
- A local file can only tighten the risk limits, never loosen them.
- A failure to write the journal never becomes a silent purchase: the system fails closed.
- Every local service listens on `127.0.0.1` only.

The risk limits in force: 50 USDT per trade, 2 open trades, 100 USDT total exposure, 5% stop loss, 10 USDT daily loss, 50 USDT drawdown, 12 hours of cooling down after a loss on the same coin, a smaller stake in a volatile market, and a cap on coins that move together.

![The risk page: the limits and how often each one refused a purchase](docs/screenshots/risk.png)

## How a strategy is judged

- **Kept-aside period.** Prices from 2026-05-19 onward are locked. Strategies are studied on 2024-01-17 to 2026-05-18 only. The locked period may be opened once per strategy, and only for one that first passes on the studied period.
- **After costs.** Every result is after fees and slippage: 0.4% for a round trip.
- **Against the baseline, on the same coins and hours.**
- **A confidence interval** on the mean trade, from resampling. An interval that includes zero is called what it is: possibly chance.
- **Without the best three trades**, and **quarter by quarter**, to see whether a result rests on a few lucky trades.
- **Look-ahead check.** A strategy that reads future candles is caught and marked.
- **A registry of experiments.** Each experiment has a number, a parent, the one change it tested and its verdict. Past verdicts are never edited.

![The experiments registry](docs/screenshots/experiments.png)

## Strategies and results

Studied period, six coins, pretend money, after costs. Baseline: experiment 25.

| Strategy | Idea | Trades | Result (USDT) | Verdict |
|---|---|---:|---:|---|
| `AgentSlowTrend` | Slow trend: breaks the week's high, leaves below the two-day low | 180 | +36.50 | **Baseline.** Mean trade between −0.08 and +0.53: may be chance |
| `TimeframeConsensus` | Baseline + agreement of closed four-hour candles | 164 | +36.13 | Equal to the baseline |
| `SlowTrendRanked` | Baseline + picking the surer candidate when seats are short | 179 | +39.22 | No clear difference |
| `EmaCrossDemo` | Teaching example: moving-average cross, behind the gate | 321 | +49.72 | No clear edge; larger drawdown, negative without its best 3 trades |
| `RegimeVolatility` | Baseline + market regime and volatility | 169 | +26.66 | Worse than the baseline |
| `SlowTrendML` | Baseline + a logistic model that may object | 114 | +13.61 | Worse; its stated confidence (85%) predicted nothing (39% won) |
| `PortfolioRanked` | Two analysts + picking by comparison | 439 | −18.60 | Fails |
| `SlowTrendTrail`, `SlowTrendTimed`, `SlowTrend4h` | Baseline with a trailing exit, a timed exit, four-hour candles | | | Worse than the baseline |
| `FundingTrend`, `BasisTrend` | Baseline + funding rate, + swap basis | | | No clear edge |
| `RegimeTrend`, `AgentCommittee` | Trend with a moving exit; a committee with a critic | | | No clear edge |
| `AgentStrategy`, `SqueezeBreakout`, `Portfolio` | The first rules; breakout after calm; both together | | | Fail |
| `AdviserTrend` | Baseline + a language model that may only object | | | Built and tested, never run with a real model |

Rows without figures were measured in earlier experiments; their numbers are in the [lab notebook](docs/LAB-NOTEBOOK.md).

One more finding: the trend analysts propose the same purchases 53% to 76% of the time. Several of them together are one opinion heard several times, not independent evidence.

## The dashboard

One local page in Arabic and English.

| | |
|---|---|
| ![Overview](docs/screenshots/overview.png) | ![Decisions](docs/screenshots/decisions.png) |
| **Overview:** what runs now and what needs attention | **Decisions:** every decision, with what the analyst saw |
| ![Behind the decision](docs/screenshots/insight.png) | ![Market and prices](docs/screenshots/market.png) |
| **Behind the decision:** candidates, analysts, risk, adviser, data quality, system health | **Market and prices:** the stored candles and their gaps |

![The overview in Arabic](docs/screenshots/overview-ar.png)

## The AI adviser

A language model can be attached to a strategy as an adviser with one power: to object to a purchase the rules proposed. It cannot propose, buy, raise a stake or a confidence, change a limit, or reach the exchange. Each answer is tied to the candle, the prompt version and the exact question it answered, and a stale or mismatched answer is rejected. A tool measures what its objections were worth against the same purchases made without it. It has not been run with a real model, so its value is **not measured**.

## Run it

Windows, Python 3.13 and [uv](https://docs.astral.sh/uv/). No keys are needed or accepted.

```powershell
git clone https://github.com/ALIbajlani/OKX-AGENT-BYKURDY.git OKX-Agent-Ai
cd OKX-Agent-Ai
uv venv --python 3.13 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.lock.txt
uv pip install --python .venv\Scripts\python.exe -r requirements-ml.txt

powershell -ExecutionPolicy Bypass -File scripts\validate.ps1     # safety, configuration, 693 tests
powershell -ExecutionPolicy Bypass -File scripts\dashboard.ps1    # http://127.0.0.1:8090
```

Studying a strategy as a numbered experiment:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\evaluate.ps1 --strategy SlowTrendRanked --parent 25 --change "what this one changes"
```

Every command is explained in the [manual](docs/MANUAL.ar.md) and in [AGENT-GUIDE.md](AGENT-GUIDE.md).

## Repository map

| Path | What it holds |
|---|---|
| `okx_agent/` | The gate, the risk layer, the journal, the measurement tools, the dashboard server |
| `user_data/strategies/` | The 18 strategies; each defines only its analysts |
| `dashboard/` | The local page |
| `tests/` | 693 tests |
| `scripts/` | One PowerShell script per task |
| `user_data/data/` | Historical OKX candles, funding rates and derived files used by the experiments |
| `user_data/experiments.sqlite` | The registry of experiments |
| `docs/` | The manual, the lab notebook, the audit and the next steps |

## Status

**Done**
- The safety contract, the gate and the 16-rule risk layer.
- Import of historical OKX data, with gap checks and a data fingerprint.
- Backtesting, the kept-aside split, the look-ahead check, confidence intervals, calibration and overlap measures.
- 18 strategies and 31 recorded experiments.
- The decision journal, with candidates that stepped aside and the facts of each decision.
- The adviser, bound to its decision, and the tool that measures it.
- The dashboard, including the six-section "Behind the decision" page.
- Paper trading, started and stopped from the dashboard.

**Open**
- A long paper-trading run compared with a backtest of the same hours. A first run of 96 minutes made no proposal, which says nothing either way.
- The adviser has never been measured with a real model.
- The candle length is fixed at one hour inside the gate and the risk layer, so faster strategies cannot be studied without changing both.
- Known gaps listed in [docs/NEXT-STEPS.md](docs/NEXT-STEPS.md) and the lab notebook.

## License and notices

- The code is under the [PolyForm Noncommercial License 1.0.0](LICENSE.md): free for research, study, teaching and any other noncommercial purpose.
- It depends on Freqtrade and other libraries, each under its own license. Third-party work adapted here is listed in [THIRD_PARTY.md](THIRD_PARTY.md).
- The market data in `user_data/data/` comes from OKX's public historical files and remains subject to OKX's terms.
- This is a research project with pretend money. It is not financial advice, and nothing in it is proof of future profit.
