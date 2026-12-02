# Yin Yang Dashboard

**An A-share trading desk tool that shows which stocks just passed a screen, when they first qualified, and which industry they belong to.**

I designed and built this desktop application around a question a trader can ask at the open: *What changed on my watchlist, and why?* The industry map shows where candidates are appearing. Selecting a region brings up its stocks and their first qualifying times. Required filters control admission to the list; optional scores never override a failed filter.

[See a five-minute example](#five-minutes-on-the-desk) · [Run the demo](#run-the-demo) · [Explore the engineering](docs/engineering.md) · [![Tests](https://github.com/jerryjiang7301-tech/yin-yang-dashboard/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/jerryjiang7301-tech/yin-yang-dashboard/actions/workflows/tests.yml)

![Desktop replay: a selected region on the 3D map at left and its qualifying stocks with their first-seen times in the center](docs/replay.png)

*From the V5.5 desktop app, using fictional securities. Left: select an industry region. Center: inspect its candidates. The column 首现 records the first qualifying observation, not the most recent refresh.*

## Five minutes on the desk

Take **SIM0049.SZ**, a fictional stock in the default replay. The example screen requires cumulative turnover **above CNY 100 million** and excludes special-treatment stocks. Its turnover is the only eligibility condition that changes between these two observations:

| Replay time | Cumulative turnover | What the trader sees |
| :--- | ---: | :--- |
| 10:10 | CNY 99 million | Not yet on the candidate list. |
| 10:15 | CNY 104 million | Appears in its region with **10:15** as its first qualifying time. |

A later refresh can update turnover without overwriting that timestamp. This distinction lets a trader tell a **new arrival** from a stock that is simply **still on the list**. Neither event is a buy recommendation.

<details>
<summary><strong>Inside the rule editor: eligibility versus scoring</strong></summary>

![Two separate rule lists in the native desktop editor: required conditions above and optional scoring conditions below](docs/filters.png)

A required rule can keep a stock off the list. An optional rule can add a point, but cannot admit or exclude a stock. Missing inputs are marked for verification instead of being treated as a successful check. [Rule evaluation](board_engine.py) · [Tests for that distinction](test_aesthetic_layer.py)

</details>

## Run the demo

[Download the source ZIP](https://github.com/jerryjiang7301-tech/yin-yang-dashboard/archive/refs/heads/main.zip) and extract it, or clone this repository. From the project directory, on macOS with Python 3.12:

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python portfolio_demo.py
```

The interface is in Chinese. Open **04 模拟回放** (*Replay*) and click **播放模拟数据** (*Play demo*). Select a tile in the 3D map to inspect its stocks. **02 筛选层** (*Rule editor*) shows the required filters and optional scores side by side with their parameters.

**Scope:** 96 fictional stocks, 24 industries and 36 five-minute observations, with a break for the A-share lunch recess. No API key or account is needed. This is a source download, not an installer; the public GUI was tested on macOS. [Windows setup, test commands and offline limitations](docs/engineering.md#running-and-testing).
