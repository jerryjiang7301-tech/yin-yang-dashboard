"""Bounded-memory full-universe replay using temporary, compressed minute batches."""
import json
import os
import sqlite3
import tempfile
import time
import zlib
from contextlib import closing
from pathlib import Path

from board_data import minutes, prepare, static_eligible_groups
from board_engine import replay_frames


def build_replay(groups, day, client, seed, progress=lambda *_: None, cancelled=lambda: False, batch_size=100, interval=5):
    tickers = list(dict.fromkeys(stock["ticker"] for group in groups for stock in group["stocks"]))
    fd, path = tempfile.mkstemp(prefix="matrix-replay-", suffix=".sqlite3")
    os.close(fd)
    before, missing, processed = client.volume, [], 0
    try:
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE frames (stamp TEXT NOT NULL, batch INTEGER NOT NULL, payload BLOB NOT NULL, PRIMARY KEY(stamp, batch)) WITHOUT ROWID")
            for offset in range(0, len(tickers), batch_size):
                if cancelled():
                    raise InterruptedError("回放已取消")
                batch = set(tickers[offset:offset + batch_size])
                subset = [{**group, "stocks": [stock for stock in group["stocks"] if stock["ticker"] in batch]} for group in groups]
                subset = [group for group in subset if group["stocks"]]
                for attempt in range(3):
                    try:
                        prepared = prepare(subset, day, client, seed, prune_static=True, scoring=True)
                        eligible = static_eligible_groups(subset, prepared["st"])
                        bars = minutes(eligible, day, client, interval=interval)
                        break
                    except RuntimeError:
                        if attempt == 2 or cancelled():
                            raise
                        time.sleep(attempt + 1)
                missing.extend(ticker for ticker, data in bars.items() if not data)
                frames = replay_frames(eligible, bars, prepared["history"], prepared["st"], day,
                                       score_book=prepared.get("score_book"), interval=interval)
                emerged = set()
                packed = []
                for frame in frames:
                    visible = []
                    for row in frame["rows"]:
                        key = (row["scope"], row["ticker"])
                        if row["status"] == "通过":
                            emerged.add(key)
                        if key in emerged:
                            visible.append(row)
                    payload = zlib.compress(json.dumps(visible, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode(), 1)
                    packed.append((frame["time"], offset // batch_size, payload))
                db.executemany("INSERT INTO frames VALUES (?, ?, ?)", packed)
                db.commit()
                processed += len(batch)
                progress(processed, len(tickers))
            stamps = [row[0] for row in db.execute("SELECT DISTINCT stamp FROM frames ORDER BY stamp")]
        return {"path": path, "stamps": stamps, "dataVol": client.volume - before,
                "missing": len(missing), "missing_tickers": missing, "processed": processed}
    except BaseException:
        Path(path).unlink(missing_ok=True)
        raise


class ReplayStore:
    def __init__(self, path, stamps):
        self.path = Path(path)
        self.stamps = stamps
        self.db = sqlite3.connect(str(self.path))

    def frame(self, index):
        stamp = self.stamps[index]
        result = []
        for (blob,) in self.db.execute("SELECT payload FROM frames WHERE stamp=? ORDER BY batch", (stamp,)):
            result.extend(json.loads(zlib.decompress(blob)))
        return {"time": stamp, "rows": result}

    def close(self):
        self.db.close()
        self.path.unlink(missing_ok=True)
