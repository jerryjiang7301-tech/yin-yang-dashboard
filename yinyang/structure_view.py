"""Local-only Three.js view, adapted from the original desktop workspace."""
import json
from pathlib import Path
from PySide6.QtCore import QObject, QUrl, Signal, Slot
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings, QWebEngineUrlRequestInterceptor
from PySide6.QtWebEngineWidgets import QWebEngineView

SCENE_ROOT = Path(__file__).resolve().parent / 'scene3d'


class LocalOnly(QWebEngineUrlRequestInterceptor):
    def interceptRequest(self, info):
        if info.requestUrl().scheme() not in {'file', 'qrc', 'data', 'blob', 'about'}:
            info.block(True)


class Page(QWebEnginePage):
    def acceptNavigationRequest(self, url, nav_type, main_frame):
        if url.scheme() == 'file':
            return Path(url.toLocalFile()).resolve().is_relative_to(SCENE_ROOT.resolve())
        return url.scheme() in {'qrc', 'about', 'data'}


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
    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = None
        self.revision = 0
        self.ready = False
        self.profile = QWebEngineProfile(self)  # unnamed profiles are off-the-record
        self.interceptor = LocalOnly(self.profile)
        self.profile.setUrlRequestInterceptor(self.interceptor)
        self.scene_page = Page(self.profile, self)
        self.setPage(self.scene_page)
        self.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        self.channel = QWebChannel(self.scene_page)
        self.bridge = Bridge(self.channel)
        self.channel.registerObject('foundation', self.bridge)
        self.scene_page.setWebChannel(self.channel)
        self.bridge.connected.connect(self._ready)
        self.setUrl(QUrl.fromLocalFile(str(SCENE_ROOT / 'index.html')))

    def _ready(self):
        self.ready = True
        if self.state is not None:
            self.bridge.stateChanged.emit(json.dumps(self.state, ensure_ascii=False))

    def set_state(self, state):
        self.revision += 1
        self.state = {**state, '_revision': self.revision}
        if self.ready:
            self.bridge.stateChanged.emit(json.dumps(self.state, ensure_ascii=False))
