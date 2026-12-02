"""V2: twelve human-assigned industry modules, two market-cap foundations."""
import argparse
import time
import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6.QtCore import QItemSelectionModel, QObject, QRunnable, QSize, QStandardPaths, Qt, QThreadPool, Signal, QTimer
from PySide6.QtGui import QColor, QIcon
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPlainTextEdit,
    QListWidgetItem, QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton, QSplitter, QTabWidget,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QAbstractItemView, QHeaderView, QScrollArea, QToolButton, QStyle)

from core import assets, write_json
from concept_worker import ConceptWorker
from foundation import Foundation, MODULES, PHASES
from layout_transfer import MAX_CODE_LENGTH, export_code, parse_code
from filter_transfer import export_v3, parse_v3
from filter_workspace import FilterWorkspace
from filter_store import template_with_turnover
from provider import IFind
from stock_concepts import concept_snapshot
from matrix_workflow import Workflow

STYLE = """
QWidget { background:#f6f8f8; color:#263536; font-size:13px; }
QListWidget, QTreeWidget, QLineEdit, QComboBox { background:#ffffff; border:1px solid #ced8d6; border-radius:3px; }
QPushButton { background:white; border:1px solid #c7d2d0; border-radius:4px; padding:7px 11px; }
QPushButton:hover { background:#f3f6f5; border-color:#849c97; }
QPushButton#primary { background:#a54250; color:white; border:1px solid #a54250; font-weight:600; }
QPushButton#primary:hover { background:#913645; }
QPushButton:disabled { color:#99a5a9; background:#e5ebea; border-color:#d1dad8; }
QToolButton::menu-indicator { image:none; width:0px; }
QTabBar::tab { padding:8px 16px; background:#e9eeee; }
QTabBar::tab:selected { background:white; border-bottom:2px solid #a54250; }
QHeaderView::section { background:#e9efed; padding:6px; border:0; font-weight:600; }
QListWidget::item { padding:5px; }
QListWidget#industryPool::item:selected { background:#f5dce0; color:#54383e; }
QTreeWidget#stockDetail { alternate-background-color:#f5f8f7; }
QTreeWidget#stockDetail::item { padding:4px 6px; }
QLabel#title { font-size:19px; font-weight:600; }
QLabel#muted { color:#60717a; }
"""


class Signals(QObject):
    result = Signal(object)
    error = Signal(str)
    progress = Signal(int, int)


class Worker(QRunnable):
    def __init__(self, tickers):
        super().__init__()
        self.tickers = tickers
        self.signals = Signals()

    def run(self):
        try:
            self.signals.result.emit(IFind().caps(self.tickers, self.signals.progress.emit))
        except Exception as exc:
            message = str(exc)
            if "signs_" in message or "token" in message.lower() and len(message) > 150:
                message = "iFinD凭据验证失败，请检查钥匙串和有效期"
            self.signals.error.emit(message)


class IndustryList(QListWidget):
    move = Signal(object, str)
    inspect = Signal(str)

    def __init__(self, target):
        super().__init__()
        self.target = target
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.multi_mode = False
        self.press_item = None
        self.press_pos = None
        self.drag_started = False
        self.itemClicked.connect(lambda item: self.inspect.emit(item.data(Qt.ItemDataRole.UserRole)))

    def mousePressEvent(self, event):
        if self.target == "pool" and self.multi_mode and event.button() == Qt.MouseButton.LeftButton:
            item = self.itemAt(event.position().toPoint())
            if item:
                self.press_item = item
                self.press_pos = event.position().toPoint()
                self.drag_started = False
                self.selectionModel().setCurrentIndex(self.indexFromItem(item), QItemSelectionModel.SelectionFlag.NoUpdate)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.target == "pool" and self.multi_mode and self.press_item and event.buttons() & Qt.MouseButton.LeftButton:
            if not self.drag_started and (event.position().toPoint() - self.press_pos).manhattanLength() >= QApplication.startDragDistance():
                self.drag_started = True
                if not self.press_item.isSelected():
                    self.press_item.setSelected(True)
                self.startDrag(Qt.DropAction.CopyAction)
                self.press_item = None
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.target == "pool" and self.multi_mode and event.button() == Qt.MouseButton.LeftButton and self.press_item:
            if not self.drag_started and self.itemAt(event.position().toPoint()) is self.press_item:
                self.press_item.setSelected(not self.press_item.isSelected())
                self.inspect.emit(self.press_item.data(Qt.ItemDataRole.UserRole))
            self.press_item = None
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def dragEnterEvent(self, event):
        if event.source() is not self and isinstance(event.source(), IndustryList):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.source() is not self and isinstance(event.source(), IndustryList):
            event.acceptProposedAction()

    def dropEvent(self, event):
        source = event.source()
        if isinstance(source, IndustryList) and source.currentItem() and source is not self:
            current = source.currentItem()
            ids = (source.checked_ids()
                   if source.target == "pool" and source.multi_mode and current.isSelected()
                   else [current.data(Qt.ItemDataRole.UserRole)])
            event.acceptProposedAction()
            self.move.emit(ids, self.target)


class LayoutCodeDialog(QDialog):
    def __init__(self, parent, code=None):
        super().__init__(parent)
        self.exporting = code is not None
        self.setWindowTitle("导出布局代码" if self.exporting else "导入布局代码")
        self.resize(600, 320)
        layout = QVBoxLayout(self)
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("粘贴布局代码")
        self.editor.setReadOnly(self.exporting)
        if self.exporting:
            self.editor.setPlainText(code)
        layout.addWidget(self.editor)
        controls = QHBoxLayout()
        if self.exporting:
            copy = QPushButton("复制代码")
            copy.clicked.connect(self.copy_code)
            controls.addWidget(copy)
            save = QPushButton("保存文本文件")
            save.clicked.connect(self.save_code)
            controls.addWidget(save)
        else:
            load = QPushButton("选择文本文件")
            load.clicked.connect(self.load_code)
            controls.addWidget(load)
        controls.addStretch()
        cancel = QPushButton("关闭" if self.exporting else "取消")
        cancel.clicked.connect(self.reject)
        controls.addWidget(cancel)
        if not self.exporting:
            accept = QPushButton("导入")
            accept.setObjectName("primary")
            accept.clicked.connect(self.accept)
            controls.addWidget(accept)
        layout.addLayout(controls)

    def copy_code(self):
        QApplication.clipboard().setText(self.editor.toPlainText())
        self.parent().statusBar().showMessage("布局代码已复制", 4000)

    def save_code(self):
        path, _ = QFileDialog.getSaveFileName(self, "保存布局代码", "产业矩阵布局.txt", "文本文件 (*.txt)")
        if path:
            try:
                Path(path).write_text(self.editor.toPlainText(), encoding="utf-8")
            except OSError as error:
                QMessageBox.warning(self, "保存失败", str(error))

    def load_code(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择布局代码", "", "文本文件 (*.txt);;所有文件 (*)")
        if path:
            try:
                file = Path(path)
                if file.stat().st_size > MAX_CODE_LENGTH * 4:
                    raise ValueError("文件过大，不能作为布局代码")
                self.editor.setPlainText(file.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, ValueError) as error:
                QMessageBox.warning(self, "读取失败", str(error))


class Window(QMainWindow):
    def __init__(self, root, enable3d=True, enable_concepts=True):
        super().__init__()
        self.data = Foundation(root)
        self.workflow = Workflow(self.data)
        self.workflow_states = (False, False, False)
        self.undo_history = []
        self.worker = None
        self.enable3d = enable3d
        self.enable_concepts = enable_concepts
        self.structure_dialog = None
        self.structure_view = None
        self.current_industry = None
        self.concept_generation = 0
        self.concept_workers = {}
        self.concept_pending = set()
        self.concept_failures = 0
        self.concept_pool = QThreadPool(self)
        self.concept_pool.setMaxThreadCount(1)
        self.industry_stocks = {}
        for stock in self.data.stocks.values():
            self.industry_stocks.setdefault(stock["industry_id"], []).append(stock)
        self.split_unlocked = False
        self.setWindowTitle("产业矩阵 V5.5 · 涌现看板")
        self.setWindowIcon(QIcon(str(assets() / "app-icon.png")))
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1700, screen.width()), min(940, screen.height()))
        self.setMinimumSize(1080, 700)
        host = QWidget()
        layout = QVBoxLayout(host)
        header = QHBoxLayout()
        title = QLabel("产业矩阵 V5.5")
        title.setObjectName("title")
        header.addWidget(title)
        header.addStretch()
        self.code_button = self.header_menu("CodeXml.svg", "布局代码")
        self.code_menu = QMenu(self.code_button)
        self.code_menu.addAction("导出代码", self.export_layout)
        self.code_menu.addAction("导入代码", self.import_layout)
        self.code_button.setMenu(self.code_menu)
        header.addWidget(self.code_button)
        self.settings_button = self.header_menu("Settings2.svg", "数据源与状态")
        self.settings_menu = QMenu(self.settings_button)
        self.settings_menu.addAction("数据源设置", self.configure_credentials)
        self.settings_menu.addAction("数据状态", self.show_data_status)
        self.settings_button.setMenu(self.settings_menu)
        header.addWidget(self.settings_button)
        self.split_button = QPushButton("生成阴阳底盘")
        self.split_button.setObjectName("primary")
        self.split_button.setToolTip("以自由流通市值500亿元为界，获取当前布局股票的市值")
        self.split_button.clicked.connect(self.fetch_caps)
        layout.addLayout(header)
        self.status = QLabel()
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.hide()
        layout.addWidget(self.progress)
        self.tabs = QTabWidget()
        self.overall = QSplitter()
        self.overall.addWidget(self.tabs)
        self.build_stock_detail()
        self.overall.setSizes([950, 450])
        layout.addWidget(self.overall, 1)
        self.build_classification()
        self.build_foundations()
        self.classification_actions.addWidget(self.split_button)
        self.classification_actions.addWidget(self.confirm_foundation_button)
        self.foundation_tab_index = 2
        self.filter_workspace = FilterWorkspace(self, root)
        filter_page = QWidget()
        filter_layout = QVBoxLayout(filter_page)
        filter_layout.setContentsMargins(0, 0, 0, 0)
        filter_layout.addWidget(self.filter_workspace, 1)
        filter_actions = QHBoxLayout()
        self.audit_dialog = None
        self.audit_button = QPushButton("筛选测试")
        self.audit_button.clicked.connect(self.open_filter_audit)
        filter_actions.addWidget(self.audit_button)
        self.apply_template_button = QPushButton("一键配置筛选")
        self.apply_template_button.setToolTip("按提供的布局设置所有区域的筛选方案")
        self.apply_template_button.clicked.connect(self.apply_filter_template)
        filter_actions.addWidget(self.apply_template_button)
        filter_actions.addStretch()
        self.confirm_filters_button = QPushButton("确认筛选层")
        self.confirm_filters_button.clicked.connect(self.confirm_filters)
        filter_actions.addWidget(self.confirm_filters_button)
        filter_layout.addLayout(filter_actions)
        self.tabs.addTab(filter_page, "02 筛选层")
        from board_workspace import BoardWorkspace
        self.board_workspace = BoardWorkspace(self, root, "live")
        self.replay_workspace = BoardWorkspace(self, root, "replay")
        self.tabs.addTab(self.board_workspace, "03 实盘看板")
        self.tabs.addTab(self.replay_workspace, "04 历史回放")
        self.tabs.currentChanged.connect(self.tab_changed)
        self.setCentralWidget(host)
        self.render_all()

    def refresh_workflow(self):
        try:
            states = self.workflow.synchronize()
        except (OSError, ValueError, TypeError) as error:
            states = (False, False, False)
            self.statusBar().showMessage("流程确认状态不可用，请检查本地文件：" + str(error))
        previous = self.workflow_states
        self.workflow_states = states
        labels = ["01 三级分类", "02 筛选层", "03 实盘看板", "04 历史回放"]
        for index, label in enumerate(labels):
            confirmed = (states[0], states[2], states[2], states[2])[index]
            self.tabs.setTabText(index, label + (" ✓" if index < 2 and confirmed else ""))
            self.tabs.tabBar().setTabTextColor(index, QColor("#147b49" if confirmed else "#6b7777"))
        self.tabs.setTabToolTip(2, "底盘可在看板中设置；监测需先确认分类、底盘和筛选层。")
        self.tabs.setTabEnabled(1, states[1])
        busy = self.worker is not None
        self.split_button.setEnabled(states[0] and not busy)
        self.confirm_classification_button.setEnabled(not states[0] and not busy)
        self.confirm_foundation_button.setEnabled(states[0] and not states[1] and not busy)
        self.confirm_filters_button.setEnabled(states[1] and not states[2] and not busy)
        self.confirm_classification_button.setText("已确认" if states[0] else "确认分类")
        self.confirm_foundation_button.setText("已确认" if states[1] else "确认阴阳底盘")
        self.confirm_filters_button.setText("已确认" if states[2] else "确认筛选层")
        if not states[0]:
            self.split_unlocked = False
        elif states[1]:
            self.split_unlocked = True
        if previous[2] and not states[2] and hasattr(self, "board_workspace"):
            self.board_workspace.invalidate_configuration()
            self.replay_workspace.invalidate_configuration()
        return states

    def _confirm_workflow_step(self, step, title, detail):
        try:
            info = (self.workflow.check_classification, self.workflow.check_foundation, self.workflow.check_filters)[step - 1]()
            if QMessageBox.question(self, title, detail(info)) != QMessageBox.StandardButton.Yes:
                return
            self.workflow.confirm(step)
            self.refresh_workflow()
            self.tabs.setCurrentIndex({1: 0, 2: 1, 3: 2}[step])
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, title, str(error))
            self.refresh_workflow()

    def confirm_classification(self):
        self._confirm_workflow_step(1, "确认分类", lambda info: f"已分类 {info['industries']} 个行业、{info['stocks']} 只股票；{info['unassigned']} 个行业仍在池中，不进入底盘。确认继续？")

    def confirm_foundation(self):
        self._confirm_workflow_step(2, "确认阴阳底盘", lambda info: f"已拆分 {info['stocks']} 只股票，市值请求日为 {info['date']}。确认继续？\n\n确认的是当前数据快照，不代表行情实时。")

    def confirm_filters(self):
        self._confirm_workflow_step(3, "确认筛选层", lambda info: f"{info['regions']} 个有股票的区域已配置筛选，共 {info['stocks']} 只股票。确认继续？\n\n配置确认不代表实时行情或正式涌现规则已验证。")

    def apply_filter_template(self):
        if (self.worker or self.filter_workspace.worker or self.board_workspace.running or self.board_workspace.worker
                or self.replay_workspace.worker or self.replay_workspace.replay_timer.isActive()
                or (self.audit_dialog and self.audit_dialog.worker)):
            QMessageBox.information(self, "任务进行中", "请先停止监测并等待当前任务结束。")
            return
        try:
            code = (assets() / "default-layout.txt").read_text(encoding="utf-8")
            template = parse_v3(code, self.data.industries)
            plans = template.get("filterPlansV3")
            if not plans or not plans.get("plans"):
                raise ValueError("模板中没有筛选方案")
            plans = template_with_turnover(plans)
            store = self.filter_workspace.store
            store.validate_state(plans)
            if store.state == plans:
                self.statusBar().showMessage("筛选方案已经与模板一致", 5000)
                return
            old = store.state
            if (old.get("plans") or old.get("defaults")) and QMessageBox.question(
                    self, "替换筛选方案", "将按模板替换所有区域的筛选方案，并加入当日累计成交额大于5亿元。行业分类和底盘不变，原方案会自动备份。继续？") != QMessageBox.StandardButton.Yes:
                return
            backup = self.data.root / "backups" / f"foundation-before-filter-template-{time.time_ns()}.json"
            write_json(backup, self.data.state)
            store.commit(plans)
            self.filter_workspace.refresh_base()
            self.refresh_workflow()
            self.statusBar().showMessage(f"已配置 {len(plans['plans'])} 个区域，请确认筛选层", 7000)
        except (OSError, UnicodeError, ValueError, TypeError, KeyError) as error:
            QMessageBox.warning(self, "筛选配置失败", str(error))

    def require_board_ready(self):
        if self.refresh_workflow()[2]:
            missing = len(self.data.stocks) - len(self.data.universe())
            if missing:
                QMessageBox.information(self, "股票尚未全部分类", f"股票库还有 {missing} 只股票没有分配到区域，无法作为全市场启动。请先完成行业分类并重新确认。")
                return False
            return True
        QMessageBox.information(self, "请先完成前面步骤", "请依次确认三级分类、阴阳底盘和筛选层。")
        return False

    def header_menu(self, icon, label):
        button = QToolButton(self)
        path = assets() / "icons" / icon
        if QSvgRenderer(str(path)).isValid():
            button.setIcon(QIcon(str(path)))
        else:
            button.setText("<>" if icon == "CodeXml.svg" else "设置")
        button.setIconSize(QSize(18, 18))
        button.setFixedSize(32, 32)
        button.setToolTip(label)
        button.setAccessibleName(label)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        return button

    def show_data_status(self):
        QMessageBox.information(self, "数据状态", self.status.text())

    def export_layout(self):
        LayoutCodeDialog(self, export_v3(self.data)).exec()

    def import_layout(self):
        dialog = LayoutCodeDialog(self)
        while True:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            try:
                layout = parse_v3(dialog.editor.toPlainText(), self.data.industries)
                break
            except ValueError as error:
                QMessageBox.warning(self, "导入失败", str(error))
        count = len(layout["assignments"])
        source = layout["sourceDate"] or "未知"
        current = self.data.seed.seed.get("snapshotDate") or "未知"
        mismatch = f"\n行业快照不同：导出 {source}，本机 {current}。请确认行业含义。" if source != current else ""
        plan_note = "\n将同时替换筛选方案。" if "filterPlansV3" in layout else "\n旧版代码不含筛选方案，现有筛选方案保留。"
        message = (f"导入 {count} 个行业，阶段：{'、'.join(layout['phases'])}。" + plan_note +
                   f"\n将替换当前分类并备份原布局；导入后需重新生成阴阳底盘。{mismatch}")
        if QMessageBox.question(self, "确认导入", message) != QMessageBox.StandardButton.Yes:
            return
        try:
            self.workflow.reset()
            self.data.import_layout(layout)
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "导入失败", f"原布局未更改：{error}")
            return
        for phase, checkbox in self.phase_checks.items():
            checkbox.blockSignals(True)
            checkbox.setChecked(phase in self.data.active_phases())
            checkbox.blockSignals(False)
        self.checked_industries.clear()
        self.undo_history.clear()
        self.undo_button.setEnabled(False)
        self.split_unlocked = False
        self.tabs.setCurrentIndex(0)
        self.render_all()
        self.statusBar().showMessage("布局已导入，请重新生成阴阳底盘", 6000)

    def open_structure(self):
        if self.structure_dialog:
            self.structure_dialog.show()
            self.structure_dialog.raise_()
            self.structure_dialog.activateWindow()
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("立体结构")
        dialog.resize(980, 720)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout = QVBoxLayout(dialog)
        self.structure_status = QLabel()
        self.structure_legend = QLabel()
        layout.addWidget(self.structure_status)
        layout.addWidget(self.structure_legend)
        if self.enable3d:
            from structure_view import StructureView
            self.structure_view = StructureView()
            layout.addWidget(self.structure_view, 1)
        else:
            layout.addWidget(QLabel("立体结构"), 1)
        self.structure_dialog = dialog
        dialog.finished.connect(self.structure_closed)
        self.render_structure()
        dialog.show()

    def structure_closed(self):
        self.structure_dialog = None
        self.structure_view = None

    def configure_credentials(self):
        if hasattr(self, "board_workspace") and (self.board_workspace.running or self.board_workspace.worker or self.replay_workspace.worker or self.replay_workspace.replay_timer.isActive()):
            QMessageBox.information(self, "监测进行中", "请先停止监测并等待请求结束，再更新凭据。")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("iFinD凭据")
        form = QFormLayout(dialog)
        refresh, access = QLineEdit(), QLineEdit()
        for field in (refresh, access):
            field.setEchoMode(QLineEdit.EchoMode.Password)
            field.setPlaceholderText("留空保留本机已保存值")
        form.addRow("Refresh Token", refresh)
        form.addRow("Access Token", access)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                IFind.save_credentials(refresh.text(), access.text())
                if hasattr(self, "board_workspace"):
                    self.board_workspace.client = IFind()
                    self.board_workspace.quote_client = IFind(min_interval=0.05)
                    self.replay_workspace.client = IFind()
                    self.replay_workspace.quote_client = IFind(min_interval=0.05)
                self.statusBar().showMessage("凭据已保存到本机系统凭据库")
            except Exception:
                QMessageBox.warning(self, "保存失败", "无法保存到系统凭据库，请检查钥匙串权限。")

    def build_stock_detail(self):
        panel = QWidget()
        self.detail_panel = panel
        panel.setMinimumWidth(320)
        layout = QVBoxLayout(panel)
        heading = QHBoxLayout()
        self.detail_title = QLabel("股票明细")
        self.detail_title.setObjectName("title")
        self.detail_title.setWordWrap(True)
        heading.addWidget(self.detail_title, 1)
        self.concept_refresh = QToolButton()
        self.concept_refresh.setIcon(QIcon(str(assets() / "icons" / "RefreshCw.svg")))
        self.concept_refresh.setToolTip("更新当前行业的概念")
        self.concept_refresh.setAccessibleName("更新当前行业的概念")
        self.concept_refresh.setEnabled(False)
        self.concept_refresh.clicked.connect(self.refresh_industry_concepts)
        heading.addWidget(self.concept_refresh)
        layout.addLayout(heading)
        self.concept_search = QLineEdit()
        self.concept_search.setPlaceholderText("搜索完整概念")
        self.concept_search.setClearButtonEnabled(True)
        self.concept_search.textChanged.connect(self.filter_stock_detail)
        layout.addWidget(self.concept_search)
        self.filter_counts = QLabel()
        self.filter_counts.setObjectName("muted")
        self.filter_counts.hide()
        layout.addWidget(self.filter_counts)
        self.concept_status = QLabel("")
        self.concept_status.setObjectName("muted")
        layout.addWidget(self.concept_status)
        self.detail_tree = QTreeWidget()
        self.detail_tree.setObjectName("stockDetail")
        self.detail_tree.setRootIsDecorated(False)
        self.detail_tree.setAlternatingRowColors(True)
        self.detail_tree.setUniformRowHeights(True)
        self.detail_tree.setHeaderLabels(["代码", "名称", "概念"])
        self.detail_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        self.detail_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        self.detail_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.detail_tree.setColumnWidth(0, 105)
        self.detail_tree.setColumnWidth(1, 110)
        self.detail_tree.itemDoubleClicked.connect(self.show_stock_concepts)
        layout.addWidget(self.detail_tree, 1)
        self.overall.addWidget(panel)

    def tab_changed(self, index):
        self.detail_panel.setVisible(index == 0)
        if index == 2:
            self.board_workspace.refresh_scopes()
        elif index == 3:
            self.replay_workspace.refresh_scopes()

    def show_stock_concepts(self, item, column):
        tags = item.data(2, Qt.ItemDataRole.UserRole)
        if column != 2 or tags is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"{item.text(1)} · {item.text(0)}")
        dialog.resize(440, 520)
        layout = QVBoxLayout(dialog)
        listing = QListWidget()
        listing.addItems(tags or ["暂无概念"])
        layout.addWidget(listing)
        dialog.exec()

    def inspect_industry(self, sid, force=False):
        if sid not in self.data.industries:
            return
        for worker in self.concept_workers.values():
            worker.cancel()
        self.concept_generation += 1
        generation = self.concept_generation
        if self.current_industry != sid:
            self.concept_search.clear()
        self.current_industry = sid
        stocks = self.industry_stocks.get(sid, [])
        self.detail_title.setText(f"{self.data.industries[sid]['level3']} · {len(stocks)}只")
        self.concept_refresh.setEnabled(bool(stocks) and self.enable_concepts)
        self.detail_tree.clear()
        self.detail_rows = {}
        missing = []
        for stock in stocks:
            ticker = stock["ticker"]
            concept = concept_snapshot(self.data.seed, ticker)
            unresolved = concept["tags"] is None
            item = QTreeWidgetItem(self.detail_tree, [ticker, stock["name"], concept["text"]])
            item.setData(2, Qt.ItemDataRole.UserRole, None if unresolved else concept["tags"])
            item.setToolTip(2, concept["tooltip"])
            self.detail_rows[ticker] = item
            if force or unresolved:
                missing.append(ticker)
        self.concept_status.setText("")
        self.concept_pending = set(missing)
        self.concept_failures = 0
        self.filter_stock_detail()
        if missing and self.enable_concepts:
            for ticker in missing:
                item = self.detail_rows[ticker]
                if item.data(2, Qt.ItemDataRole.UserRole) is None:
                    item.setText(2, "获取中")
            worker = ConceptWorker(generation, missing, self.data.seed.root)
            self.concept_workers[generation] = worker
            worker.signals.item.connect(self.concept_item_done)
            worker.signals.done.connect(self.concept_worker_done)
            self.concept_status.setText(f"概念获取中 · {len(missing)}只待处理")
            self.concept_pool.start(worker)

    def concept_item_done(self, generation, ticker, success):
        if success:
            self.data.seed.invalidate_concepts(ticker)
        if generation != self.concept_generation or ticker not in self.detail_rows:
            return
        self.concept_pending.discard(ticker)
        item = self.detail_rows[ticker]
        if success:
            concept = concept_snapshot(self.data.seed, ticker)
            item.setText(2, concept["text"])
            item.setData(2, Qt.ItemDataRole.UserRole, concept["tags"])
            item.setToolTip(2, concept["tooltip"])
        else:
            self.concept_failures += 1
            if item.data(2, Qt.ItemDataRole.UserRole) is None:
                item.setText(2, "获取失败")
                item.setToolTip(2, "概念未取得，不代表没有概念")
            else:
                item.setToolTip(2, item.toolTip(2) + "\n本次更新失败，显示上次缓存")
        self.concept_status.setText(f"概念获取中 · {len(self.concept_pending)}只待处理")
        self.filter_stock_detail()

    def concept_worker_done(self, generation, error):
        self.concept_workers.pop(generation, None)
        if generation == self.concept_generation:
            for ticker in self.concept_pending:
                item = self.detail_rows.get(ticker)
                if item and item.text(2) == "获取中":
                    item.setText(2, "尚未获取")
            self.concept_status.setText(error or (f"{self.concept_failures}只概念未取得" if self.concept_failures else ""))
            self.filter_stock_detail()

    def filter_stock_detail(self):
        if not hasattr(self, "detail_tree"):
            return
        selected = self.concept_search.text().strip().casefold()
        matched = pending = 0
        for i in range(self.detail_tree.topLevelItemCount()):
            item = self.detail_tree.topLevelItem(i)
            tags = item.data(2, Qt.ItemDataRole.UserRole)
            if selected and tags is None:
                pending += 1
            elif selected and any(selected in tag.casefold() for tag in tags):
                matched += 1
            item.setHidden(bool(selected and tags is not None and not any(selected in tag.casefold() for tag in tags)))
        self.filter_counts.setText(f"已匹配 {matched} · 待确认 {pending}")
        self.filter_counts.setVisible(bool(selected))

    def refresh_industry_concepts(self):
        if not self.current_industry:
            return
        self.inspect_industry(self.current_industry, force=True)

    def build_classification(self):
        split = QSplitter()
        side = QWidget()
        col = QVBoxLayout(side)
        self.pool_title = QLabel("申万三级行业")
        pool_heading = QHBoxLayout()
        pool_heading.addWidget(self.pool_title, 1)
        self.structure_button = QPushButton("立体结构")
        self.structure_button.clicked.connect(self.open_structure)
        pool_heading.addWidget(self.structure_button)
        col.addLayout(pool_heading)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索行业")
        self.search.textChanged.connect(self.render_pool)
        col.addWidget(self.search)
        self.checked_industries = set()
        select_row = QHBoxLayout()
        self.multi_button = QPushButton("多选")
        self.multi_button.setCheckable(True)
        self.multi_button.toggled.connect(self.toggle_multi)
        select_row.addWidget(self.multi_button)
        self.undo_button = QToolButton()
        self.undo_button.setIcon(QIcon(str(assets() / "icons" / "Undo2.svg")))
        self.undo_button.setIconSize(QSize(18, 18))
        self.undo_button.setFixedSize(32, 32)
        self.undo_button.setToolTip("撤回上次分类")
        self.undo_button.setAccessibleName("撤回上次分类")
        self.undo_button.setEnabled(False)
        self.undo_button.clicked.connect(self.undo_move)
        select_row.addWidget(self.undo_button)
        select_row.addStretch()
        col.addLayout(select_row)
        self.pool = IndustryList("pool")
        self.pool.setObjectName("industryPool")
        self.pool.checked_ids = lambda: list(self.checked_industries)
        self.pool.move.connect(self.move_industries)
        self.pool.inspect.connect(self.inspect_industry)
        self.pool.itemSelectionChanged.connect(self.pool_selection_changed)
        col.addWidget(self.pool, 1)
        split.addWidget(side)
        right = QWidget()
        column = QVBoxLayout(right)
        self.module_lists = {}
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        canvas = QWidget()
        box = QVBoxLayout(canvas)
        phase_header = QHBoxLayout()
        phase_header.addWidget(QLabel("政策实"))
        phase_header.addStretch()
        self.phase_checks = {}
        for phase in PHASES:
            checkbox = QCheckBox(phase)
            checkbox.setChecked(phase in self.data.active_phases())
            checkbox.setToolTip("取消阶段时，所属行业将退回行业池")
            self.phase_checks[phase] = checkbox
            phase_header.addWidget(checkbox)
        box.addLayout(phase_header)
        phases = QHBoxLayout()
        self.phase_pages = {}
        for phase in PHASES:
            phase_page = QWidget()
            self.phase_pages[phase] = phase_page
            phase_col = QVBoxLayout(phase_page)
            phase_col.setContentsMargins(0, 0, 0, 0)
            phase_col.addWidget(QLabel(phase))
            grid = QGridLayout()
            for zone, label, row, cell_column in [("upstream", "上游", 0, 0), ("midstream", "中游", 1, 0),
                                                   ("downstream", "下游", 2, 0), ("process", "设备工艺", 1, 1)]:
                cell = QWidget()
                cell_col = QVBoxLayout(cell)
                cell_col.setContentsMargins(0, 0, 0, 0)
                cell_col.addWidget(QLabel(label))
                cell_col.addWidget(self.make_list(phase + "/" + zone), 1)
                grid.addWidget(cell, row, cell_column, 1, 2 if zone in ("upstream", "downstream") else 1)
            phase_col.addLayout(grid, 1)
            phases.addWidget(phase_page, 1)
        box.addLayout(phases, 1)
        for key, label in [("energy", "刚需能源"), ("risk_real", "避险实"), ("policy_virtual", "政策虚"), ("risk_virtual", "避险虚")]:
            box.addWidget(QLabel(label))
            listing = self.make_list(key)
            box.addWidget(listing)
        scroll.setWidget(canvas)
        column.addWidget(scroll)
        actions = QHBoxLayout()
        self.classification_actions = actions
        actions.addStretch()
        self.confirm_classification_button = QPushButton("确认分类")
        self.confirm_classification_button.clicked.connect(self.confirm_classification)
        actions.addWidget(self.confirm_classification_button)
        column.addLayout(actions)
        split.addWidget(right)
        split.setSizes([250, 800])
        self.tabs.addTab(split, "01 三级分类")
        for checkbox in self.phase_checks.values():
            checkbox.toggled.connect(self.change_phases)

    def change_phases(self):
        selected = [phase for phase in PHASES if self.phase_checks[phase].isChecked()]
        previous = self.data.active_phases()
        removed = set(previous) - set(selected)
        affected = sum(1 for module in self.data.state["assignments"].values()
                       if "/" in module and module.split("/", 1)[0] in removed)
        proceed = bool(selected)
        if not selected:
            QMessageBox.information(self, "选择阶段", "请至少保留一个阶段。")
        elif affected:
            proceed = QMessageBox.question(self, "关闭阶段", f"关闭后，{affected} 个三级行业将退回左侧行业池。继续？") == QMessageBox.StandardButton.Yes
        if proceed:
            try:
                self.data.set_active_phases(selected)
            except (ValueError, OSError) as error:
                QMessageBox.warning(self, "阶段未保存", str(error))
                proceed = False
        if not proceed:
            for phase, checkbox in self.phase_checks.items():
                checkbox.blockSignals(True)
                checkbox.setChecked(phase in previous)
                checkbox.blockSignals(False)
            return
        self.undo_history.clear()
        self.undo_button.setEnabled(False)
        self.render_all()

    def render_phases(self):
        phases = self.data.active_phases()
        for phase, page in self.phase_pages.items():
            page.setVisible(phase in phases)

    def make_list(self, key):
        listing = IndustryList(key)
        listing.move.connect(self.move_industries)
        listing.inspect.connect(self.inspect_industry)
        listing.setMinimumHeight(125)
        listing.setMaximumHeight(180)
        listing.setWordWrap(True)
        listing.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        listing.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        listing.customContextMenuRequested.connect(lambda point, w=listing: self.unassign_selected(w, point))
        self.module_lists[key] = listing
        return listing

    def unassign_selected(self, widget, point):
        item = widget.itemAt(point)
        if item and QMessageBox.question(self, "移回行业池", "将选中行业移回左侧行业池？") == QMessageBox.StandardButton.Yes:
            self.move_industry(item.data(Qt.ItemDataRole.UserRole), "pool")

    def move_industry(self, sid, target):
        self.move_industries([sid], target)

    def move_industries(self, ids, target):
        previous = dict(self.data.state["assignments"])
        try:
            self.data.assign_many(ids, target)
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "分类未保存", str(error))
            return
        if previous != self.data.state["assignments"]:
            self.undo_history.append(previous)
            self.undo_history = self.undo_history[-50:]
            self.undo_button.setEnabled(True)
        self.checked_industries.difference_update(ids)
        self.render_all()

    def toggle_multi(self, enabled):
        self.checked_industries.clear()
        self.pool.blockSignals(True)
        self.pool.clearSelection()
        self.pool.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection if enabled else QAbstractItemView.SelectionMode.SingleSelection)
        self.pool.multi_mode = enabled
        self.pool.blockSignals(False)
        self.multi_button.setText("取消多选" if enabled else "多选")
        self.render_pool()

    def pool_selection_changed(self):
        if not self.pool.multi_mode:
            return
        visible = {self.pool.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.pool.count())}
        self.checked_industries.difference_update(visible)
        self.checked_industries.update(item.data(Qt.ItemDataRole.UserRole) for item in self.pool.selectedItems())

    def undo_move(self):
        if not self.undo_history:
            return
        try:
            self.data.restore_assignments(self.undo_history[-1])
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "撤回失败", str(error))
            return
        self.undo_history.pop()
        self.undo_button.setEnabled(bool(self.undo_history))
        self.checked_industries.clear()
        self.render_all()

    def render_pool(self):
        self.pool.blockSignals(True)
        self.pool.clear()
        self.checked_industries.difference_update(self.data.state["assignments"])
        query = self.search.text().strip().lower().replace("pcb", "印制电路板")
        for sid, industry in self.data.industries.items():
            if sid in self.data.state["assignments"]:
                continue
            if query and query not in (industry["level1"] + industry["level2"] + industry["level3"]).lower():
                continue
            item = QListWidgetItem(f"{industry['level3']}  ·  {industry['stockCount']}只")
            item.setData(Qt.ItemDataRole.UserRole, sid)
            item.setToolTip(f"{industry['level1']} / {industry['level2']} / {industry['level3']}")
            self.pool.addItem(item)
            if self.pool.multi_mode and sid in self.checked_industries:
                item.setSelected(True)
        self.pool_title.setText(f"申万三级行业 · {self.pool.count()} / {len(self.data.industries)}")
        self.pool.blockSignals(False)

    def build_foundations(self):
        page = QDialog(self)
        page.setWindowTitle("阴阳底盘")
        page.resize(1000, 650)
        self.foundation_dialog = page
        layout = QVBoxLayout(page)
        header = QHBoxLayout()
        self.plane = QComboBox()
        for name in ["阳盘", "阴盘", "待核验"]:
            self.plane.addItem(name)
        self.plane.currentTextChanged.connect(lambda: self.render_foundations())
        header.addWidget(self.plane)
        self.count = QLabel()
        header.addWidget(self.count)
        header.addStretch()
        header.addWidget(self.split_button)
        self.confirm_foundation_button = QPushButton("确认阴阳底盘")
        self.confirm_foundation_button.clicked.connect(self.confirm_foundation)
        header.addWidget(self.confirm_foundation_button)
        layout.addLayout(header)
        split = QSplitter()
        self.modules_tree = QTreeWidget()
        self.modules_tree.setHeaderLabels(["模块", "股票数"])
        self.modules_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.modules_tree.currentItemChanged.connect(self.select_module)
        split.addWidget(self.modules_tree)
        self.stocks_tree = QTreeWidget()
        self.stocks_tree.setHeaderLabels(["代码", "名称", "申万三级", "自由流通市值（亿元）", "数据请求日"])
        self.stocks_tree.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        split.addWidget(self.stocks_tree)
        split.setSizes([300, 800])
        layout.addWidget(split, 1)

    def open_foundations(self):
        self.render_foundations()
        self.foundation_dialog.show()
        self.foundation_dialog.raise_()
        self.foundation_dialog.activateWindow()

    def open_filter_audit(self):
        if self.audit_dialog is None:
            from filter_audit_ui import FilterAuditDialog
            self.audit_dialog = FilterAuditDialog(self)
        self.audit_dialog.show()
        self.audit_dialog.raise_()
        self.audit_dialog.activateWindow()

    def render_all(self):
        self.groups = self.data.split()
        self.render_phases()
        self.render_pool()
        for widget in self.module_lists.values():
            widget.clear()
        for sid, key in self.data.state["assignments"].items():
            industry = self.data.industries[sid]
            item = QListWidgetItem(f"{industry['level3']}  ·  {industry['stockCount']}只")
            item.setData(Qt.ItemDataRole.UserRole, sid)
            item.setToolTip("右键选中行业可移回行业池")
            self.module_lists[key].addItem(item)
        snapshot = self.data.snapshot
        assigned = len(self.data.state["assignments"])
        from datetime import date
        requested = snapshot.get("requestedDate")
        stale = " · 非今日请求，需核对数据时效" if requested and requested != date.today().isoformat() else ""
        total = sum(len(self.groups[key][branch]) for key, _, _ in self.data.modules() for branch in ("阳盘", "阴盘", "待核验"))
        self.status.setText(f"已布局 {assigned} 个行业 · {total} 只股票\n自由流通市值 ≥500亿元为阳盘，＜500亿元为阴盘\n请求日期 {requested or '尚未获取'} · 采集时间 {snapshot.get('fetchedAt') or '—'}\n失败批次 {snapshot.get('failedBatches', 0)}{stale}\n请求日期不等于已验证的市值生效时间。")
        self.render_foundations()
        if hasattr(self, "filter_workspace"):
            self.filter_workspace.refresh_base()
        if hasattr(self, "confirm_filters_button"):
            self.refresh_workflow()
        self.render_structure()

    def render_structure(self):
        if not self.structure_dialog:
            return
        state = self.data.structure(self.groups)
        labels = {"unassigned": "尚未布局", "no_stocks": "已布局，暂无关联股票", "not_split": "已布局，尚未拆分",
                  "partial": "阴阳底盘 · 部分完成", "complete": "阴阳底盘 · 拆分完成"}
        self.structure_status.setText(labels[state["phase"]] if self.split_unlocked else "")
        from datetime import date
        requested = state.get("requestedDate")
        stale = bool(requested and requested != date.today().isoformat())
        if self.split_unlocked and stale:
            self.structure_status.setText("市值日期需核对")
        self.structure_status.setVisible(self.split_unlocked and (stale or state["phase"] in {"partial", "not_split", "no_stocks"}))
        self.structure_legend.setText(f"待核验 {state['pending']}只")
        self.structure_legend.setVisible(self.split_unlocked and state["pending"] > 0)
        if self.structure_view:
            visible_state = state if self.split_unlocked else {**state, "phase": "not_split" if state["industries"] else "unassigned"}
            self.structure_view.set_state(visible_state)

    def render_foundations(self):
        groups = self.groups
        plane = self.plane.currentText()
        current = self.modules_tree.currentItem()
        selected = current.data(0, Qt.ItemDataRole.UserRole) if current else None
        self.modules_tree.blockSignals(True)
        self.modules_tree.clear()
        modules = self.data.modules()
        total = sum(len(groups[key][plane]) for key, _, _ in modules)
        self.count.setText(f"{plane} · {total}只 · {len(modules)}个模块")
        pick = None
        for key, name, block in modules:
            item = QTreeWidgetItem(self.modules_tree, [f"{block} / {name}" if block == "政策实" else name, str(len(groups[key][plane]))])
            item.setData(0, Qt.ItemDataRole.UserRole, key)
            if key == selected:
                pick = item
        self.modules_tree.setCurrentItem(pick or self.modules_tree.topLevelItem(0))
        self.modules_tree.blockSignals(False)
        self.select_module(self.modules_tree.currentItem(), None)

    def select_module(self, item, previous):
        import math
        self.stocks_tree.clear()
        if not item:
            return
        key = item.data(0, Qt.ItemDataRole.UserRole)
        for stock, value in self.groups[key][self.plane.currentText()]:
            QTreeWidgetItem(self.stocks_tree, [stock["ticker"], stock["name"], stock["level3"],
                f"{value / 1e8:,.2f}" if value is not None and math.isfinite(value) and value > 0 else "—", self.data.snapshot.get("requestedDate") or "—"])

    def fetch_caps(self):
        if not self.refresh_workflow()[0]:
            QMessageBox.information(self, "请先确认分类", "完成并确认三级行业分类后，才能生成阴阳底盘。")
            return
        stocks = self.data.universe()
        if not stocks:
            QMessageBox.information(self, "尚未布局", "请先把申万三级行业拖入模块。")
            return
        tickers = [stock["ticker"] for stock in stocks]
        self.split_button.setEnabled(False)
        self.code_button.setEnabled(False)
        self.settings_button.setEnabled(False)
        self.tabs.setEnabled(False)
        self.progress.setRange(0, len(tickers))
        self.progress.show()
        self.worker = Worker(tickers)
        self.worker.signals.progress.connect(lambda value, total: (self.progress.setRange(0, total), self.progress.setValue(value)))
        def done(result):
            try:
                self.data.replace_snapshot(result, tickers)
                self.split_unlocked = True
                self.render_all()
                self.tabs.setCurrentIndex(0)
                self.statusBar().showMessage("拆分完成；未返回或无效市值的股票在待核验中")
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, "拆分未完成", str(exc))
            finally:
                self.finish()
        def failed(message):
            self.finish()
            QMessageBox.warning(self, "获取失败", message + "\n已保留上次数据。")
        self.worker.signals.result.connect(done)
        self.worker.signals.error.connect(failed)
        QThreadPool.globalInstance().start(self.worker)

    def finish(self):
        self.worker = None
        self.progress.hide()
        self.code_button.setEnabled(True)
        self.settings_button.setEnabled(True)
        self.tabs.setEnabled(True)
        self.refresh_workflow()

    def closeEvent(self, event):
        if self.worker or (hasattr(self, "filter_workspace") and self.filter_workspace.worker) or (hasattr(self, "board_workspace") and (self.board_workspace.worker or self.replay_workspace.worker)) or (self.audit_dialog and self.audit_dialog.worker):
            QMessageBox.information(self, "正在获取", "请等待本次数据请求完成。")
            event.ignore()
        else:
            if hasattr(self, "board_workspace"):
                for board in (self.board_workspace, self.replay_workspace):
                    board.stop()
                    if board.enrich_worker is not None:
                        board.enrich_worker.cancel()
                    if board.market_concept_worker is not None:
                        board.market_concept_worker.cancel()
                    board.chart_panel.close()
            for worker in self.concept_workers.values():
                worker.cancel()
            event.accept()


def main():
    if not (assets() / "seed.json").exists():
        print("This public edition has no private market universe. Run: python portfolio_demo.py")
        return
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--screenshot", type=Path)
    parser.add_argument("--foundation", action="store_true")
    parser.add_argument("--board", action="store_true")
    parser.add_argument("--demo-replay", type=Path)
    parser.add_argument("--check-ifind", action="store_true")
    parser.add_argument("--check-ifind-batch", action="store_true")
    parser.add_argument("--check-bundled-ifind", action="store_true")
    parser.add_argument("--check-default", action="store_true")
    parser.add_argument("--check-layout", action="store_true")
    parser.add_argument("--check-ui", action="store_true")
    parser.add_argument("--check-filter", action="store_true")
    parser.add_argument("--check-filter-live", action="store_true")
    parser.add_argument("--check-concept", action="store_true")
    parser.add_argument("--check-concept-ui", action="store_true")
    parser.add_argument("--check-chart", action="store_true")
    parser.add_argument("--check-windows", action="store_true")
    args = parser.parse_args()
    if args.demo_replay and (not args.data_dir or not args.board):
        parser.error("演示回放需要指定独立数据目录和看板")
    if args.check_windows:
        from windows_checks import main as check_windows
        check_windows()
        return
    if args.check_chart:
        from diagnose_stock_chart import main as check_chart
        if getattr(sys, "frozen", False):
            IFind.credential = staticmethod(lambda name: "")
        check_chart()
        return
    if args.check_default:
        import json
        import tempfile
        from bootstrap import initialize_v3
        try:
            with tempfile.TemporaryDirectory(prefix="matrix-default-check-") as folder:
                root = Path(folder) / "fresh"
                initialize_v3(root, Path(folder) / "no-old-profile")
                data = Foundation(root)
                count = len(data.state["assignments"])
                plans = len(data.state.get("filterPlansV3", {}).get("plans", {}))
                ok = count == 336 and plans == 32 and len(data.universe()) == 5568
                print(json.dumps({"ok": ok, "industries": count, "plans": plans, "stocks": len(data.universe())}), flush=True)
                if not ok:
                    sys.exit(1)
        except Exception as error:
            print(json.dumps({"ok": False, "errorType": type(error).__name__}), flush=True)
            sys.exit(1)
        return
    if args.check_filter_live:
        import json
        from filter_data import load_snapshot
        from filter_engine import run_pipeline
        try:
            if not IFind.bundled_credential("access"):
                raise RuntimeError("内置iFinD凭据不完整")
            IFind.credential = staticmethod(lambda name: "")
            stocks = [{"ticker": "688981.SH", "name": "中芯国际"}, {"ticker": "000001.SZ", "name": "平安银行"}]
            nodes = [{"kind": "exclude_st", "params": {}}, {"kind": "exclude_bj", "params": {}},
                     {"kind": "exclude_suspended", "params": {}},
                     {"kind": "price_ma", "params": {"period": 20}, "expression": "price > ma"},
                     {"kind": "volume_surge", "params": {"period": 5}}]
            asof = "2026-11-27"
            snapshot = load_snapshot(stocks, nodes, asof)
            result = run_pipeline(stocks, nodes, snapshot["records"], asof)
            from filter_engine import evaluate_rule
            volumes = {s["ticker"]: evaluate_rule(nodes[-1], snapshot["records"][s["ticker"]], asof) for s in stocks}
            ok = not snapshot["warnings"] and all(len(snapshot["records"][s["ticker"]].get("history", [])) >= 20 for s in stocks)
            ok = ok and all(stock["status"] != "待核验" for stock in result["stocks"])
            ok = ok and all(value[0] != "待核验" for value in volumes.values())
            print(json.dumps({"ok": ok, "date": asof, "dataVol": snapshot["dataVol"], "stocks": result["stocks"], "volumeTests": volumes}, ensure_ascii=False), flush=True)
            if not ok:
                sys.exit(1)
        except Exception as error:
            print(json.dumps({"ok": False, "errorType": type(error).__name__}), flush=True)
            sys.exit(1)
        return
    if args.check_filter:
        import json
        import tempfile
        from filter_engine import evaluate_rule
        from filter_transfer import export_v3, parse_v3
        app = QApplication(sys.argv[:1])
        try:
            with tempfile.TemporaryDirectory(prefix="matrix-filter-check-") as root:
                window = Window(root, enable3d=False, enable_concepts=False)
                workspace = window.filter_workspace
                collapsed = workspace.result_tree.isHidden()
                workspace.result_toggle.setChecked(True)
                expanded = not workspace.result_tree.isHidden()
                workspace.result_toggle.setChecked(False)
                toggle_ok = collapsed and expanded and workspace.result_tree.isHidden()
                workspace.add_node("exclude_bj", 0)
                workspace.add_node("price_ma", 1)
                workspace.pipeline.setCurrentRow(0)
                workspace.expression.setPlainText("price > ma and non_bj")
                workspace.save_expression()
                data = parse_v3(export_v3(window.data), window.data.industries)
                saved = data["filterPlansV3"]["plans"][workspace.scope_key]
                pending = evaluate_rule({"kind": "volume_surge", "params": {}}, {}, "2026-11-27")[0]
                expression_ok = len(saved) == 2 and saved[-1].get("expression") == "price > ma and non_bj"
                ok = expression_ok and pending == "待核验" and toggle_ok
                print(json.dumps({"ok": ok, "nodes": len(saved), "expressionPersisted": expression_ok, "pending": pending, "resultToggle": toggle_ok}, ensure_ascii=False), flush=True)
                window.close()
                if not ok:
                    sys.exit(1)
        except Exception as error:
            print(json.dumps({"ok": False, "errorType": type(error).__name__}), flush=True)
            sys.exit(1)
        return
    if args.check_concept_ui:
        import json
        import tempfile
        import time
        app = QApplication(sys.argv[:1])
        try:
            if not IFind.bundled_credential("access"):
                raise RuntimeError("内置iFinD凭据不完整")
            IFind.credential = staticmethod(lambda name: "")
            with tempfile.TemporaryDirectory(prefix="matrix-concept-check-") as root:
                window = Window(root, enable3d=False)
                sid, ticker = "851611.SI", "000027.SZ"
                stock = next(s for s in window.industry_stocks[sid] if s["ticker"] == ticker)
                window.industry_stocks[sid] = [stock]
                window.inspect_industry(sid)
                deadline = time.monotonic() + 75
                while window.concept_workers and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(.01)
                tags = window.detail_rows[ticker].data(2, Qt.ItemDataRole.UserRole)
                ok = (not window.concept_workers and window.detail_tree.topLevelItemCount() == 1 and
                      isinstance(tags, list) and bool(tags) and
                      window.detail_rows[ticker].text(2) == "、".join(tags[:2]) and
                      window.detail_rows[ticker].text(2) not in {"尚未获取", "获取中", "获取失败", "数据不完整", "概念缓存异常"} and
                      (window.data.seed.root / "concepts" / (ticker + ".json")).is_file())
                print(json.dumps({"ok": ok, "backgroundCache": ok, "fullConcepts": len(tags) if isinstance(tags, list) else 0}), flush=True)
                window.close()
                if not ok:
                    sys.exit(1)
        except Exception as error:
            print(json.dumps({"ok": False, "errorType": type(error).__name__}), flush=True)
            sys.exit(1)
        return
    if args.check_concept:
        import json
        try:
            if not IFind.bundled_credential("access"):
                raise RuntimeError("内置iFinD凭据不完整")
            IFind.credential = staticmethod(lambda name: "")
            client = IFind()
            result = client.concepts("000027.SZ")
            ok = result["ticker"] == "000027.SZ" and isinstance(result["allConcepts"], list)
            print(json.dumps({"ok": ok, "fullConcepts": len(result["allConcepts"]), "dataVol": client.volume}), flush=True)
            if not ok:
                sys.exit(1)
        except Exception as error:
            print(json.dumps({"ok": False, "errorType": type(error).__name__}), flush=True)
            sys.exit(1)
        return
    if args.check_ui:
        import json
        import tempfile
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        app = QApplication(sys.argv[:1])
        app.setStyle("Fusion")
        app.setStyleSheet(STYLE)
        try:
            with tempfile.TemporaryDirectory(prefix="matrix-ui-check-") as root:
                window = Window(root, enable3d=False, enable_concepts=False)
                window.show()
                app.processEvents()
                window.multi_button.click()
                for index in (0, 1):
                    item = window.pool.item(index)
                    rect = window.pool.visualItemRect(item)
                    QTest.mouseClick(window.pool.viewport(), Qt.MouseButton.LeftButton,
                                     pos=rect.topLeft() + QPoint(40, rect.height() // 2))
                selected = set(window.checked_industries)
                class Drop:
                    def source(self): return window.pool
                    def acceptProposedAction(self): pass
                window.module_lists["过去/upstream"].dropEvent(Drop())
                moved = len(window.data.state["assignments"])
                window.undo_button.click()
                icons = [window.code_button.icon(), window.settings_button.icon(), window.undo_button.icon(), window.concept_refresh.icon()]
                def has_ink(icon):
                    bitmap = icon.pixmap(18, 18).toImage()
                    return not bitmap.isNull() and any(bitmap.pixelColor(x, y).alpha() > 0
                                                       for y in range(bitmap.height()) for x in range(bitmap.width()))
                icon_ok = all(not icon.isNull() and has_ink(icon) for icon in icons)
                window.inspect_industry("851611.SI")
                detail = window.detail_tree.topLevelItemCount() == 29 and window.structure_view is None
                separated = (window.board_workspace.replay_button.isHidden() and
                             not window.board_workspace.live_button.isHidden() and
                             window.replay_workspace.live_button.isHidden() and
                             not window.replay_workspace.replay_button.isHidden() and
                             not hasattr(window.board_workspace, "scope") and
                             not hasattr(window.replay_workspace, "scope"))
                ok = (len(selected) == moved == 2 and not window.data.state["assignments"] and icon_ok and detail and
                      separated and [a.text() for a in window.code_menu.actions()] == ["导出代码", "导入代码"])
                print(json.dumps({"ok": ok, "selectedAndMoved": moved, "icons": icon_ok, "undo": not window.data.state["assignments"], "fireStocks": window.detail_tree.topLevelItemCount(), "lazy3d": window.structure_view is None, "separateFullMarket": separated}), flush=True)
                window.close()
                if not ok:
                    sys.exit(1)
        except Exception as error:
            print(json.dumps({"ok": False, "errorType": type(error).__name__}), flush=True)
            sys.exit(1)
        return
    if args.check_layout:
        import json
        import tempfile
        try:
            with tempfile.TemporaryDirectory(prefix="matrix-layout-check-") as root:
                source = Foundation(Path(root) / "source")
                target = Foundation(Path(root) / "target")
                ids = list(source.industries)[:3]
                source.set_active_phases(list(PHASES))
                source.assign(ids[0], "过去/upstream")
                source.assign(ids[1], "未来/process")
                source.assign(ids[2], "risk_virtual")
                target.assign(ids[0], "现在/upstream")
                target.import_layout(parse_code(export_code(source), target.industries))
                reloaded = Foundation(Path(root) / "target")
                ok = (reloaded.active_phases() == list(PHASES) and
                      reloaded.state["assignments"] == source.state["assignments"] and
                      bool(list((Path(root) / "target/backups").glob("*.json"))))
                print(json.dumps({"ok": ok, "industries": len(reloaded.state["assignments"]), "phases": len(reloaded.active_phases())}), flush=True)
                if not ok:
                    sys.exit(1)
        except Exception as error:
            print(json.dumps({"ok": False, "errorType": type(error).__name__}), flush=True)
            sys.exit(1)
        return
    if args.check_ifind or args.check_ifind_batch or args.check_bundled_ifind:
        import json
        import math
        try:
            if args.check_bundled_ifind:
                if not IFind.bundled_credential("access") or not IFind.bundled_credential("refresh"):
                    raise RuntimeError("内置iFinD凭据不完整")
                IFind.credential = staticmethod(lambda name: "")
            if args.check_ifind_batch:
                seed = json.loads((assets() / "seed.json").read_text(encoding="utf-8"))
                tickers = [stock["ticker"] for stock in seed["stocks"][:80]]
            else:
                tickers = ["688981.SH"]
            result = IFind().caps(tickers)
            values = [item.get("free_float_mv") for item in result["records"].values()]
            values = [value for value in values if value is not None and math.isfinite(value) and value > 0]
            ok = bool(values) and result["failedBatches"] == 0
            print(json.dumps({"ok": ok, "requested": len(tickers), "valid": len(values),
                              "yang": sum(value >= 50_000_000_000 for value in values),
                              "yin": sum(value < 50_000_000_000 for value in values),
                              "dataVol": result["dataVol"], "date": result["date"]}), flush=True)
            if not ok:
                sys.exit(1)
            return
        except Exception as error:
            message = str(error) if isinstance(error, RuntimeError) else "请检查本机连接和凭据"
            if "signs_" in message or len(message) > 250:
                message = "请检查本机连接和凭据"
            print(json.dumps({"ok": False, "errorType": type(error).__name__,
                              "message": message}, ensure_ascii=False), flush=True)
            sys.exit(1)
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("产业矩阵V3")
    app.setOrganizationName("IndustryMatrix")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    root = args.data_dir or Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
    if not args.data_dir:
        from bootstrap import initialize_v3
        old_root = root.parent / "产业矩阵V2"
        try:
            initialize_v3(root, old_root)
        except (OSError, ValueError) as error:
            QMessageBox.warning(None, "读取旧版布局失败", str(error))
            sys.exit(1)
    window = Window(root)
    window.show()
    if args.foundation:
        window.tabs.setCurrentIndex(0)
    elif args.board:
        window.tabs.setCurrentIndex(2)
    if args.demo_replay:
        window.setWindowTitle("产业矩阵 V5.5 · 六股隔离回放演示")
        window.tabs.setCurrentIndex(3)
        QTimer.singleShot(600, lambda: window.replay_workspace.load_demo_replay(args.demo_replay))
    if args.screenshot:
        def capture():
            window.grab().save(str(args.screenshot))
            app.quit()
        QTimer.singleShot(700, capture)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
