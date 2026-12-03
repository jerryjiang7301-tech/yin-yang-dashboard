# Yin Yang Dashboard <img align="right" src="docs/yin-yang.svg" width="40" height="40" alt="Black and white yin-yang logo">

**An A-share desktop monitor for one question at the open: which stocks just passed my screen?**

After talking with traders about how they monitor the open, I independently designed and built this dashboard around one distinction: a stock that has **just qualified** is not the same as one that is **still on the list**. Select a region to see the difference, or rewind the replay to inspect what was visible at the time.

[See a five-minute example](#five-minutes-on-the-desk) · [Run the demo](#run-the-demo) · [Three engineering decisions I made](docs/engineering.md#three-decisions-i-made) · [![Tests](https://github.com/jerryjiang7301-tech/yin-yang-dashboard/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/jerryjiang7301-tech/yin-yang-dashboard/actions/workflows/tests.yml)

![25-second native desktop walkthrough: select Upstream, follow SIM0049 from CNY 99m to 104m, then rewind to before it qualified](docs/desk-replay.gif)

*Recorded in the desktop app with fictional quotes. At 10:15 Shanghai time, watch the centre table: SIM0049 changes from Watching to New. Its first-seen timestamp stays at 10:15 as prices update.*

## Five minutes on the desk

Take **SIM0049.SZ**, a fictional stock in the default replay. The example screen requires cumulative turnover **above CNY 100 million** and excludes special-treatment stocks. Its turnover is the only eligibility condition that changes between these two observations:

| Replay time | Cumulative turnover | What the trader sees |
| :--- | ---: | :--- |
| 10:10 | CNY 99 million | Visible on the watchlist. Not yet qualified. |
| 10:15 | CNY 104 million | Marked **New**. First seen: **10:15**. |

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

The demo opens in **English**. Click a region (or choose it from the menu), select a stock, and play or step through the session. Change the turnover gate and click **Apply screen** to start a fresh replay under the new rule. The right-hand charts show simulated intraday bars and daily candles; the current day is never filled in ahead of the clock.

Switch to **中文** for the original desktop workspace, including the full rule editor. In **04 模拟回放**, click **播放模拟数据**, select a region and open **概念** to rank its stocks by how many selected concepts they share. This is tag overlap, not an investment score.

**Scope:** 96 fictional stocks, 24 industries and 36 five-minute observations, with a break for the A-share lunch recess. No API key or account is needed. This is a source download, not an installer; the public GUI was tested on macOS. [Windows setup, test commands and offline limitations](docs/engineering.md#running-and-testing).
