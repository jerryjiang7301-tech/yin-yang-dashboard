# Yin Yang Dashboard

An offline desktop demonstration of a trading-support workspace for monitoring an evolving market open and exploring an industry map. Built with Python, PySide6 and an embedded Three.js scene.

![Opening replay](docs/opening-replay.png)

## Why this exists

At the open, a trader needs a usable view quickly, even when some descriptive information is still unavailable. This demonstration shows a progressive interface: example prices appear in batches while concept labels arrive later. It also illustrates how an industry map can be reorganized and moved between installations using a portable layout code.

This repository is a **sanitized, simplified portfolio edition** inspired by my original desktop application. It includes an adapted version of its 3D visualization and an industry aggregation utility; the replay and simplified interface are built for this offline demo. It is not the original full application.

## Try it

Requires Python 3.12 and a graphical desktop. Tested locally on macOS; other platforms have not been verified. Qt WebEngine requires working graphics support.

```bash
git clone https://github.com/jerryjiang7301-tech/market-data-quality-audit.git
cd market-data-quality-audit
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m yinyang.app
```

Select US or CN, start the replay, choose a row to see its generated price path, or explore the **3D industry map**. The layout buttons export or import the demo's industry assignments. The `YYD1` layout format is specific to this demonstration and is not compatible with the original application. Layout codes are readable, not encrypted; do not use them for secrets.

![3D industry map](docs/industry-map.png)

## Design and implementation

- **Progressive display:** generated quotes and metadata are deliberately staged, so the interface can show partial information instead of waiting for every field. This is a simulation, not a network-performance benchmark.
- **Batching pattern:** `yinyang/batch.py` provides a separate bounded-concurrency helper which returns completed batches as they finish, deduplicates inputs, and reports failures. The offline replay itself is timer-driven and does not connect to a provider.
- **Interactive view:** the native table, generated price chart and embedded 3D map are linked to the same in-memory replay state. Demo Yang/Yin grouping uses the sign of the fictional price change only; it is not the original application's classification or a trading signal.
- **Portability:** a validated, versioned layout code transfers example industry assignments without a database. It does not contain credentials or real user layouts.
- **Tests:** cover replay staging, time sequence, the illustrated lunch break, validation of layout codes, batch completion and failure, and basic desktop interaction.

## Data and limitations

All symbols, prices and timestamps are fictional and generated in memory; they are not stored as a dataset or database. There are no market-data credentials, broker connections, real trades, customer data, proprietary strategy rules or real market files in this edition. The 180-minute sessions are illustrative US/CN examples, not an exchange calendar: holidays, exceptional closures, daylight-saving transitions and early closes are not implemented. Do not use this demo for trading or investment decisions.

## Tests

```bash
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
```

The embedded 3D component includes third-party software. See `yinyang/scene3d/LICENSE-three.txt` and `LICENSE-lucide.txt` for notices.
