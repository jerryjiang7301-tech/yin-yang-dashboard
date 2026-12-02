# Yin Yang Dashboard

An A-share-oriented desktop workspace for organizing industries, designing stock filters and monitoring emerging candidates. This portfolio edition uses the actual V5.5 PySide6 interface and a sanitized subset of its source, with an offline replay generated from fictional data.

![The desktop replay and 3D industry map with simulated instruments](docs/replay.png)

## The problem

A trading-support dashboard should help a user move from a broad industry view to a focused list without losing the reasons behind a result. It also needs to deal with missing fields, partial updates and data arriving at different times. This project explores that workflow with an interactive industry matrix, configurable rules and a separate scoring layer.

## What to explore

- **Industry classification:** place industries in a multi-stage matrix and view the Yang/Yin split in a 3D map.
- **Filter and scoring layers:** build an ordered set of rules; scoring conditions are kept separate from pass/fail filters. Unknown data is not silently treated as a pass.
- **Offline opening replay:** play a generated half-session of five-minute observations; candidates appear as fictional values cross the example threshold. Click the 3D map to inspect a region.
- **Layout transfer:** export and import a layout code. The code represents configuration, not encryption, and should not be used for secrets.
- **Data pipeline:** the source includes bounded concurrent batches and separate quote and metadata handling. The demo replay is synthetic and does not benchmark a provider.

![Filter and scoring layers](docs/filters.png)

## Run the offline demo

Requires Python 3.12 and a graphical desktop. The public edition was tested on macOS; Windows runtime has not yet been independently verified for this sanitized edition. Qt WebEngine requires graphics support. The application interface currently retains the original Chinese labels.

```bash
git clone https://github.com/jerryjiang7301-tech/market-data-quality-audit.git
cd market-data-quality-audit
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python portfolio_demo.py
```

On Windows, activate the environment with `.venv\Scripts\activate` and use `python` instead of `python3`. Open tab **04 模拟回放** and click **播放模拟数据** to start the replay. Tab **02 筛选层** contains the filter and scoring areas. Changing the rules can invalidate the confirmed demo setup; restart to restore it.

## Privacy and scope

The repository contains **no API tokens, real market-data database, personal layouts or broker accounts**. The example universe and replay are generated in code. Temporary configuration files are kept in an isolated temporary directory and removed on normal exit; replay frames are held in memory. An abnormal termination may leave temporary files for the operating system to clean up. The demo blocks its provider's credential access and Python HTTP requests. The retained provider adapter is source code only; real feeds and stock-detail charts are not verified or enabled in this demo.

The illustrative timestamps are not an exchange calendar, and the demo does not model real prices or investment outcomes. It is not a trading system or investment advice. This is a sanitized portfolio adaptation, not the packaged production application. The original interface is in Chinese; the README is in English.

## Code and tests

`main.py` and `board_workspace.py` implement the native workflow; `filter_engine.py`, `filter_store.py` and `board_engine.py` handle the filtering and scoring pipeline. `board_data.py` contains the batch-loading logic. `portfolio_demo.py` is the isolated entry point for this release and `demo_seed.py` generates its fictional universe.

```bash
QT_QPA_PLATFORM=offscreen python -m unittest test_portfolio_demo test_aesthetic_layer test_chart_data test_quote_concurrency test_volume_activity test_board_stats test_filter_v3 -v
```

The embedded 3D and chart components include third-party software. See the license files under `scene3d/` and `chart_assets/vendor/`.
