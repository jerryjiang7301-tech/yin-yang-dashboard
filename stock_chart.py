"""Reusable stock window with an offline KLineChart renderer."""
from datetime import datetime
import json
import math
from pathlib import Path
import sys

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, QUrl, Qt, Signal, Slot
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QHBoxLayout, QLabel, QTabBar, QVBoxLayout, QWidget

from board_engine import SHANGHAI
from chart_data import chart_data
from core import assets
from provider import IFind
from structure_view import LocalOnly

CHART_ROOT = assets() / "charts" if getattr(sys, "frozen", False) else Path(__file__).resolve().parent / "chart_assets"


def chart_rows(rows, volume_average=False):
    """Leave missing volume unknown, including any MA window containing a gap."""
    result, window = [], []
    for row in rows:
        stamp = datetime.fromisoformat(row["date"]).replace(tzinfo=SHANGHAI)
        item = {key: row[key] for key in ("open", "high", "low", "close")}
        item["timestamp"] = int(stamp.timestamp() * 1000)
        volume = row.get("volume")
        valid = isinstance(volume, (int, float)) and math.isfinite(volume) and volume >= 0
        if valid:
            item["volume"] = volume
        if volume_average:
            window.append(volume if valid else None)
            window = window[-250:]
            if len(window) == 250 and all(value is not None for value in window):
                item["volumeAverage250"] = sum(window) / 250
        result.append(item)
    return result


class ChartPage(QWebEnginePage):
    def __init__(self, profile, parent):
        super().__init__(profile, parent)
        self.errors = []

    def javaScriptConsoleMessage(self, level, message, line, source):
        if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            self.errors.append(str(message))

    def acceptNavigationRequest(self, url, nav_type, main_frame):
        if url.scheme() == "file":
            return Path(url.toLocalFile()).resolve().is_relative_to(CHART_ROOT.resolve())
        return url.scheme() in {"qrc", "about", "data"}


class ChartBridge(QObject):
    stateChanged = Signal(str)
    connected = Signal()
    acknowledged = Signal(int)

    @Slot()
    def ready(self):
        self.connected.emit()

    @Slot(int)
    def appliedRevision(self, revision):
        self.acknowledged.emit(revision)


class FinancialChartView(QWebEngineView):
    def __init__(self, parent=None, english=False):
        super().__init__(parent)
        self.ready, self.applied = False, False
        self.revision, self.state = 0, None
        self.profile = QWebEngineProfile(self)
        self.interceptor = LocalOnly(self.profile)
        self.profile.setUrlRequestInterceptor(self.interceptor)
        self.chart_page = ChartPage(self.profile, self)
        self.setPage(self.chart_page)
        self.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        self.channel = QWebChannel(self.chart_page)
        self.bridge = ChartBridge(self.channel)
        self.channel.registerObject("stockChart", self.bridge)
        self.chart_page.setWebChannel(self.channel)
        self.bridge.connected.connect(self.on_ready)
        self.bridge.acknowledged.connect(lambda revision: setattr(self, "applied", revision == self.revision))
        url = QUrl.fromLocalFile(str(CHART_ROOT / "index.html"))
        if english:
            url.setQuery("lang=en")
        self.setUrl(url)

    def on_ready(self):
        self.ready = True
        if self.state is not None:
            self.bridge.stateChanged.emit(json.dumps(self.state, ensure_ascii=False, allow_nan=False))

    def set_state(self, state):
        self.revision += 1
        self.state = {**state, "revision": self.revision}
        self.applied = False
        if self.ready:
            self.bridge.stateChanged.emit(json.dumps(self.state, ensure_ascii=False, allow_nan=False))


class Signals(QObject):
    done = Signal(object)
    error = Signal(str)


class ChartTask(QRunnable):
    def __init__(self, client, ticker, asof, cached_prior=None, cached_minute=None):
        super().__init__()
        self.client, self.ticker, self.asof = client, ticker, asof
        self.cached_prior, self.cached_minute = cached_prior, cached_minute
        self.signals = Signals()

    def run(self):
        try:
            result = chart_data(self.client, self.ticker, self.asof, self.cached_prior, self.cached_minute)
        except Exception:
            try:
                self.signals.error.emit("图表数据暂不可用")
            except RuntimeError:
                pass
            return
        try:
            self.signals.done.emit(result)
        except RuntimeError:
            pass


class StockChartPanel(QWidget):
    def __init__(self, parent, clock, embedded=True, english=False):
        super().__init__(parent)
        self.clock = clock
        self.english = english
        self.replay_source = None
        self.embedded = embedded
        self.client = IFind()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.worker = None
        self.generation = 0
        self.pending = None
        self.ticker = ""
        self.follow = False
        self.last_asof = ""
        self.chart_cache = {}
        self.data = None
        if not embedded:
            self.setWindowFlag(Qt.WindowType.Window, True)
            self.resize(1120, 760)
            self.setMinimumSize(720, 500)
        else:
            self.setMinimumWidth(360)
        self.setStyleSheet("""
            StockChartPanel, StockChartDialog { background:#ffffff; }
            QLabel { background:transparent; color:#27363b; font-family:'Segoe UI','Microsoft YaHei UI','PingFang SC'; }
            QTabBar { background:transparent; }
            QTabBar::tab { background:transparent; color:#6c7a80; border:0; border-bottom:2px solid transparent;
                          padding:8px 18px; font-size:13px; }
            QTabBar::tab:selected { color:#a33f51; border-bottom:2px solid #a33f51; }
            QTabBar::tab:hover { color:#27363b; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 4, 12, 4)
        layout.setSpacing(4)
        header = QHBoxLayout()
        header.setSpacing(10)
        self.stock_name = QLabel("Select a stock" if english else "个股")
        self.stock_name.setWordWrap(True)
        self.stock_name.setStyleSheet("font-size:15px;font-weight:600")
        self.stock_code = QLabel()
        self.stock_code.setStyleSheet("font-size:13px;color:#76848b")
        header.addWidget(self.stock_name)
        header.addWidget(self.stock_code)
        header.addStretch()
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.tabs.addTab("日K")
        self.tabs.addTab("分时")
        header.addWidget(self.tabs)
        self.tabs.setVisible(not embedded)
        layout.addLayout(header)
        self.view = None
        self.chart_layout = QVBoxLayout()
        self.chart_layout.setContentsMargins(0, 0, 0, 0)
        self.chart_placeholder = QWidget()
        self.chart_placeholder.setStyleSheet("background:white")
        self.chart_layout.addWidget(self.chart_placeholder)
        layout.addLayout(self.chart_layout, 1)
        self.stamp = QLabel()
        self.stamp.setStyleSheet("color:#77848a;font-size:12px")
        layout.addWidget(self.stamp)
        self.tabs.currentChanged.connect(self.render)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(10000)
        self.refresh_timer.timeout.connect(self.refresh)

    def render(self, *_):
        if self.view is None:
            return
        mode = "daily" if self.tabs.currentIndex() == 0 else "minute"
        rows = self.data[mode] if self.data else []
        prior = self.data.get("prior", []) if self.data else []
        reference = prior[-1].get("close") if prior else (self.data or {}).get("referenceClose")
        state = {"key": self.ticker + ":" + self.last_asof[:10], "mode": "stacked" if self.embedded else mode, "session": self.last_asof[:10],
                             "referenceClose": reference,
                             "rows": chart_rows(rows, volume_average=mode == "daily")}
        if self.embedded:
            state["minute"] = chart_rows(self.data["minute"] if self.data else [])
            state["daily"] = chart_rows(self.data["daily"] if self.data else [], volume_average=True)
        self.view.set_state(state)

    def open_stock(self, ticker, name, asof, follow=False):
        if ticker == self.ticker and asof == self.last_asof and self.data is not None:
            return
        if self.view is None:
            self.view = FinancialChartView(self, self.english)
            self.chart_layout.replaceWidget(self.chart_placeholder, self.view)
            self.chart_placeholder.hide()
            self.chart_placeholder.deleteLater()
            self.view.show()
        self.generation += 1
        self.ticker, self.follow, self.last_asof = ticker, follow, ""
        self.data = None
        self.setWindowTitle(f"{name}  {ticker}")
        self.stock_name.setText(name)
        self.stock_code.setText(ticker)
        self.stamp.setText("")
        self.render()
        self.show()
        self.refresh_timer.start() if follow else self.refresh_timer.stop()
        self.request(asof)

    def refresh(self):
        asof = self.clock()
        if self.follow and self.isVisible() and asof and asof != self.last_asof:
            self.request(asof)

    def request(self, asof):
        if not asof:
            self.stamp.setText("行情时间不可用")
            return
        if self.replay_source is not None:
            self.data = self.replay_source(self.ticker, asof)
            self.last_asof = asof
            self.stamp.setText(("Synthetic OHLC · as of " if self.english else "模拟行情 · 截至 ") + asof)
            self.render()
            return
        self.pending = (self.generation, self.ticker, asof)
        if self.worker is None:
            self.start_pending()

    def start_pending(self):
        if not self.pending:
            return
        generation, ticker, asof = self.pending
        self.pending = None
        key = (ticker, str(asof)[:10])
        cached = self.chart_cache.get(key)
        if cached and cached["asof"] > str(asof):
            cached = {**cached, "minute": []}
        task = ChartTask(self.client, ticker, asof, (cached.get("prior") or None) if cached else None,
                         cached.get("minute") if cached else None)
        self.worker = task

        def done(result):
            self.worker = None
            if generation == self.generation and ticker == self.ticker:
                self.last_asof = result["asof"]
                self.chart_cache[key] = {"asof": result["asof"], "prior": result["prior"], "minute": result["minute"]}
                if len(self.chart_cache) > 32:
                    self.chart_cache.pop(next(iter(self.chart_cache)))
                last = result["minute"][-1]["date"] if result["minute"] else "暂无分时"
                self.stamp.setText("截至 " + last)
                self.data = result
                self.render()
            self.start_pending()

        def failed(message):
            self.worker = None
            if generation == self.generation:
                self.stamp.setText(message)
            self.start_pending()

        task.signals.done.connect(done)
        task.signals.error.connect(failed)
        self.pool.start(task)

    def closeEvent(self, event):
        self.refresh_timer.stop()
        self.pending = None
        self.generation += 1
        super().closeEvent(event)


class StockChartDialog(StockChartPanel):
    """Windowed harness retained for isolated native graphics diagnostics."""
    def __init__(self, parent, clock):
        super().__init__(parent, clock, embedded=False)
