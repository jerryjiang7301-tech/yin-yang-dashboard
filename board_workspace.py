"""Compact board with sticky per-session signals and isolated minute replay."""
import copy
import bisect
import json
import math
import threading
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (QAbstractTableModel, QDate, QModelIndex, QObject, QRunnable,
                            Qt, QThreadPool, QTimer, Signal)
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QComboBox, QCompleter, QDateEdit, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu,
                               QMessageBox, QPushButton, QSplitter, QStyledItemDelegate, QTableView, QTabWidget, QTreeWidget,
                               QTreeWidgetItem, QToolButton, QVBoxLayout, QWidget)

from board_data import minutes, preparation_coverage, prepare, quotes, static_eligible_groups
from board_stats import distributions, module_concepts, rank_concept_stocks
from board_engine import (SHANGHAI, add_events, all_groups, before_market, configured_groups, during_lunch, during_market, event_configuration_id,
                          emergence_candidates, evaluate_tick, fresh_quote, replay_frames)
from core import assets, read_json, write_json
from filter_engine import requirements
from provider import IFind
from replay_store import ReplayStore, build_replay
from metadata_worker import MetadataWorker
from stock_chart import StockChartPanel
from startup_progress import StartupProgress
from historical_foundation import historical_groups, snapshot_foundation
from board_scoring import empty_score


class BarDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        fraction = index.data(Qt.ItemDataRole.UserRole)
        if fraction is None:
            return super().paint(painter, option, index)
        rect = option.rect.adjusted(4, 3, -4, -3)
        painter.save()
        painter.fillRect(rect, QColor("#e5ecea"))
        rect.setWidth(round(rect.width() * fraction))
        painter.fillRect(rect, QColor("#b04c5b"))
        painter.restore()


class TableModel(QAbstractTableModel):
    columns = [("代码", "ticker"), ("名称", "name"), ("首现", "first_emergence"), ("当前分", "current_score"), ("一级", "level1"), ("二级", "level2"),
               ("三级", "level3"), ("概念", "concept"), ("涨幅%", "change"), ("成交额", "amount"),
               ("自由市值", "free_float_mv"), ("地区", "region"),
               ("3日%", "change_3"), ("5日%", "change_5"),
               ("20日%", "change_20"), ("60日%", "change_60")]

    def __init__(self):
        super().__init__()
        self.rows = []
        self.sections = []
        self.signature = None
        self.stock_count = 0

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.columns[section][0]
        if role == Qt.ItemDataRole.ToolTipRole and orientation == Qt.Orientation.Horizontal:
            key = self.columns[section][1]
            if key in {"change_3", "change_5", "change_20", "change_60"}:
                return "当前价相对此前相应交易日收盘价的变化，历史收盘价采用所选日期前复权口径。"
            if key == "free_float_mv":
                return "阴阳底盘请求日的自由流通市值，非盘中逐笔更新。"
            if key == "region":
                return "iFinD 当前省份，历史回放并非历史时点地区。"
            if key == "concept":
                return "iFinD返回的当前完整概念，单元格空间不足时悬停查看；不代表历史时点概念。"
            if key == "amount":
                return "实时为iFinD当日累计成交额；分钟回放为分钟成交额累加，可能与日线终值有差异。"
            if key == "first_emergence":
                return "当日首次涌现时间；反复出现不重置。回放是演示口径。"
            if key == "current_score":
                return "当前分 = 起量活跃基础分 + 满足的审美条件数；审美条件每项加1分，不改变筛选结果，不代表收益预测。"
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if row.get("_section"):
            if role == Qt.ItemDataRole.BackgroundRole:
                return QBrush(QColor("#e7eeeb"))
            if role == Qt.ItemDataRole.FontRole:
                font = QFont()
                font.setBold(True)
                return font
            if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
                return row["_section"] if index.column() == 0 else ""
            return None
        if row.get("_blank"):
            return "" if role == Qt.ItemDataRole.DisplayRole else None
        if role == Qt.ItemDataRole.ForegroundRole:
            key = self.columns[index.column()][1]
            value = row.get("change") if key == "price" else row.get(key)
            if key in {"price", "change", "change_3", "change_5", "change_20", "change_60"} and isinstance(value, (int, float)) and math.isfinite(value):
                return QBrush(QColor("#bd3042" if value > 0 else "#17815c" if value < 0 else "#263536"))
        if role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return None
        key = self.columns[index.column()][1]
        value = row.get(key)
        if key == "current_score":
            return row.get("score_tooltip", "") if role == Qt.ItemDataRole.ToolTipRole else row.get("score_display", "")
        if value is None:
            return "—"
        if role == Qt.ItemDataRole.ToolTipRole:
            return str(value)
        if key == "ticker" and str(value).endswith((".SH", ".SZ", ".BJ")):
            return str(value).split(".")[0]
        if key == "time" and len(str(value)) >= 16:
            return str(value)[11:19]
        if key in {"free_float_mv", "amount"}:
            return f"{value / 1e8:.2f}"
        if key in {"price", "change", "change_3", "change_5", "change_20", "change_60"}:
            return f"{value:.2f}"
        return str(value)

    def replace(self, groups, values):
        new_rows = list(values)
        signature = tuple((row["scope"], row["ticker"]) for row in new_rows)
        self.stock_count = len(values)
        if signature == self.signature:
            previous = self.rows
            self.rows = new_rows
            runs = []
            for position, (before, after) in enumerate(zip(previous, new_rows)):
                changed = [column for column, (_, key) in enumerate(self.columns)
                           if before.get(key) != after.get(key) or (key == "current_score" and any(
                               before.get(field) != after.get(field) for field in ("score_display", "score_tooltip")))]
                if not changed:
                    continue
                bounds = (min(changed), max(changed))
                if runs and runs[-1][1] == position - 1 and runs[-1][2] == bounds:
                    runs[-1] = (runs[-1][0], position, bounds)
                else:
                    runs.append((position, position, bounds))
            for first, last, (left, right) in runs:
                self.dataChanged.emit(self.index(first, left), self.index(last, right))
            return False
        self.beginResetModel()
        self.rows, self.sections, self.signature = new_rows, [], signature
        self.endResetModel()
        return True


class DetailTable(QTableView):
    weights = (7, 9, 6, 4, 8, 8, 10, 16, 6, 7, 8, 6, 5, 5, 5, 5)
    minimums = (48, 68, 42, 44, 20, 20, 20, 24, 42, 20, 24, 20, 20, 20, 20, 20)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_columns()

    def fit_columns(self):
        if self.model() is None:
            return
        width = self.viewport().width()
        visible = [i for i in range(len(self.weights)) if not self.isColumnHidden(i)]
        total = sum(self.weights[i] for i in visible)
        if not visible:
            return
        extra = max(0, width-sum(self.minimums[i] for i in visible))
        widths = [self.minimums[i] + extra*self.weights[i]//total for i in visible]
        widths[-1] += max(0, width-sum(widths))
        for index, value in zip(visible, widths):
            self.setColumnWidth(index, value)


class Signals(QObject):
    result = Signal(object)
    error = Signal(str)
    progress = Signal(object)


class Task(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.signals = Signals()

    def run(self):
        try:
            value = self.fn()
        except Exception as error:
            message = str(error)
            if not message or "signs_" in message or len(message) > 160:
                message = "请检查 iFinD 网络、权限和数据"
            try:
                self.signals.error.emit(message)
            except RuntimeError:
                pass
            return
        try:
            self.signals.result.emit(value)
        except RuntimeError:
            if isinstance(value, dict) and value.get("path"):
                Path(value["path"]).unlink(missing_ok=True)


class BoardWorkspace(QWidget):
    def __init__(self, host, root, workspace_mode="live"):
        super().__init__(host)
        if workspace_mode not in {"live", "replay"}:
            raise ValueError("未知看板模式")
        self.workspace_mode = workspace_mode
        self.host, self.root = host, Path(root)
        self.client = IFind()
        self.quote_client = IFind(min_interval=0.05)
        self.groups = []
        self.display_groups = []
        self.signature = ""
        self.mode = "idle"
        self.poll_cycle = 0
        self.worker = None
        self.draining = False
        self.running = False
        self.cache = None
        self.cache_day = None
        self.cache_signature = None
        self.events = {}
        self.event_items = {}
        self.event_order = []
        self.event_config_id = None
        self.current = {}
        self.selected_scope = None
        self.frames = []
        self.replay_display_groups = None
        self.replay_store = None
        self.replay_cancel = None
        self.preopen_cancel = None
        self.concept_cache = {}
        self.region_cache = {}
        self.metadata_retry_until = {}
        self.enrich_worker = None
        self.concept_scope = None
        self.concept_selection = set()
        self.concept_manual_selection = False
        self.concept_snapshot = {"stocks": {}, "counts": {}, "missing": 0, "empty": 0}
        self.enrich_pool = QThreadPool(self)
        self.enrich_pool.setMaxThreadCount(1)
        self.enrich_update_timer = QTimer(self)
        self.enrich_update_timer.setSingleShot(True)
        self.enrich_update_timer.setInterval(100)
        self.enrich_update_timer.timeout.connect(self.show_details)
        self.initializing = False
        self.stats_signature = None
        self.structure_view = None
        self.structure_update_timer = QTimer(self)
        self.structure_update_timer.setSingleShot(True)
        self.structure_update_timer.setInterval(120)
        self.structure_update_timer.timeout.connect(self.render_structure_state)
        self.position = 0
        self.model_timestamp = ""
        self.timer = QTimer(self)
        self.timer.setInterval(10000)
        self.timer.timeout.connect(self.poll)
        self.freshness_timer = QTimer(self)
        self.freshness_timer.setInterval(1000)
        self.freshness_timer.timeout.connect(self.expire_quotes)
        self.opening_timer = QTimer(self)
        self.opening_timer.setSingleShot(True)
        self.opening_timer.timeout.connect(self.poll)
        self.replay_timer = QTimer(self)
        self.replay_timer.setInterval(5000)
        self.replay_timer.timeout.connect(self.next_frame)
        self.build_ui()

    def build_ui(self):
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.stock_search = QLineEdit()
        self.stock_search.setPlaceholderText("搜索名称 / 代码")
        self.stock_search.setClearButtonEnabled(True)
        self.stock_search.setMaximumWidth(300)
        self.search_model = QStandardItemModel(self)
        self.search_completer = QCompleter(self.search_model, self)
        self.search_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.search_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.search_completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.stock_search.setCompleter(self.search_completer)
        self.search_completer.activated[QModelIndex].connect(self.select_search_result)
        self.stock_search.returnPressed.connect(self.search_exact_stock)
        self.search_signature = None
        top.addWidget(self.stock_search)
        top.addStretch(1)
        default_day = QDate.currentDate()
        while default_day.dayOfWeek() > 5:
            default_day = default_day.addDays(-1)
        self.session = QDateEdit(default_day)
        self.session.setCalendarPopup(True)
        self.session.setDisplayFormat("yyyy-MM-dd")
        top.addWidget(self.session)
        self.replay_button = QPushButton("开始回放")
        self.replay_button.clicked.connect(self.start_replay)
        top.addWidget(self.replay_button)
        self.stop_replay_button = QPushButton("停止回放")
        self.stop_replay_button.clicked.connect(self.stop_replay)
        top.addWidget(self.stop_replay_button)
        self.refresh_period = QComboBox()
        self.refresh_period.addItem("10秒", 10000)
        self.refresh_period.addItem("5秒", 5000)
        self.refresh_period.setToolTip("实时轮询间隔；上一轮未完成时不会重叠请求")
        self.refresh_period.currentIndexChanged.connect(lambda: self.timer.setInterval(self.refresh_period.currentData()))
        top.addWidget(self.refresh_period)
        self.live_button = QPushButton("开始监测")
        self.live_button.setObjectName("primary")
        self.live_button.setToolTip("工作日08:00后可先准备，09:30自动开始接收行情")
        self.live_button.clicked.connect(self.toggle_live)
        top.addWidget(self.live_button)
        self.health = QLabel("● iFinD 未连接")
        self.health.setMinimumWidth(145)
        top.addWidget(self.health)
        self.model_time = QLabel("模型时间 --")
        self.model_time.setMinimumWidth(170)
        top.addWidget(self.model_time)
        for control in (self.session, self.replay_button, self.stop_replay_button):
            control.setVisible(self.workspace_mode == "replay")
        for control in (self.refresh_period, self.live_button):
            control.setVisible(self.workspace_mode == "live")
        layout.addLayout(top)
        self.state = QLabel("等待启动")
        self.state.setWordWrap(True)
        layout.addWidget(self.state)
        self.startup_progress = StartupProgress(self)
        layout.addWidget(self.startup_progress)
        split = self.board_split = QSplitter()
        split.setChildrenCollapsible(False)
        left = QWidget()
        left.setMinimumWidth(210)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_split = QSplitter(Qt.Orientation.Vertical)
        structure = QWidget()
        structure_layout = QVBoxLayout(structure)
        structure_layout.setContentsMargins(0, 0, 0, 0)
        structure_header = QHBoxLayout()
        self.structure_title = QLabel("顶层涌现")
        structure_header.addWidget(self.structure_title)
        structure_header.addStretch()
        structure_layout.addLayout(structure_header)
        self.structure_stages = QLabel("顶层 · 待定义     筛选层 · 待配置     底盘 · 待拆分")
        self.structure_stages.setWordWrap(True)
        structure_layout.addWidget(self.structure_stages)
        self.structure_container = QVBoxLayout()
        structure_layout.addLayout(self.structure_container, 1)
        self.structure_placeholder = QLabel("阴阳底盘")
        self.structure_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.structure_container.addWidget(self.structure_placeholder)
        left_split.addWidget(structure)
        lower = QWidget()
        lower_layout = QVBoxLayout(lower)
        lower_layout.setContentsMargins(0, 0, 0, 0)
        self.insight_tabs = QTabWidget()
        self.event_title = QLabel("当日涌现 · 条件待确认")
        event_page = QWidget()
        event_layout = QVBoxLayout(event_page)
        event_layout.setContentsMargins(0, 4, 0, 0)
        event_layout.addWidget(self.event_title)
        self.event_tree = QTreeWidget()
        self.event_tree.setRootIsDecorated(False)
        self.event_tree.setHeaderLabels(["名称", "代码"])
        self.event_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.event_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.event_tree.itemClicked.connect(self.select_event_scope)
        event_layout.addWidget(self.event_tree, 1)
        self.insight_tabs.addTab(event_page, "涌现 0")
        self.industry_summary, self.industry_stats = self.make_stats_page("三级行业")
        self.concept_summary, self.concept_stats = self.make_stats_page("概念")
        concept_layout = self.insight_tabs.widget(2).layout()
        concept_layout.insertWidget(0, QLabel("模块热门概念"))
        self.concept_stats.setColumnCount(2)
        self.concept_stats.setHeaderHidden(True)
        self.concept_stats.setAlternatingRowColors(True)
        self.concept_stats.setUniformRowHeights(True)
        self.concept_stats.setToolTip("勾选概念，按命中概念数查看当前模块股票。")
        for column in (0, 1):
            self.concept_stats.header().setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        self.concept_stats.setStyleSheet("QTreeWidget { font-size: 11px; } QTreeWidget::item { height: 20px; }")
        self.concept_stats.itemChanged.connect(self.concept_selection_changed)
        self.concept_member_title = QLabel("交集股票")
        concept_layout.addWidget(self.concept_member_title)
        self.concept_members = QTreeWidget()
        self.concept_members.setRootIsDecorated(False)
        self.concept_members.setAlternatingRowColors(True)
        self.concept_members.setUniformRowHeights(True)
        self.concept_members.setToolTip("点击股票，在右侧打开对应图表。")
        self.concept_members.setStyleSheet("QTreeWidget, QHeaderView::section { font-size: 10px; } QTreeWidget::item { height: 18px; }")
        self.concept_members.itemClicked.connect(self.open_concept_stock)
        concept_layout.addWidget(self.concept_members, 2)
        lower_layout.addWidget(self.insight_tabs)
        left_split.addWidget(lower)
        left_split.setSizes([340, 360])
        left_layout.addWidget(left_split, 1)
        split.addWidget(left)
        right = QWidget()
        right.setMinimumWidth(440)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        detail_head = QHBoxLayout()
        self.details_title = QLabel("股票明细")
        detail_head.addWidget(self.details_title, 1)
        self.column_button = QToolButton()
        self.column_button.setIcon(QIcon(str(assets() / "icons" / "ListFilter.svg")))
        self.column_button.setToolTip("显示字段")
        self.column_button.setAccessibleName("显示字段")
        self.column_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.column_menu = QMenu(self.column_button)
        self.column_button.setMenu(self.column_menu)
        detail_head.addWidget(self.column_button)
        right_layout.addLayout(detail_head)
        self.table = DetailTable()
        self.model = TableModel()
        self.table.setModel(self.model)
        self.table.clicked.connect(self.open_stock_chart)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setSortingEnabled(False)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.verticalHeader().setMinimumSectionSize(18)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setMinimumSectionSize(20)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.table.setStyleSheet("QTableView, QHeaderView::section { font-size: 11px; }")
        self.column_actions = {}
        preferences = read_json(self.root / "board-display.json", {})
        visible = preferences.get("columns") if isinstance(preferences, dict) else None
        if not isinstance(visible, list):
            visible = ["ticker", "name", "first_emergence", "level3", "concept", "change", "amount", "free_float_mv", "region"]
        if not isinstance(preferences, dict) or not preferences.get("returns_columns_v1"):
            visible = [*visible, "change_3", "change_5", "change_20", "change_60"]
        if not isinstance(preferences, dict) or not preferences.get("activity_column_v1"):
            visible = [*visible, "current_score"]
        visible = ["current_score" if key == "activity_score" else key for key in visible]
        for column, (label, key) in enumerate(self.model.columns):
            action = self.column_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(key in {"ticker", "name"} or key in visible)
            action.setEnabled(key not in {"ticker", "name"})
            self.column_actions[key] = action
            self.table.setColumnHidden(column, not action.isChecked())
            action.toggled.connect(lambda checked, col=column: self.toggle_column(col, checked))
        right_layout.addWidget(self.table, 1)
        split.addWidget(right)
        self.chart_panel = StockChartPanel(self, lambda: self.model_timestamp if self.running else "")
        split.addWidget(self.chart_panel)
        split.setSizes([280, 780, 500])
        layout.addWidget(split, 1)

    def make_stats_page(self, title):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 4, 0, 0)
        summary = QLabel("当前通过筛选 · 0只")
        summary.setWordWrap(True)
        layout.addWidget(summary)
        tree = QTreeWidget()
        tree.setRootIsDecorated(False)
        tree.setHeaderLabels([title, "股票数", "分布"])
        tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        tree.setItemDelegateForColumn(2, BarDelegate(tree))
        layout.addWidget(tree, 1)
        self.insight_tabs.addTab(page, title)
        return summary, tree

    def showEvent(self, event):
        super().showEvent(event)
        if self.structure_view is None and getattr(self.host, "enable3d", False):
            from structure_view import StructureView
            self.structure_view = StructureView(compact=True, emergence=True)
            self.structure_view.bridge.scopeClicked.connect(self.select_scene_scope)
            self.structure_placeholder.hide()
            self.structure_container.addWidget(self.structure_view, 1)
        self.update_structure()

    def update_structure(self):
        states = getattr(self.host, "workflow_states", (False, False, False))
        filters = "已确认" if states[2] else "待配置"
        base = "已确认" if states[1] else "待拆分"
        count = len(self.active_events())
        top = f"回放当前 {count}" if self.mode == "replay" else f"当前涌现 {count}"
        self.structure_stages.setText(f"顶层 · {top}   |   筛选层 · {filters}   |   底盘 · {base}")
        if self.structure_view is not None and not self.structure_update_timer.isActive():
            self.structure_update_timer.start()

    def render_structure_state(self):
        if self.structure_view is None or not hasattr(self.host, "groups"):
            return
        states = getattr(self.host, "workflow_states", (False, False, False))
        state = self.host.data.structure(self.host.groups)
        if not states[1]:
            state = {**state, "phase": "not_split" if state["industries"] else "unassigned"}
        counts = {}
        for row in self.active_events().values():
            counts[row["scope"]] = counts.get(row["scope"], 0) + 1
        state = {**state, "mode": "emergence", "selectedScope": self.selected_scope, "modules": [
            {**module, "yang": counts.get("阳盘|" + module["id"], 0),
             "yin": counts.get("阴盘|" + module["id"], 0), "pending": 0}
            for module in state["modules"]]}
        self.structure_view.set_state(state)

    def toggle_column(self, column, checked):
        self.table.setColumnHidden(column, not checked)
        self.table.fit_columns()
        preferences = read_json(self.root / "board-display.json", {})
        if not isinstance(preferences, dict):
            preferences = {}
        preferences["columns"] = [key for key, action in self.column_actions.items() if action.isChecked()]
        preferences["activity_column_v1"] = True
        preferences["returns_columns_v1"] = True
        write_json(self.root / "board-display.json", preferences)

    def rebuild_search(self):
        rows = [(group["scope"], stock["ticker"], stock["name"], group["title"])
                for group in self.display_groups for stock in group["stocks"]]
        signature = tuple(rows)
        if signature == self.search_signature:
            return
        self.search_signature = signature
        self.search_model.clear()
        for scope, ticker, name, title in rows:
            item = QStandardItem(f"{name} {ticker} · {title}")
            item.setData({"scope": scope, "ticker": ticker, "name": name}, Qt.ItemDataRole.UserRole)
            self.search_model.appendRow(item)

    def search_exact_stock(self):
        text = self.stock_search.text().strip().casefold()
        for scope, ticker, name, _ in self.search_signature or ():
            if text in {ticker.casefold(), ticker.split(".")[0], name.casefold()}:
                self.locate_stock({"scope": scope, "ticker": ticker, "name": name})
                return

    def select_search_result(self, index):
        value = index.data(Qt.ItemDataRole.UserRole)
        if isinstance(value, dict):
            self.locate_stock(value)

    def locate_stock(self, value):
        self.select_scene_scope(value["scope"])
        group = next((group for group in self.display_groups if group["scope"] == value["scope"]), None)
        if group is None:
            return
        self.stock_search.setText(f"{value['name']} {value['ticker']}")
        self.stock_search.setToolTip(group["title"])
        for index, row in enumerate(self.model.rows):
            if row["ticker"] == value["ticker"]:
                self.table.selectRow(index)
                self.table.scrollTo(self.model.index(index, 0))
                break
        asof = self.model_timestamp
        if not asof:
            asof = (datetime.now(SHANGHAI).strftime("%Y-%m-%d %H:%M:%S") if self.workspace_mode == "live"
                    else self.session.date().toString("yyyy-MM-dd") + " 09:30:00")
        self.chart_panel.open_stock(value["ticker"], value["name"], asof,
                                    follow=self.workspace_mode == "live" and self.running)

    @staticmethod
    def fill_stats(tree, counts):
        tree.clear()
        ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        maximum = ordered[0][1] if ordered else 1
        for label, count in ordered:
            item = QTreeWidgetItem(tree, [label, str(count), ""])
            item.setData(2, Qt.ItemDataRole.UserRole, count / maximum)

    def show_statistics(self, rows):
        signature = (self.selected_scope, tuple(sorted((str(row.get("ticker") or ""), str(row.get("level3") or "")) for row in rows)))
        if signature == self.stats_signature:
            return
        self.stats_signature = signature
        def lookup(ticker):
            return self.concept_cache.get(ticker, {"tags": None})
        stats = distributions(rows, lookup)
        label = "当日区域涌现" if self.selected_scope else "当前通过筛选"
        self.industry_summary.setText(f"{label} · {stats['total']}只 · 行业缺失 {stats['missing_industry']}只")
        self.fill_stats(self.industry_stats, stats["industries"])
        if self.concept_scope != self.selected_scope:
            self.concept_scope = self.selected_scope
            self.concept_manual_selection = False
            self.concept_selection.clear()
        self.concept_snapshot = module_concepts(rows if self.selected_scope else [], lookup)
        snapshot = self.concept_snapshot
        if not self.selected_scope:
            self.concept_summary.setText("请选择结构模块")
        else:
            title = next((group["title"] for group in self.display_groups if group["scope"] == self.selected_scope), "当前模块")
            self.concept_summary.setText(f"{title} · {len(snapshot['stocks'])}只\n概念缺失 {snapshot['missing']}只 · 无概念 {snapshot['empty']}只 · 当前概念")
        self.concept_summary.setToolTip("使用股票的完整当前概念；历史回放不是历史时点概念。")
        ordered = sorted(snapshot["counts"], key=lambda name: (-snapshot["counts"][name], name))
        if not self.concept_manual_selection:
            self.concept_selection = set(ordered[:3])
        ordered += sorted(self.concept_selection - set(ordered))
        self.render_concept_choices(ordered)
        self.render_concept_members()

    def render_concept_choices(self, ordered):
        position = self.concept_stats.verticalScrollBar().value()
        self.concept_stats.blockSignals(True)
        self.concept_stats.setUpdatesEnabled(False)
        self.concept_stats.clear()
        for offset in range(0, len(ordered), 2):
            item = QTreeWidgetItem(self.concept_stats)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            for column, name in enumerate(ordered[offset:offset + 2]):
                item.setText(column, f"{name}  {self.concept_snapshot['counts'].get(name, 0)}只")
                item.setToolTip(column, name)
                item.setData(column, Qt.ItemDataRole.UserRole, name)
                item.setCheckState(column, Qt.CheckState.Checked if name in self.concept_selection else Qt.CheckState.Unchecked)
        self.concept_stats.setUpdatesEnabled(True)
        self.concept_stats.blockSignals(False)
        self.concept_stats.verticalScrollBar().setValue(position)

    def concept_selection_changed(self, item, column):
        if column not in (0, 1):
            return
        name = item.data(column, Qt.ItemDataRole.UserRole)
        if not name:
            return
        self.concept_manual_selection = True
        if item.checkState(column) == Qt.CheckState.Checked:
            self.concept_selection.add(name)
        else:
            self.concept_selection.discard(name)
        self.render_concept_members()

    def render_concept_members(self):
        counts = self.concept_snapshot["counts"]
        selected = sorted(self.concept_selection, key=lambda name: (-counts.get(name, 0), name))
        rows = rank_concept_stocks(self.concept_snapshot, selected)
        self.concept_member_title.setText(f"交集股票 · 已选 {len(selected)} 个概念 · {len(rows)}只")
        position = self.concept_members.verticalScrollBar().value()
        current = self.concept_members.currentItem()
        current_ticker = current.data(0, Qt.ItemDataRole.UserRole) if current else None
        self.concept_members.setUpdatesEnabled(False)
        self.concept_members.clear()
        self.concept_members.setColumnCount(len(selected) + 2)
        self.concept_members.setHeaderLabels(["股票", *selected, "命中"])
        header = self.concept_members.header()
        for column in range(len(selected) + 2):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
        for column, name in enumerate(selected, 1):
            width = max(34, min(76, header.fontMetrics().horizontalAdvance(name) + 8))
            self.concept_members.setColumnWidth(column, width)
            self.concept_members.headerItem().setToolTip(column, name)
        self.concept_members.setColumnWidth(len(selected) + 1, 40)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for stock in rows:
            marks = ["●" if name in stock["tags"] else "—" for name in selected]
            item = QTreeWidgetItem(self.concept_members, [stock["name"], *marks, f"{stock['hits']}/{len(selected)}"])
            item.setData(0, Qt.ItemDataRole.UserRole, stock["ticker"])
            item.setToolTip(0, stock["ticker"] + " · " + "、".join(sorted(stock["tags"])))
            if stock["ticker"] == current_ticker:
                self.concept_members.setCurrentItem(item)
            for column, mark in enumerate(marks, 1):
                if mark == "●":
                    item.setForeground(column, QBrush(QColor("#ae4054")))
        self.concept_members.setUpdatesEnabled(True)
        self.concept_members.verticalScrollBar().setValue(position)

    def open_concept_stock(self, item, _column):
        ticker = item.data(0, Qt.ItemDataRole.UserRole)
        for index, row in enumerate(self.model.rows):
            if row.get("ticker") == ticker:
                self.table.selectRow(index)
                self.table.scrollTo(self.model.index(index, 0))
                self.open_stock_chart(self.model.index(index, 0))
                break

    def schedule_enrichment(self, rows):
        if not getattr(self.host, "enable_concepts", True) or self.enrich_worker is not None:
            return
        now = time.monotonic()
        missing = list(dict.fromkeys(row["ticker"] for row in rows if row.get("ticker") and
                       (self.concept_cache.get(row["ticker"], {}).get("tags") is None or row["ticker"] not in self.region_cache)
                       and now >= self.metadata_retry_until.get(row["ticker"], 0)))
        if not missing:
            return
        task = MetadataWorker(missing, self.root)
        self.enrich_worker = task
        def done(values):
            for ticker, value in values.items():
                concepts = value.get("concepts")
                if concepts is not None:
                    self.concept_cache[ticker] = {"tags": concepts, "text": "、".join(concepts) if concepts else "暂无概念"}
                if value.get("region"):
                    self.region_cache[ticker] = value["region"]
                if concepts is None or not value.get("region"):
                    self.metadata_retry_until[ticker] = time.monotonic() + 60
                else:
                    self.metadata_retry_until.pop(ticker, None)
            self.stats_signature = None
            if not self.enrich_update_timer.isActive():
                self.enrich_update_timer.start()
        def finished(failed):
            self.enrich_worker = None
            for ticker in failed:
                self.metadata_retry_until[ticker] = time.monotonic() + 60
            self.show_details()
        task.signals.batch.connect(done)
        task.signals.done.connect(finished)
        self.enrich_pool.start(task)

    def open_stock_chart(self, index):
        if not index.isValid() or index.row() >= len(self.model.rows):
            return
        row = self.model.rows[index.row()]
        if not row.get("ticker"):
            return
        first = self.events.get((row.get("scope"), row["ticker"]), {})
        asof = self.model_timestamp or row.get("time") or first.get("time")
        self.chart_panel.open_stock(row["ticker"], row.get("name") or row["ticker"], asof,
                                     follow=self.workspace_mode == "live" and self.running)

    def set_health(self, message, color):
        colors = {"gray": "#667679", "green": "#18804c", "amber": "#9b661b", "red": "#b63343"}
        self.health.setText("● iFinD " + message)
        self.health.setStyleSheet("color:" + colors[color] + ";font-weight:600;")

    def refresh_scopes(self):
        self.stats_signature = None
        groups = (self.replay_display_groups if self.workspace_mode == "replay" and self.mode == "replay"
                  and self.replay_display_groups is not None else all_groups(self.host.data))
        self.display_groups = groups
        self.rebuild_search()
        active = [group for group in groups if group["nodes"] and group["stocks"]]
        if not self.running and not self.worker and not self.replay_timer.isActive():
            changed = bool(self.signature and self.fingerprint(self.chosen_groups()) != self.signature)
            if changed:
                self.current = {}
                self.frames = []
                self.signature = ""
                self.mode = "idle"
                self.set_health("已停止", "gray")
            self.groups = self.chosen_groups()
            self.show_events()
            self.show_details()
            if changed:
                self.state.setText("底盘或筛选条件已更改，请重新运行")
            elif self.mode != "replay" or not self.frames:
                self.state.setText(f"区域 {len(groups)} · 可监测 {len(active)} · {sum(len(g['stocks']) for g in active)} 只股票")

    def visible_groups(self):
        return self.display_groups

    def chosen_groups(self):
        return configured_groups(self.host.data)

    @staticmethod
    def fingerprint(groups):
        return json.dumps(groups, sort_keys=True, ensure_ascii=False, separators=(",", ":"))

    def invalidate_configuration(self):
        self.stop()
        self.current = {}
        self.events = {}
        self.event_config_id = None
        self.frames = []
        self.signature = ""
        self.mode = "idle"
        self.show_events()
        self.show_details()
        self.state.setText("底盘或筛选条件已更改，请重新运行")

    def select_event_scope(self, item, _column):
        scope = item.data(0, Qt.ItemDataRole.UserRole)
        self.select_scene_scope(scope)
        ticker = item.data(0, Qt.ItemDataRole.UserRole + 1)
        for index, row in enumerate(self.model.rows):
            if row.get("ticker") == ticker:
                self.open_stock_chart(self.model.index(index, 0))
                break

    def select_scene_scope(self, scope):
        if scope not in {group["scope"] for group in self.display_groups}:
            return
        if scope != self.selected_scope and self.enrich_worker is not None:
            self.enrich_worker.cancel()
        self.selected_scope = scope
        self.show_details()
        self.highlight_scope()
        QTimer.singleShot(0, lambda: self.table.horizontalScrollBar().setValue(0))

    def clear_event_scope(self):
        self.selected_scope = None
        self.show_details()
        self.highlight_scope()
        QTimer.singleShot(0, lambda: self.table.horizontalScrollBar().setValue(0))

    def highlight_scope(self):
        if self.structure_view is not None:
            if self.structure_view.state is not None:
                self.structure_view.state["selectedScope"] = self.selected_scope
            self.structure_view.page().runJavaScript("window.setSelectedScope?.(" + json.dumps(self.selected_scope) + ")")

    def show_details(self):
        groups = [group for group in self.display_groups if group["scope"] == self.selected_scope]
        scopes = {group["scope"] for group in groups}
        values = []
        for key, first in self.active_events().items():
            if first["scope"] not in scopes:
                continue
            latest = self.current.get(key)
            missing = {name: None for name in ("price", "change", "amount", "time", "change_3", "change_5", "change_20", "change_60", "activity_score", "activity")}
            score = {key: latest.get(key, default) for key, default in empty_score().items()} if latest else empty_score()
            values.append({**first, **(latest if latest is not None else missing), **score, "status": "通过", "first_emergence": str(first["time"])[11:19]})
        for row in values:
            cached_concept = self.concept_cache.get(row["ticker"])
            if cached_concept and cached_concept.get("tags") is not None:
                row["concept"] = cached_concept["text"]
            if row["ticker"] in self.region_cache:
                row["region"] = self.region_cache[row["ticker"]]
        values.sort(key=lambda row: (row["group"], row["ticker"]))
        title = f"{groups[0]['title']} · 涌现 {len(values)}" if groups else "股票明细"
        self.details_title.setText(title)
        self.show_statistics(values)
        if self.model.replace(groups, values):
            self.table.clearSpans()
        self.schedule_enrichment(values)

    def show_events(self):
        rows = list(self.active_events().values())
        keys = {(row["scope"], row["ticker"]) for row in rows}
        if set(self.event_items) - keys:
            self.event_tree.clear()
            self.event_items.clear()
            self.event_order.clear()
        for row in rows:
            key = (row["scope"], row["ticker"])
            if key in self.event_items:
                continue
            order = (row["time"], row["ticker"], row["scope"])
            position = bisect.bisect_right(self.event_order, order)
            index = len(self.event_order) - position
            self.event_order.insert(position, order)
            item = QTreeWidgetItem([row["name"], row["ticker"]])
            item.setData(0, Qt.ItemDataRole.UserRole, row["scope"])
            item.setData(0, Qt.ItemDataRole.UserRole + 1, row["ticker"])
            item.setToolTip(0, row["group"])
            self.event_tree.insertTopLevelItem(index, item)
            self.event_items[key] = item
        if self.mode == "replay":
            self.event_title.setText(f"回放演示 · 当前涌现 {len(rows)}")
        else:
            self.event_title.setText(f"当前涌现 · {len(rows)}")
        self.insight_tabs.setTabText(0, f"涌现 {len(rows)}")
        self.update_structure()

    def active_events(self):
        return {key: first for key, first in self.events.items()
                if self.current.get(key, {}).get("status") == "通过"}

    def reset_view(self):
        self.events, self.current, self.selected_scope = {}, {}, None
        self.show_events()
        self.show_details()

    def event_path(self, session, configuration=None):
        suffix = "-" + configuration if configuration else ""
        return self.root / ("emergence-" + session + suffix + ".json")

    def load_events(self, session, configuration=None):
        data = read_json(self.event_path(session, configuration), {"session": session, "events": [], "configuration": configuration})
        if not isinstance(data, dict) or data.get("session") != session or not isinstance(data.get("events"), list):
            raise ValueError("当日涌现记录格式异常，未覆盖")
        if configuration and data.get("configuration") != configuration:
            raise ValueError("当日涌现记录与当前方案不一致，未覆盖")
        output = {}
        for row in data["events"]:
            if not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in ("scope", "ticker", "name", "time", "group")):
                raise ValueError("当日涌现记录格式异常，未覆盖")
            output[(row["scope"], row["ticker"])] = row
        return output

    def save_events(self, session):
        write_json(self.event_path(session, self.event_config_id), {"session": session, "configuration": self.event_config_id, "events": list(self.events.values())})

    def launch(self, fn, on_result, guard=None):
        if self.worker:
            return
        self.worker = Task(fn)
        task = self.worker
        def done(value):
            if self.worker is not task:
                return
            self.worker = None
            if guard is not None and not guard():
                if isinstance(value, dict) and value.get("path"):
                    Path(value["path"]).unlink(missing_ok=True)
                if self.running:
                    self.poll()
                return
            on_result(value)
        def fail(message):
            if self.worker is not task:
                return
            self.worker = None
            if guard is not None and not guard():
                if self.running:
                    self.poll()
                return
            if not (during_lunch(datetime.now(SHANGHAI)) and datetime.now(SHANGHAI).date().isoformat() == self.cache_day):
                self.current = {}
                self.show_events()
                self.show_details()
            self.set_health("请求失败", "red")
            self.state.setText(message + (" · 将自动重试" if self.running else ""))
            if self.initializing and self.running:
                self.startup_progress.finish(message + " · 将自动重试")
            if self.workspace_mode == "replay":
                self.session.setEnabled(True)
                self.replay_button.setEnabled(True)
        self.worker.signals.result.connect(done)
        self.worker.signals.error.connect(fail)
        QThreadPool.globalInstance().start(self.worker)

    def stop(self):
        self.initializing = False
        self.startup_progress.stop()
        self.poll_cycle += 1
        self.draining = False
        if self.preopen_cancel is not None:
            self.preopen_cancel.set()
            self.preopen_cancel = None
        if self.replay_cancel is not None:
            self.replay_cancel.set()
            self.replay_cancel = None
        if self.replay_store is not None:
            self.replay_store.close()
            self.replay_store = None
        self.running = False
        self.timer.stop()
        self.freshness_timer.stop()
        self.opening_timer.stop()
        self.replay_timer.stop()
        if self.workspace_mode == "replay":
            self.session.setEnabled(True)
            self.replay_button.setEnabled(True)
        self.live_button.setText("开始监测")
        self.current = {}
        self.show_events()
        self.show_details()
        self.set_health("已停止", "gray")

    def stop_replay(self):
        self.stop()
        self.state.setText("回放已停止")

    def expire_quotes(self):
        if not self.running or not self.current:
            return
        now = datetime.now(SHANGHAI)
        if during_lunch(now) and now.date().isoformat() == self.cache_day:
            return
        age = max(15, self.timer.interval() // 1000 * 3)
        fresh = {key: row for key, row in self.current.items() if fresh_quote(row.get("time"), now, age)}
        if len(fresh) != len(self.current):
            self.current = fresh
            self.show_events()
            self.show_details()
            self.set_health("行情不完整或过期", "amber")

    def toggle_live(self):
        if self.workspace_mode != "live":
            return
        if self.running:
            self.stop()
            self.set_health("已停止", "gray")
            self.state.setText("监测已停止")
            return
        if self.worker:
            QMessageBox.information(self, "请求尚未结束", "请等待上一轮请求结束后再启动。")
            return
        other = getattr(self.host, "replay_workspace", None)
        if other and (other.worker or other.replay_timer.isActive()):
            QMessageBox.information(self, "回放进行中", "请先停止回放并等待后台任务结束，再启动实盘监测。")
            return
        if not self.host.require_board_ready():
            return
        if getattr(self.host, "audit_dialog", None) and self.host.audit_dialog.worker:
            QMessageBox.information(self, "测试进行中", "请等全库测试结束后再启动监测。")
            return
        now = datetime.now(SHANGHAI)
        if not (before_market(now) or during_market(now)):
            self.set_health("休市 / 未连接", "gray")
            QMessageBox.information(self, "当前非准备或交易时段", "可在工作日 08:00 后开始盘前准备，或在交易时段启动监测。")
            return
        groups = self.chosen_groups()
        if not groups:
            QMessageBox.information(self, "没有可监测区域", "请先完成行业分类、生成阴阳底盘并为区域添加筛选积木。")
            return
        needs = requirements([node for group in groups for node in group["nodes"]])
        if "volume" in needs["history_fields"] and not needs["volume_activity"]:
            QMessageBox.warning(self, "实时成交量待核验", "当前区域包含成交量条件。实时成交量口径尚未核验，暂不能启动实时监测；可以先进行分钟回放。")
            return
        day = now.date().isoformat()
        if self.host.data.snapshot.get("requestedDate") != day:
            QMessageBox.warning(self, "底盘日期需更新", "请先生成当日阴阳底盘。")
            return
        count = len({stock["ticker"] for group in groups for stock in group["stocks"]})
        config_id = event_configuration_id(configured_groups(self.host.data))
        try:
            events = self.load_events(day, config_id)
            if not self.event_path(day, config_id).exists() and self.event_path(day).exists():
                old = self.load_events(day)
                if old:
                    QMessageBox.information(self, "旧记录已保留", "旧版当日记录未绑定筛选方案，已保存在原文件；当前看板只展示本方案的记录。")
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "涌现记录不可用", str(error))
            return
        self.stop()
        signature = self.fingerprint(groups)
        if self.cache_day != day or self.cache_signature != signature:
            self.cache = None
        self.groups, self.signature = copy.deepcopy(groups), signature
        self.events, self.current, self.selected_scope = events, {}, None
        self.event_config_id = config_id
        self.mode = "live"
        self.model_timestamp = ""
        self.model_time.setText("模型时间 --")
        self.show_events()
        self.show_details()
        self.cache_day = day
        self.running = True
        self.initializing = True
        self.live_button.setText("停止监测")
        self.timer.start()
        self.freshness_timer.start()
        if before_market(now):
            opening = now.replace(hour=9, minute=30, second=0, microsecond=0)
            self.opening_timer.start(max(1, round((opening - now).total_seconds() * 1000)))
        self.poll()

    def prepare_for_open(self, groups, day):
        self.poll_cycle += 1
        cycle = self.poll_cycle
        cancel = threading.Event()
        self.preopen_cancel = cancel
        signals = Signals()
        self.partial_signals = signals
        def progress(payload):
            if self.running and cycle == self.poll_cycle:
                stage, done, total = payload
                self.startup_progress.update_stage(stage, done, total)
        signals.result.connect(progress)
        self.set_health("盘前准备" if before_market(datetime.now(SHANGHAI)) else "基础数据准备", "amber")
        self.state.clear()
        self.startup_progress.begin("准备基础数据")
        def fetch():
            data = prepare(groups, day, self.client, self.host.data.seed, prune_static=True,
                           progress=lambda stage, done, total: signals.result.emit((stage, done, total)),
                           cancelled=cancel.is_set, scoring=True)
            return {"prepared": data, "coverage": preparation_coverage(groups, data, day)}
        def finish(value):
            if not self.running or cycle != self.poll_cycle:
                return
            self.preopen_cancel = None
            if self.fingerprint(self.chosen_groups()) != self.signature:
                self.invalidate_configuration()
                return
            self.cache = value["prepared"]
            self.cache_signature = self.signature
            coverage = value["coverage"]
            self.set_health("盘前准备完成" if not coverage["unknown"] else "盘前数据待核验", "amber")
            self.state.setText(f"盘前准备 · {coverage['eligible']}只 · 待核验 {coverage['unknown']}只 · 等待开盘行情")
            self.startup_progress.finish(f"基础数据就绪 · {coverage['eligible']}只 · 待核验{coverage['unknown']}只")
            now = datetime.now(SHANGHAI)
            if during_market(now) or not before_market(now):
                self.poll()
        self.launch(fetch, finish, guard=lambda: self.running and cycle == self.poll_cycle)

    def poll(self):
        if not self.running or self.worker or self.draining:
            return
        now = datetime.now(SHANGHAI)
        if before_market(now) and now.date().isoformat() == self.cache_day:
            if self.fingerprint(self.chosen_groups()) != self.signature:
                self.invalidate_configuration()
            elif self.cache is None or self.cache_signature != self.signature:
                self.prepare_for_open(self.groups, self.cache_day)
            return
        if during_lunch(now) and now.date().isoformat() == self.cache_day:
            self.set_health("午间休市", "gray")
            self.state.setText("午间休市 · 保留上午最后有效行情，下午自动继续监测")
            return
        if not during_market(now) or now.date().isoformat() != self.cache_day:
            self.stop()
            self.current = {}
            self.show_details()
            self.set_health("休市 / 已停止", "gray")
            self.state.setText("已停止监测，保留当日涌现记录")
            return
        if self.fingerprint(self.chosen_groups()) != self.signature:
            self.invalidate_configuration()
            return
        if self.cache is None or self.cache_signature != self.signature:
            self.prepare_for_open(self.groups, self.cache_day)
            return
        groups, day, cached = self.groups, self.cache_day, self.cache
        emerged_keys = set(self.events)
        max_age = max(15, self.timer.interval() // 1000 * 3)
        self.poll_cycle += 1
        cycle = self.poll_cycle
        partial_signals = Signals()
        self.partial_signals = partial_signals
        first_round = self.initializing
        if first_round:
            self.startup_progress.begin("接收首轮行情", reset=False)
        def quote_progress(payload):
            if first_round and self.running and cycle == self.poll_cycle:
                self.startup_progress.update_stage("接收首轮行情", payload[0], payload[1])
        partial_signals.progress.connect(quote_progress)
        pending = []
        scheduled = False
        def flush_partial():
            nonlocal scheduled
            scheduled = False
            if not self.running or cycle != self.poll_cycle or self.fingerprint(self.chosen_groups()) != self.signature:
                pending.clear()
                return
            now = datetime.now(SHANGHAI)
            if not during_market(now) or now.date().isoformat() != day:
                pending.clear()
                return
            payload, pending[:] = pending[:300], pending[300:]
            self.current = {key: row for key, row in self.current.items() if fresh_quote(row.get("time"), now, max_age)}
            rows = [row for row in payload if fresh_quote(row.get("time"), now, max_age)]
            if rows:
                self.model_timestamp = max(self.model_timestamp, *(str(row["time"]) for row in rows))
                self.model_time.setText("模型时间 " + self.model_timestamp)
            self.current.update({(row["scope"], row["ticker"]): row for row in rows})
            if add_events(self.events, emergence_candidates(rows, live=True)):
                try:
                    self.save_events(day)
                except OSError:
                    self.stop()
                    self.set_health("记录保存失败", "red")
                    self.state.setText("涌现记录未能保存，监测已停止")
                    return
            self.show_events()
            self.show_details()
            if pending:
                scheduled = True
                QTimer.singleShot(15, flush_partial)
        def partial(payload):
            nonlocal scheduled
            if not self.running or cycle != self.poll_cycle:
                return
            pending.extend(payload)
            if not scheduled:
                scheduled = True
                QTimer.singleShot(0, flush_partial)
        partial_signals.result.connect(partial)
        self.state.clear()
        def fetch():
            started = time.monotonic()
            prepared = cached
            eligible = static_eligible_groups(groups, prepared["st"])
            for original, filtered in zip(groups, eligible):
                present = {stock["ticker"] for stock in filtered["stocks"]}
                filtered["stocks"] += [stock for stock in original["stocks"] if stock["ticker"] not in present
                                       and (original["scope"], stock["ticker"]) in emerged_keys]
            candidates, valid, tickers = [], set(), set()
            by_ticker = {}
            for group in eligible:
                for stock in group["stocks"]:
                    ticker = stock["ticker"]
                    tickers.add(ticker)
                    by_ticker.setdefault(ticker, []).append((group, stock))
            def on_batch(batch):
                received = datetime.now(SHANGHAI)
                batch_rows = []
                for ticker, quote in batch.items():
                    if not quote or not isinstance(quote.get("price"), (int, float)) or not math.isfinite(quote["price"]) or quote["price"] <= 0 or not fresh_quote(quote.get("time"), received, max_age):
                        continue
                    valid.add(ticker)
                    for group, stock in by_ticker.get(ticker, []):
                        enriched = {**stock, "region": prepared["regions"].get(ticker),
                                    "concept": prepared.get("concepts", {}).get(ticker)}
                        batch_rows.append(evaluate_tick(group, enriched, quote, prepared["history"].get(ticker, []),
                                          prepared["st"].get(ticker), day, realtime=True,
                                          volume_profile=prepared.get("volume_profiles", {}).get(ticker),
                                          score_book=prepared.get("score_book")))
                candidates.extend(batch_rows)
                if batch_rows:
                    partial_signals.result.emit(batch_rows)
            quotes(eligible, self.quote_client, on_batch=on_batch,
                   progress=lambda done, total: partial_signals.progress.emit((done, total)), include_volume=True)
            received = datetime.now(SHANGHAI)
            return {"prepared": prepared, "candidates": candidates, "valid": valid, "tickers": tickers,
                    "received": received, "elapsed": time.monotonic() - started}
        def finish(value):
            if not self.running or cycle != self.poll_cycle:
                self.draining = False
                return
            if pending:
                self.draining = True
                QTimer.singleShot(15, lambda: finish(value))
                return
            self.draining = False
            if self.fingerprint(self.chosen_groups()) != self.signature:
                self.invalidate_configuration()
                return
            self.cache = value["prepared"]
            self.cache_signature = self.signature
            received = datetime.now(SHANGHAI)
            if during_lunch(received) and received.date().isoformat() == day:
                self.set_health("午间休市", "gray")
                self.state.setText("午间休市 · 保留上午最后有效行情，下午自动继续监测")
                return
            if not during_market(received) or received.date().isoformat() != day:
                self.stop()
                self.current = {}
                self.show_details()
                self.set_health("休市 / 已停止", "gray")
                self.state.setText("已停止监测，保留当日涌现记录")
                return
            candidates = [row for row in value["candidates"] if fresh_quote(row.get("time"), received, max_age)]
            valid, tickers = {row["ticker"] for row in candidates}, value["tickers"]
            self.current = {(row["scope"], row["ticker"]): row for row in candidates}
            changed = add_events(self.events, emergence_candidates(candidates, live=True))
            if changed:
                try:
                    self.save_events(day)
                except OSError:
                    self.stop()
                    self.set_health("记录保存失败", "red")
                    self.state.setText("涌现记录未能保存，监测已停止")
                    return
            self.show_events()
            self.show_details()
            unknown = sum(row["status"] == "待核验" for row in candidates)
            healthy = bool(tickers and valid == tickers and not unknown)
            status = "行情正常" if healthy else "无待监测股票" if not tickers else "数据待核验" if valid == tickers else "行情不完整或过期"
            self.set_health(status, "green" if healthy else "amber")
            elapsed = value["elapsed"] + max(0.0, (received - value["received"]).total_seconds())
            slow = " · 超过设定间隔" if elapsed > self.timer.interval() / 1000 else ""
            self.health.setToolTip(f"{received:%H:%M:%S} · 新鲜行情 {len(valid)}/{len(tickers)} · 本轮耗时 {elapsed:.1f}秒{slow} · 待核验 {unknown}")
            if first_round:
                self.initializing = False
                self.startup_progress.finish(f"首轮请求完成 · 有效行情{len(valid)}/{len(tickers)} · 待核验{unknown}只", 5000)
            self.state.clear()
        self.launch(fetch, finish, guard=lambda: self.running and cycle == self.poll_cycle)

    def start_replay(self):
        if self.workspace_mode != "replay":
            return
        if self.worker:
            return
        other = getattr(self.host, "board_workspace", None)
        if other and (other.running or other.worker or other.draining):
            QMessageBox.information(self, "实盘监测中", "请先停止实盘监测并等待后台任务结束，再启动回放。")
            return
        if not self.host.require_board_ready():
            return
        groups = self.chosen_groups()
        if not groups:
            QMessageBox.information(self, "没有可回放区域", "请先完成底盘，并为相应区域添加筛选积木。")
            return
        day = self.session.date().toString("yyyy-MM-dd")
        if self.session.date() > QDate.currentDate() or self.session.date().dayOfWeek() > 5:
            QMessageBox.warning(self, "回放日期无效", "请选择不晚于今天的工作日；节假日可能没有行情。")
            return
        count = len({stock["ticker"] for group in groups for stock in group["stocks"]})
        frozen = snapshot_foundation(self.host.data)
        same_date = frozen.snapshot.get("requestedDate") == day
        self.stop()
        self.mode = "replay"
        self.session.setEnabled(False)
        self.replay_button.setEnabled(False)
        cycle = self.poll_cycle
        self.reset_view()
        self.frames = []
        self.replay_display_groups = None
        cancel = threading.Event()
        self.replay_cancel = cancel
        self.groups, self.signature = copy.deepcopy(groups), self.fingerprint(groups)
        self.set_health("回放数据获取中", "amber")
        self.state.setText("正在获取分钟行情")
        self.model_timestamp = ""
        self.model_time.setText("模型时间 --")
        progress_signals = Signals()
        self.partial_signals = progress_signals
        def update_progress(value):
            if self.mode == "replay" and cycle == self.poll_cycle:
                self.state.setText(f"准备全市场回放 {value[0]}/{value[1]}")
        progress_signals.result.connect(update_progress)
        def fetch():
            historical_missing = 0
            if same_date:
                display_groups = all_groups(frozen)
            else:
                display_groups, historical_missing = historical_groups(
                    frozen, day, self.client,
                    progress=lambda done, total: progress_signals.result.emit((done, total)),
                    cancelled=cancel.is_set)
            replay_groups = [group for group in display_groups if group["nodes"] and group["stocks"]]
            if not replay_groups:
                raise ValueError("所选日期没有可回放股票")
            if count > 200:
                value = build_replay(replay_groups, day, self.client, self.host.data.seed,
                                     progress=lambda done, total: progress_signals.result.emit((done, total)),
                                     cancelled=cancel.is_set, interval=5)
                return {**value, "groups": replay_groups, "display_groups": display_groups, "cap_missing": historical_missing}
            before = self.client.volume
            prepared = prepare(replay_groups, day, self.client, self.host.data.seed, scoring=True)
            bars = minutes(replay_groups, day, self.client, interval=5)
            enriched = copy.deepcopy(replay_groups)
            for group in enriched:
                for stock in group["stocks"]:
                    stock["region"] = prepared["regions"].get(stock["ticker"])
                    stock["concept"] = prepared.get("concepts", {}).get(stock["ticker"])
            return {"frames": replay_frames(enriched, bars, prepared["history"], prepared["st"], day,
                                            score_book=prepared.get("score_book"), interval=5),
                    "dataVol": self.client.volume - before, "missing": sum(not data for data in bars.values()),
                    "groups": replay_groups, "display_groups": display_groups, "cap_missing": historical_missing}
        def finish(value):
            if self.fingerprint(self.chosen_groups()) != self.signature:
                self.invalidate_configuration()
                return
            self.groups = value["groups"]
            self.replay_display_groups = value["display_groups"]
            self.display_groups = self.replay_display_groups
            if value.get("path"):
                self.replay_store = ReplayStore(value["path"], value["stamps"])
                self.frames = value["stamps"]
            else:
                self.frames = value["frames"]
            self.position = 0
            self.set_health("已连接 · 回放", "amber")
            if not self.frames:
                self.state.setText("未返回分钟行情")
                self.session.setEnabled(True)
                self.replay_button.setEnabled(True)
                return
            self.replay_meta = f"5分钟回放 · 当前分类和简称 · 市值请求日非生效日 · 非严格回测 · 市值待核验 {value['cap_missing']}只 · 分钟缺失 {value['missing']}只"
            self.state.setToolTip("未取得分钟数据：" + "、".join(value.get("missing_tickers", [])) if value.get("missing_tickers") else "")
            self.replay_timer.start()
            self.next_frame()
        self.launch(fetch, finish, guard=lambda: self.mode == "replay" and cycle == self.poll_cycle)

    def load_demo_replay(self, path):
        """Open the isolated sample's already-fetched minute frames without another API request."""
        if not self.host.require_board_ready():
            return
        try:
            path = Path(path)
            if path.stat().st_size > 20_000_000:
                raise ValueError("演示缓存过大")
            data = read_json(path)
            groups = self.chosen_groups()
            signature = self.fingerprint(groups)
            if not isinstance(data, dict) or data.get("kind") != "matrix-replay-demo" or data.get("version") != 1 or data.get("fingerprint") != signature:
                raise ValueError("演示缓存与当前底盘或规则不一致")
            day = data.get("date")
            frames = data.get("frames")
            if day != self.host.data.snapshot.get("requestedDate") or not isinstance(frames, list) or not 0 < len(frames) <= 300:
                raise ValueError("演示缓存日期或帧数无效")
            allowed = {(group["scope"], stock["ticker"]): (group, stock) for group in groups for stock in group["stocks"]}
            previous = ""
            for frame in frames:
                if not isinstance(frame, dict) or not isinstance(frame.get("time"), str) or frame["time"][:10] != day or frame["time"] <= previous:
                    raise ValueError("演示缓存时间无效")
                previous = frame["time"]
                rows = frame.get("rows")
                if not isinstance(rows, list) or len(rows) > len(allowed):
                    raise ValueError("演示缓存股票数量无效")
                seen = set()
                for row in rows:
                    if not isinstance(row, dict):
                        raise ValueError("演示缓存股票无效")
                    key = (row.get("scope"), row.get("ticker"))
                    if key not in allowed or key in seen or row.get("time") != frame["time"] or row.get("status") not in {"通过", "未通过", "待核验"}:
                        raise ValueError("演示缓存股票归属或状态无效")
                    seen.add(key)
                    group, stock = allowed[key]
                    if row.get("name") != stock["name"] or row.get("group") != group["title"] or row.get("free_float_mv") != stock["free_float_mv"]:
                        raise ValueError("演示缓存与当前股票数据不一致")
                    for field in ("price", "change", "amount", "change_3", "change_5", "change_20", "change_60"):
                        value = row.get(field)
                        if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
                            raise ValueError("演示缓存行情数值无效")
            self.stop()
            self.mode = "replay"
            self.reset_view()
            self.groups, self.signature = copy.deepcopy(groups), signature
            self.frames, self.position = frames, 0
            self.session.setDate(QDate.fromString(day, "yyyy-MM-dd"))
            self.replay_meta = "六股演示 · iFinD 本地缓存 · 首次通过筛选 · 事后底盘 · 非严格回测"
            self.set_health("演示缓存", "amber")
            self.replay_timer.start()
            self.next_frame()
        except (OSError, ValueError, TypeError, KeyError) as error:
            self.stop()
            self.mode = "idle"
            self.frames = []
            self.reset_view()
            self.set_health("演示缓存不可用", "red")
            self.state.setText(str(error))

    def next_frame(self):
        if self.fingerprint(self.chosen_groups()) != self.signature:
            self.invalidate_configuration()
            return
        if self.position >= len(self.frames):
            self.replay_timer.stop()
            self.state.setText(self.replay_meta + " · 已结束")
            self.session.setEnabled(True)
            self.replay_button.setEnabled(True)
            return
        frame = self.replay_store.frame(self.position) if self.replay_store is not None else self.frames[self.position]
        self.position += 1
        self.model_timestamp = frame["time"]
        self.model_time.setText("模型时间 " + frame["time"])
        self.current = {(row["scope"], row["ticker"]): row for row in frame["rows"]}
        add_events(self.events, emergence_candidates(frame["rows"], demo=True))
        self.show_events()
        self.show_details()
        if self.position >= len(self.frames):
            self.replay_timer.stop()
            self.session.setEnabled(True)
            self.replay_button.setEnabled(True)
            self.state.setText(self.replay_meta + " · 已结束")
        else:
            self.state.setText(f"{self.replay_meta} · {frame['time']} · {self.position}/{len(self.frames)}")
