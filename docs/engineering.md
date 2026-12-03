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

## Three decisions I made

**1. Keep a first hit separate from the latest quote.** Overwriting a row on every refresh is fine for displaying price, but it erases the answer to "when did this first qualify?" I keyed the event by region and ticker and kept its first passing observation. During replay the table uses the event history at the selected time, not the final list. The [rewind test](../test_desk_replay.py) checks that the 10:15 hit disappears at 10:10 and that changing the threshold produces a different first hit.

**2. Separate admission from preference.** I gave mandatory rules and optional scores different jobs. A preferred characteristic can change a score, but it cannot put a stock on the list, and a missing input should not earn a point. The [rule tests](../test_aesthetic_layer.py) exercise the same stock with a passing, failing and unknown optional input.

**3. Let useful prices arrive before all the labels do.** Waiting for the slowest batch or every concept tag makes the whole board feel stale. I separated quote delivery from descriptive enrichment, bounded concurrent quote requests and kept missing tags distinct from a known empty list. The [adapter tests](../test_quote_concurrency.py) exercise partial delivery and failed batches; the [concept tests](../test_board_stats.py) check what a missing label means in the displayed counts.

**Follow one observation through the code.** Start at `start_demo_replay` in [the demo entry point](../portfolio_demo.py), which generates timestamped inputs. Then read `evaluate_tick` and `add_events` in [the board engine](../board_engine.py): the former evaluates what is true now; the latter preserves what happened first. Finally, `select_scene_scope` in [the native workspace](../board_workspace.py) links the map selection to the table.

## Running and testing

Use Python 3.12 on a graphical desktop with Qt WebEngine graphics support. On Windows, from the extracted source directory in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe portfolio_demo.py
```

Windows verification has three levels: the source test suite, an [automated check of the packaged GUI](../.github/workflows/windows-candidate.yml), and [manual acceptance on a physical PC](windows-check.md). The packaging workflow builds the offline entry point, extracts the resulting ZIP to a fresh directory, and launches that copy without Python on PATH. It checks both WebEngine render acknowledgements and the first-hit rewind before making a tester artifact available. A physical-device release is **pending**, not implied by either CI result.

On macOS or Linux with the virtual environment active, run the same test modules as CI:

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
