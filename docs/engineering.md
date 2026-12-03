# How the desk workflow works

[Back to the dashboard](../README.md)

The English desk replay and original Chinese workspace share the rule evaluator, first-hit logic, 3D map and stock-chart renderer. The English desk exposes one adjustable turnover gate; it is not a translation of every advanced editor or a mirror of edits in the other workspace.

```mermaid
flowchart LR
    A[Synthetic quotes] --> B[Timestamped snapshots]
    B --> C[Required rules and optional scores]
    C --> D[First qualifying time by region and ticker]
    D --> E[Map and stock monitor at replay time]
    A --> F[Prior candles and partial current day]
    F --> E
```

| Design decision | Why it matters at the desk | Where to verify it |
| --- | --- | --- |
| Keep eligibility separate from scoring | A preferred characteristic should not quietly become a mandatory filter. An unknown input should not award a point. | [Tick evaluation](../board_engine.py) · [Scoring and region-isolation tests](../test_aesthetic_layer.py) |
| Record the first passing observation by region and ticker | A refresh should update the stock's current values without making it look newly discovered. | [Event insertion](../board_engine.py) · [Replay and candidate tests](../test_portfolio_demo.py) |
| Deliver completed quote batches without waiting for descriptive metadata | Prices can be useful before every label arrives. In the adapter test, a fake provider serves 1,000 symbols in batches of 200 with at most three requests in flight. A failed batch is not reported as a complete result. | [Quote adapter](../board_data.py) · [Concurrency and failure tests](../test_quote_concurrency.py) |
| Invalidate confirmations when upstream inputs change | An approved screen belongs to a particular universe, layout and rule set. It should not silently carry forward after those inputs change. | [Workflow fingerprints](../matrix_workflow.py) · [Per-region filter storage](../filter_store.py) |

**Follow one observation through the code.** Start at `start_demo_replay` in [the demo entry point](../portfolio_demo.py), which generates timestamped inputs. Then read `evaluate_tick` and `add_events` in [the board engine](../board_engine.py): the former evaluates what is true now; the latter preserves what happened first. Finally, `select_scene_scope` in [the native workspace](../board_workspace.py) links the map selection to the table.

## Running and testing

Use Python 3.12 on a graphical desktop with Qt WebEngine graphics support. On Windows, from the extracted source directory in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe portfolio_demo.py
```

The public GUI has been exercised on macOS; the Windows instructions are provided for convenience, not a claim of Windows validation. On macOS or Linux with the virtual environment active, run the same test modules as CI:

```bash
QT_QPA_PLATFORM=offscreen python -m unittest discover -v
```

**Data boundary.** [The seed generator](../demo_seed.py) creates fictional securities. Replay frames stay in memory; the demo's isolated temporary configuration directory is removed on normal exit. A crash may leave temporary files. No personal layouts, account credentials or real market-data files are needed. Exported layout codes are readable configuration, not encrypted storage.

The candles are generated in memory from fixed per-symbol seeds. The March 10 replay uses a finite set of prior weekdays, omitting the [2026 Spring Festival closure](https://www.sse.com.cn/disclosure/dealinstruc/closed/c/c_20251222_10802510.shtml); this fixture is not a general exchange calendar. Turnover is deliberately scripted to make the threshold example repeatable. No live feeds, order execution or backtest results are demonstrated. Third-party notices are in [the 3D component](../scene3d/) and [the chart vendor directory](../chart_assets/vendor/).

## What one screen refresh costs

Run `python benchmarks/screen_tick.py`. Each fixture uses non-ST and turnover rules on one synthetic snapshot per stock; exactly half qualify. The benchmark evaluates the rules and records first hits. Inputs are constructed before timing, with one warm-up and nine measured runs. Peak Python allocations are measured on a separate run so tracing does not distort the reported timings.

| Stocks | Median elapsed | Peak Python allocations |
| ---: | ---: | ---: |
| 100 | 0.95 ms | 0.10 MiB |
| 1,000 | 11.37 ms | 1.00 MiB |
| 5,000 | 55.36 ms | 5.01 MiB |

One run on an arm64 Mac, Darwin 23.0.0, Python 3.12.16. These are not GUI latency, process RSS, full-session playback speed or live-feed throughput.
