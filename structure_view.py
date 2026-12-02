"""Offline embedded 3D view; model state remains authoritative."""
import json
import sys
from pathlib import Path
from PySide6.QtCore import QObject, QUrl, Signal, Slot
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings, QWebEngineUrlRequestInterceptor
from PySide6.QtWebEngineWidgets import QWebEngineView
from core import assets

SCENE_ROOT = assets() / "v2scene" if getattr(sys, "frozen", False) else Path(__file__).resolve().parent / "scene3d"

class LocalOnly(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self, info):
        if info.requestUrl().scheme() not in {"file", "qrc", "data", "blob", "about"}:
            info.block(True)

class Page(QWebEnginePage):
    def __init__(self, profile, parent):
        super().__init__(profile, parent)
        self.errors = []
    def javaScriptConsoleMessage(self, level, message, line, source):
        if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            self.errors.append(str(message))
    def acceptNavigationRequest(self, url, nav_type, main_frame):
        if url.scheme() == "file":
            return Path(url.toLocalFile()).resolve().is_relative_to(SCENE_ROOT.resolve())
        return url.scheme() in {"qrc", "about", "data"}

class Bridge(QObject):
    stateChanged = Signal(str)
    connected = Signal()
    acknowledged = Signal(int)
    scopeClicked = Signal(str)
    @Slot()
    def ready(self):
        self.connected.emit()
    @Slot(int)
    def appliedRevision(self, value):
        self.acknowledged.emit(value)
    @Slot(str)
    def selectScope(self, value):
        self.scopeClicked.emit(value)

class StructureView(QWebEngineView):
    def __init__(self, compact=False, emergence=False):
        super().__init__()
        self.state = None
        self.ready = False
        self.applied = False
        self.revision = 0
        self.profile = QWebEngineProfile(self)
        self.interceptor = LocalOnly(self.profile)
        self.profile.setUrlRequestInterceptor(self.interceptor)
        self.scene_page = Page(self.profile, self)
        self.setPage(self.scene_page)
        if compact and not emergence:
            self.loadFinished.connect(self.compact_labels)
        self.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        self.channel = QWebChannel(self.scene_page)
        self.bridge = Bridge(self.channel)
        self.channel.registerObject("foundation", self.bridge)
        self.scene_page.setWebChannel(self.channel)
        self.bridge.connected.connect(self.on_ready)
        self.bridge.acknowledged.connect(lambda revision: setattr(self, "applied", revision == self.revision))
        self.setUrl(QUrl.fromLocalFile(str(SCENE_ROOT / "index.html")))
    def compact_labels(self, ok):
        if ok:
            self.page().runJavaScript("""const s=document.createElement('style');
              s.textContent='body:has(#overview[aria-pressed="true"]) .tile-label,body:has(#overview[aria-pressed="true"]) .phase-label{visibility:hidden}';
              document.head.append(s);""")
    def on_ready(self):
        self.ready = True
        if self.state is not None:
            self.bridge.stateChanged.emit(json.dumps(self.state, ensure_ascii=False))
    def set_state(self, state):
        if self.state is not None and {k: v for k, v in self.state.items() if k != "_revision"} == state:
            return
        self.revision += 1
        self.state = {**state, "_revision": self.revision}
        self.applied = False
        if self.ready:
            self.bridge.stateChanged.emit(json.dumps(self.state, ensure_ascii=False))
