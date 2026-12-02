"""Cancellable, single-industry concept loading without blocking the UI."""
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Signal
from core import write_json
from provider import IFind


class ConceptSignals(QObject):
    item = Signal(int, str, bool)
    done = Signal(int, str)


class ConceptWorker(QRunnable):
    def __init__(self, generation, tickers, root):
        super().__init__()
        self.generation = generation
        self.tickers = list(tickers)
        self.root = Path(root)
        self.signals = ConceptSignals()
        self.stopped = threading.Event()

    def cancel(self):
        self.stopped.set()

    def run(self):
        error = ""
        client = IFind()
        batches = iter(self.tickers[i:i + 15] for i in range(0, len(self.tickers), 15))
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = {}
            def fill():
                while len(pending) < 2 and not self.stopped.is_set():
                    batch = next(batches, None)
                    if not batch:
                        break
                    pending[pool.submit(client.concepts_many, batch)] = batch
            fill()
            while pending and not self.stopped.is_set() and not error:
                completed, _ = wait(pending, timeout=.1, return_when=FIRST_COMPLETED)
                for future in completed:
                    batch = pending.pop(future)
                    if self.stopped.is_set():
                        break
                    try:
                        found = future.result()
                    except Exception:
                        self.signals.item.emit(self.generation, batch[0], False)
                        error = "概念获取中断，请检查网络、凭据或额度"
                        break
                    for ticker in batch:
                        if self.stopped.is_set():
                            break
                        try:
                            value = found.get(ticker)
                            if value is None:
                                value = client.concepts(ticker)
                            write_json(self.root / "concepts" / (ticker + ".json"), value)
                            self.signals.item.emit(self.generation, ticker, True)
                        except Exception as exc:
                            self.signals.item.emit(self.generation, ticker, False)
                            if isinstance(exc, RuntimeError) and "接口未返回这只股票的概念" in str(exc):
                                continue
                            error = "概念获取中断，请检查网络、凭据或额度"
                            break
                    if error:
                        break
                if not error:
                    fill()
            for future in pending:
                future.cancel()
        self.signals.done.emit(self.generation, error)
