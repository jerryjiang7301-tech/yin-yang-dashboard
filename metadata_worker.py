"""Low-priority batched stock metadata, independent of the live quote path."""
import threading
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Signal
from core import read_json, write_json
from provider import IFind, IFindNoData


def cached_metadata(root, ticker):
    try:
        value = read_json(Path(root) / "stock_metadata" / (ticker + ".json"))
        if not isinstance(value, dict) or value.get("ticker") != ticker:
            return None
        fetched = datetime.fromisoformat(value.get("fetchedAt") or "")
        age = datetime.now().astimezone() - fetched if fetched.tzinfo is not None else None
        if age is None or age > timedelta(days=1) or age < -timedelta(minutes=5):
            return None
        concepts, region = value.get("concepts"), value.get("region")
        if concepts is not None and (not isinstance(concepts, list) or not all(isinstance(item, str) for item in concepts)):
            return None
        if region is not None and not isinstance(region, str):
            return None
        return value
    except (OSError, TypeError, ValueError):
        return None


class Signals(QObject):
    batch = Signal(object)
    done = Signal(object)


class MetadataWorker(QRunnable):
    def __init__(self, tickers, root, fail_fast=False):
        super().__init__()
        self.tickers = list(dict.fromkeys(tickers))
        self.root = Path(root)
        self.signals = Signals()
        self.cancelled = threading.Event()
        self.fail_fast = fail_fast

    def cancel(self):
        self.cancelled.set()

    def run(self):
        client = IFind()
        failed = []
        for offset in range(0, len(self.tickers), 15):
            if self.cancelled.is_set():
                break
            batch = self.tickers[offset:offset + 15]
            values = {ticker: value for ticker in batch if (value := cached_metadata(self.root, ticker)) is not None}
            needs = [ticker for ticker in batch if ticker not in values or values[ticker].get("concepts") is None or values[ticker].get("region") is None]
            if needs:
                try:
                    found = client.stock_metadata_many(needs)
                except IFindNoData:
                    found = {}
                except Exception:
                    failed.extend(needs)
                    found = {}
                    if self.fail_fast:
                        failed.extend(self.tickers[offset + len(batch):])
                        if values and not self.cancelled.is_set():
                            try:
                                self.signals.batch.emit(values)
                            except RuntimeError:
                                return
                        break
                for ticker, value in found.items():
                    values[ticker] = value
                    try:
                        write_json(self.root / "stock_metadata" / (ticker + ".json"), value)
                    except OSError:
                        pass
                failed.extend(ticker for ticker in needs if ticker not in found)
            if not self.cancelled.is_set() and values:
                try:
                    self.signals.batch.emit(values)
                except RuntimeError:
                    return
        try:
            self.signals.done.emit(failed)
        except RuntimeError:
            pass
