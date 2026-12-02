# How the desk workflow works

[Back to the dashboard](../README.md)

The public replay uses the V5.5 desktop interface and its rule evaluator. The provider is replaced at the demo entry point; the replay is not a recording of a live session or a benchmark of the data service.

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
QT_QPA_PLATFORM=offscreen python -m unittest test_portfolio_demo test_aesthetic_layer test_chart_data test_quote_concurrency test_volume_activity test_board_stats test_filter_v3 -v
```

**Data boundary.** [The seed generator](../demo_seed.py) creates fictional securities. Replay frames stay in memory; the demo's isolated temporary configuration directory is removed on normal exit. A crash may leave temporary files. No personal layouts, account credentials or real market-data files are needed. Exported layout codes are readable configuration, not encrypted storage.

The replay does not cover exchange holidays, live feeds, real stock-detail charts or trading execution. Changes to the demo rules can invalidate the starting configuration; restarting restores it. Third-party notices are in [the 3D component](../scene3d/) and [the chart vendor directory](../chart_assets/vendor/).
