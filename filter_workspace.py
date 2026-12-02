"""A per-foundation drag-and-drop filter workbench."""
import copy
import time
from datetime import date, timedelta

from PySide6.QtCore import QDate, QMimeData, QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDateEdit, QFormLayout, QHBoxLayout,
    QHeaderView, QLabel, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QDoubleSpinBox,
    QSplitter, QStyle, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from filter_data import load_snapshot
from filter_engine import EXPRESSIONS, RULES, parse_expression, run_pipeline
from filter_store import FilterStore

MIME = "application/x-industry-filter"


class Palette(QListWidget):
    def __init__(self):
        super().__init__()
        self.setDragEnabled(True)

    def startDrag(self, actions):
        item = self.currentItem()
        if not item:
            return
        mime = QMimeData()
        mime.setData(MIME, item.data(Qt.ItemDataRole.UserRole).encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)


class Pipeline(QListWidget):
    addRequested = Signal(str, int)
    reorderRequested = Signal(int, int)

    def __init__(self):
        super().__init__()
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)

    def startDrag(self, actions):
        item = self.currentItem()
        if not item:
            return
        mime = QMimeData()
        mime.setData("application/x-industry-filter-reorder", str(item.data(Qt.ItemDataRole.UserRole)).encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(MIME) or event.source() is self:
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat(MIME) or event.source() is self:
            event.acceptProposedAction()

    def dropEvent(self, event):
        row = self.indexAt(event.position().toPoint()).row()
        row = self.count() if row < 0 else row
        if event.mimeData().hasFormat(MIME):
            kind = bytes(event.mimeData().data(MIME)).decode("utf-8")
            event.acceptProposedAction()
            self.addRequested.emit(kind, row)
        elif event.source() is self and self.currentRow() >= 0:
            source = self.currentRow()
            target = row - int(row > source)
            event.acceptProposedAction()
            self.reorderRequested.emit(source, target)


class Signals(QObject):
    result = Signal(object)
    error = Signal(str)
    progress = Signal(int, int)


class SnapshotTask(QRunnable):
    def __init__(self, stocks, nodes, asof):
        super().__init__()
        self.stocks, self.nodes, self.asof = copy.deepcopy(stocks), copy.deepcopy(nodes), asof
        self.signals = Signals()

    def run(self):
        try:
            snapshot = load_snapshot(self.stocks, self.nodes, self.asof, self.signals.progress.emit)
            self.signals.result.emit({"snapshot": snapshot,
                                      "result": run_pipeline(self.stocks, self.nodes, snapshot["records"], self.asof)})
        except Exception:
            self.signals.error.emit("筛选未完成，请检查数据或网络")


class FilterWorkspace(QWidget):
    def __init__(self, host, root):
        super().__init__(host)
        self.host = host
        self.store = FilterStore(host.data)
        self.nodes = []
        self.aesthetic_nodes = []
        self.result = None
        self.generation = 0
        self.worker = None
        self.inspector_target = None
        self.scope_key = None
        self.build_ui()
        self.refresh_base()

    def build_ui(self):
        layout = QHBoxLayout(self)
        split = QSplitter()
        layout.addWidget(split)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel("条件积木"))
        self.palette = Palette()
        for kind, rule in RULES.items():
            if rule.get("hidden"):
                continue
            label = rule["name"] + (" · 待定义" if rule.get("pending") else "")
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, kind)
            self.palette.addItem(item)
        self.palette.currentItemChanged.connect(self.inspect_palette)
        self.palette.itemClicked.connect(lambda item: self.inspect_palette(item, None))
        self.palette.itemDoubleClicked.connect(lambda item: self.add_node(item.data(Qt.ItemDataRole.UserRole), len(self.nodes)))
        left_layout.addWidget(self.palette, 1)
        split.addWidget(left)

        center = QWidget()
        center_layout = QVBoxLayout(center)
        head = QHBoxLayout()
        self.plane = QComboBox()
        self.plane.addItems(["阳盘", "阴盘"])
        self.plane.currentIndexChanged.connect(self.scope_changed)
        head.addWidget(self.plane)
        self.module = QComboBox()
        self.module.currentIndexChanged.connect(self.scope_changed)
        head.addWidget(self.module, 1)
        self.day = QDateEdit()
        default = date.today()
        while default.weekday() >= 5:
            default -= timedelta(days=1)
        self.day.setDate(QDate(default.year, default.month, default.day))
        self.day.setCalendarPopup(True)
        self.day.setDisplayFormat("yyyy-MM-dd")
        self.day.dateChanged.connect(self.invalidate)
        head.addWidget(self.day)
        center_layout.addLayout(head)
        self.base = QLabel()
        self.base.setWordWrap(True)
        self.base.setStyleSheet("background:#e7eeea; border-left:3px solid #75978b; padding:8px;")
        tools = QHBoxLayout()
        tools.addWidget(QLabel("筛选层"))
        tools.addStretch()
        for name, standard, fn in [("上移", QStyle.StandardPixmap.SP_ArrowUp, lambda: self.shift(-1)),
                                    ("下移", QStyle.StandardPixmap.SP_ArrowDown, lambda: self.shift(1)),
                                    ("删除", QStyle.StandardPixmap.SP_TrashIcon, self.remove_node)]:
            button = QToolButton()
            button.setIcon(self.style().standardIcon(standard))
            button.setToolTip(name)
            button.setAccessibleName(name)
            button.clicked.connect(fn)
            tools.addWidget(button)
        center_layout.addLayout(tools)
        vertical = QSplitter(Qt.Orientation.Vertical)
        self.result_splitter = vertical
        stack = QWidget()
        stack_layout = QVBoxLayout(stack)
        stack_layout.setContentsMargins(0, 0, 0, 0)
        self.pipeline = Pipeline()
        self.pipeline.addRequested.connect(self.insert_visual)
        self.pipeline.reorderRequested.connect(self.reorder_visual)
        self.pipeline.currentItemChanged.connect(self.inspect_node)
        self.pipeline.itemClicked.connect(lambda item: self.inspect_node(item, None))
        stack_layout.addWidget(self.pipeline, 1)
        stack_layout.addWidget(self.base)
        aesthetic_header = QHBoxLayout()
        aesthetic_header.addWidget(QLabel("审美加分"))
        aesthetic_header.addStretch()
        remove_aesthetic = QToolButton()
        remove_aesthetic.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_TrashIcon))
        remove_aesthetic.setToolTip("删除审美条件")
        remove_aesthetic.clicked.connect(self.remove_aesthetic)
        aesthetic_header.addWidget(remove_aesthetic)
        stack_layout.addLayout(aesthetic_header)
        self.aesthetic_pipeline = Pipeline()
        self.aesthetic_pipeline.addRequested.connect(self.add_aesthetic)
        self.aesthetic_pipeline.reorderRequested.connect(self.reorder_aesthetic)
        self.aesthetic_pipeline.currentItemChanged.connect(self.inspect_aesthetic)
        self.aesthetic_pipeline.itemClicked.connect(lambda item: self.inspect_aesthetic(item, None))
        stack_layout.addWidget(self.aesthetic_pipeline, 1)
        vertical.addWidget(stack)
        self.result_tree = QTreeWidget()
        self.result_tree.setRootIsDecorated(False)
        self.result_tree.setHeaderLabels(["代码", "名称", "状态", "原因", "起量分"])
        self.result_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.result_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.result_tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.result_tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        vertical.addWidget(self.result_tree)
        vertical.setSizes([280, 350])
        center_layout.addWidget(vertical, 1)
        bottom = QHBoxLayout()
        self.result_toggle = QToolButton()
        self.result_toggle.setCheckable(True)
        self.result_toggle.setText("筛选结果")
        self.result_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.result_toggle.setAccessibleName("展开筛选结果")
        self.result_toggle.setToolTip("展开筛选结果")
        self.result_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.result_toggle.toggled.connect(self.set_results_expanded)
        bottom.addWidget(self.result_toggle)
        self.result_status = QLabel("")
        self.result_status.setWordWrap(True)
        bottom.addWidget(self.result_status, 1)
        self.run_button = QPushButton("运行筛选")
        self.run_button.setObjectName("primary")
        self.run_button.clicked.connect(self.run_filters)
        bottom.addWidget(self.run_button)
        center_layout.addLayout(bottom)
        self.result_tree.hide()
        split.addWidget(center)

        right = QWidget()
        right.setMinimumWidth(220)
        right_layout = QVBoxLayout(right)
        right_layout.addWidget(QLabel("积木参数"))
        self.form_widget = QWidget()
        self.form = QFormLayout(self.form_widget)
        right_layout.addWidget(self.form_widget)
        self.description = QLabel("")
        self.description.setWordWrap(True)
        right_layout.addWidget(self.description)
        right_layout.addWidget(QLabel("条件代码"))
        self.expression = QPlainTextEdit()
        self.expression.setMaximumHeight(95)
        self.expression.setPlaceholderText("未定义")
        right_layout.addWidget(self.expression)
        self.expression_help = QLabel("non_st 非ST · non_bj 非北交所\ntrading 交易中 · price 收盘价 · ma 均线\nvolume 当日成交量 · vol_ma 前N日日均量")
        self.expression_help.setText(self.expression_help.text() + "\nactivity_score 起量分 · min_score 最低分")
        self.expression_help.setText(self.expression_help.text() + "\namount_yi 当日成交额 · min_yi 门槛（亿元）")
        self.expression_help.setWordWrap(True)
        right_layout.addWidget(self.expression_help)
        self.expression_save = QPushButton("保存条件")
        self.expression_save.clicked.connect(self.save_expression)
        right_layout.addWidget(self.expression_save)
        right_layout.addStretch()
        split.addWidget(right)
        split.setSizes([220, 620, 250])

    def refresh_base(self):
        previous = self.module.currentData()
        self.module.blockSignals(True)
        self.module.clear()
        for key, name, block in self.host.data.modules():
            self.module.addItem(f"{block} · {name}" if block == "政策实" else name, key)
        index = self.module.findData(previous)
        if index >= 0:
            self.module.setCurrentIndex(index)
        self.module.blockSignals(False)
        self.scope_changed()

    def scope_changed(self):
        module = self.module.currentData()
        if not module:
            return
        self.scope_key = self.store.scope(self.plane.currentText(), module)
        self.nodes = self.store.nodes(self.scope_key)
        self.aesthetic_nodes = self.store.aesthetic_nodes(self.scope_key)
        self.invalidate()
        self.render_pipeline()
        self.render_aesthetic()
        groups = self.host.data.split()
        count = len(groups[module][self.plane.currentText()])
        pending = len(groups[module]["待核验"])
        day = self.host.data.snapshot.get("requestedDate") or "未获取"
        self.base.setText(f"底层 · {self.plane.currentText()} {count}只  ·  待核验 {pending}只  ·  市值请求日 {day}")

    def invalidate(self, *_):
        self.generation += 1
        self.result = None
        if hasattr(self, "result_tree"):
            self.result_tree.clear()
            self.result_status.setText("")
            self.set_results_expanded(False)

    def set_results_expanded(self, expanded):
        self.result_toggle.blockSignals(True)
        self.result_toggle.setChecked(expanded)
        self.result_toggle.blockSignals(False)
        self.result_toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        label = "收起筛选结果" if expanded else "展开筛选结果"
        self.result_toggle.setAccessibleName(label)
        self.result_toggle.setToolTip(label)
        self.result_tree.setVisible(expanded)
        if expanded:
            self.result_splitter.setSizes([280, 350])

    def save(self):
        try:
            self.store.save_both(self.scope_key, self.nodes, self.aesthetic_nodes)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "保存失败", str(error))
            self.nodes = self.store.nodes(self.scope_key)
            self.aesthetic_nodes = self.store.aesthetic_nodes(self.scope_key)
            self.render_pipeline()
            self.render_aesthetic()
            return False
        self.invalidate()
        if hasattr(self.host, "confirm_filters_button"):
            self.host.refresh_workflow()
        return True

    def add_node(self, kind, row):
        if any(node["kind"] == kind for node in self.aesthetic_nodes):
            QMessageBox.information(self, "指标已使用", "同一区域的同一指标只能放在筛选或审美之一。")
            return
        try:
            node = self.store.create(kind)
        except ValueError as error:
            QMessageBox.warning(self, "无法添加", str(error))
            return
        self.nodes.insert(max(0, min(row, len(self.nodes))), node)
        if self.save():
            self.render_pipeline(node["id"])

    def insert_visual(self, kind, row):
        self.add_node(kind, len(self.nodes) - max(0, min(row, len(self.nodes))))

    def add_aesthetic(self, kind, row):
        if any(node["kind"] == kind for node in self.nodes + self.aesthetic_nodes):
            QMessageBox.information(self, "指标已使用", "同一区域的同一指标只能放在筛选或审美之一。")
            return
        node = self.store.create(kind)
        self.aesthetic_nodes.insert(max(0, min(row, len(self.aesthetic_nodes))), node)
        if self.save():
            self.render_aesthetic(node["id"])

    def remove_aesthetic(self):
        row = self.aesthetic_pipeline.currentRow()
        if 0 <= row < len(self.aesthetic_nodes):
            self.aesthetic_nodes.pop(row)
            if self.save():
                self.render_aesthetic()

    def reorder_aesthetic(self, source, target):
        if 0 <= source < len(self.aesthetic_nodes) and 0 <= target < len(self.aesthetic_nodes):
            self.aesthetic_nodes.insert(target, self.aesthetic_nodes.pop(source))
            if self.save():
                self.render_aesthetic()

    def render_aesthetic(self, selected=None):
        self.aesthetic_pipeline.blockSignals(True)
        self.aesthetic_pipeline.clear()
        picked = None
        for node in self.aesthetic_nodes:
            pending = " · 待定义" if RULES[node["kind"]].get("pending") and not node.get("expression") else ""
            item = QListWidgetItem(f"{RULES[node['kind']]['name']}  +1分{pending}")
            item.setData(Qt.ItemDataRole.UserRole, node["id"])
            self.aesthetic_pipeline.addItem(item)
            if node["id"] == selected:
                picked = item
        if picked:
            self.aesthetic_pipeline.setCurrentItem(picked)
        self.aesthetic_pipeline.blockSignals(False)
        if picked:
            self.inspect_aesthetic(picked, None)

    def inspect_aesthetic(self, item, previous):
        if item:
            self.inspector_target = ("aesthetic", item.data(Qt.ItemDataRole.UserRole))
            self.show_parameters()

    def remove_node(self):
        row = self.pipeline.currentRow()
        if row < 0 or row >= len(self.nodes):
            return
        self.nodes.pop(len(self.nodes) - 1 - row)
        if self.save():
            self.render_pipeline()

    def shift(self, offset):
        self.reorder_visual(self.pipeline.currentRow(), self.pipeline.currentRow() + offset)

    def reorder_visual(self, source, target):
        if 0 <= source < len(self.nodes) and 0 <= target < len(self.nodes):
            self.reorder(len(self.nodes) - 1 - source, len(self.nodes) - 1 - target)

    def reorder(self, source, target):
        if not (0 <= source < len(self.nodes) and 0 <= target < len(self.nodes)) or source == target:
            return
        node = self.nodes.pop(source)
        self.nodes.insert(target, node)
        if self.save():
            self.render_pipeline(node["id"])

    def render_pipeline(self, selected=None):
        if selected is None and self.pipeline.currentItem():
            selected = self.pipeline.currentItem().data(Qt.ItemDataRole.UserRole)
        self.pipeline.blockSignals(True)
        self.pipeline.clear()
        picked = None
        for index in reversed(range(len(self.nodes))):
            node = self.nodes[index]
            rule = RULES[node["kind"]]
            legacy_surge = node["kind"] == "volume_surge" and not node["params"]
            suffix = " · 待定义" if (rule.get("pending") or legacy_surge) and not node.get("expression") else ""
            item = QListWidgetItem(f"{index + 1}  {rule['name']}{suffix}")
            item.setData(Qt.ItemDataRole.UserRole, node["id"])
            self.pipeline.addItem(item)
            if node["id"] == selected:
                picked = item
        if picked:
            self.pipeline.setCurrentItem(picked)
        self.pipeline.blockSignals(False)
        if picked:
            self.inspect_node(picked, None)

    def clear_form(self):
        while self.form.rowCount():
            self.form.removeRow(0)

    def inspect_palette(self, item, previous):
        if item:
            self.inspector_target = ("default", item.data(Qt.ItemDataRole.UserRole))
            self.show_parameters()

    def inspect_node(self, item, previous):
        if not item:
            return
        self.inspector_target = ("node", item.data(Qt.ItemDataRole.UserRole))
        self.show_parameters()
        if self.result:
            index = next(i for i, node in enumerate(self.nodes) if node["id"] == item.data(Qt.ItemDataRole.UserRole))
            self.show_results(self.result["stages"][index]["stocks"])

    def show_parameters(self):
        self.clear_form()
        target, identifier = self.inspector_target
        node = next((x for x in (self.aesthetic_nodes if target == "aesthetic" else self.nodes) if x["id"] == identifier), None) if target != "default" else None
        kind = node["kind"] if node else identifier
        if kind not in RULES:
            self.description.clear()
            return
        rule = RULES[kind]
        self.form.addRow("条件", QLabel(rule["name"]))
        params = node["params"] if node else self.store.params(kind)
        if "period" in params:
            spin = QSpinBox()
            spin.setRange(2, 250)
            spin.setValue(params["period"])
            spin.valueChanged.connect(lambda value, t=target, ident=identifier, k=kind: self.change_period(t, ident, k, value))
            self.form.addRow("前N日日均量" if kind == "volume_surge" else "均线周期", spin)
        if kind == "volume_activity":
            for key, label, low, high in (("lookback", "观察交易日", 4, 250), ("multiple", "倍量倍数", 1.01, 10), ("min_score", "最低分", 1, 250)):
                spin = QDoubleSpinBox() if key == "multiple" else QSpinBox()
                spin.setRange(low, high)
                if key == "multiple":
                    spin.setSingleStep(.1)
                    spin.setDecimals(2)
                spin.setValue(params[key])
                spin.valueChanged.connect(lambda value, field=key, t=target, ident=identifier: self.change_activity_param(t, ident, field, value))
                self.form.addRow(label, spin)
        if kind == "turnover":
            spin = QDoubleSpinBox()
            spin.setRange(0, 1000000)
            spin.setDecimals(2)
            spin.setSingleStep(0.5)
            spin.setSuffix(" 亿元")
            spin.setValue(params["min_yi"])
            spin.valueChanged.connect(lambda value, t=target, ident=identifier: self.change_turnover(t, ident, value))
            self.form.addRow("最低成交额", spin)
        self.description.setText(rule["description"])
        legacy_surge = bool(node and kind == "volume_surge" and not node["params"])
        default_expression = "" if legacy_surge else EXPRESSIONS.get(kind, "")
        self.expression.setPlainText(node.get("expression", default_expression) if node else default_expression)
        self.expression.setReadOnly(node is None)
        self.expression_save.setEnabled(node is not None)

    def save_expression(self):
        if not self.inspector_target or self.inspector_target[0] not in {"node", "aesthetic"}:
            return
        node = next((value for value in self.nodes + self.aesthetic_nodes if value["id"] == self.inspector_target[1]), None)
        if not node:
            return
        value = self.expression.toPlainText().strip()
        try:
            if value:
                parse_expression(value)
                node["expression"] = value
            else:
                node.pop("expression", None)
            if self.save():
                (self.render_aesthetic if self.inspector_target[0] == "aesthetic" else self.render_pipeline)(node["id"])
        except ValueError as error:
            QMessageBox.warning(self, "条件代码无效", str(error))

    def change_period(self, target, identifier, kind, value):
        if target == "default":
            try:
                self.store.save_default(kind, {"period": value})
            except (OSError, ValueError) as error:
                QMessageBox.warning(self, "保存失败", str(error))
            return
        node = next((x for x in self.nodes + self.aesthetic_nodes if x["id"] == identifier), None)
        if node:
            node["params"]["period"] = value
            self.save()

    def change_activity_param(self, target, identifier, key, value):
        if target == "default":
            params = self.store.params("volume_activity")
            params[key] = value
            self.store.save_default("volume_activity", params)
            return
        node = next((item for item in self.nodes + self.aesthetic_nodes if item["id"] == identifier), None)
        if node:
            node["params"][key] = value
            self.save()

    def change_turnover(self, target, identifier, value):
        if target == "default":
            self.store.save_default("turnover", {"min_yi": value})
            return
        node = next((item for item in self.nodes + self.aesthetic_nodes if item["id"] == identifier), None)
        if node:
            node["params"]["min_yi"] = value
            self.save()


    def show_results(self, stocks):
        self.result_tree.clear()
        for stock in stocks:
            QTreeWidgetItem(self.result_tree, [stock["ticker"], stock["name"], stock["status"], stock["reason"],
                                             "" if stock.get("activity_score") is None else str(stock["activity_score"])])

    def run_filters(self):
        if self.worker:
            return
        module, plane = self.module.currentData(), self.plane.currentText()
        groups = self.host.data.split()
        stocks = [stock for stock, _ in groups[module][plane]]
        if not stocks:
            QMessageBox.information(self, "暂无底盘股票", "当前区域没有有效市值的股票，请先生成或核验底盘。")
            return
        asof = self.day.date().toString("yyyy-MM-dd")
        if self.host.data.snapshot.get("requestedDate") != asof:
            QMessageBox.warning(self, "底盘日期不一致", "筛选日期与市值底盘请求日不同，请先核对并重新生成底盘。")
            return
        self.invalidate()
        revision = self.generation
        self.run_button.setEnabled(False)
        self.result_status.setText("数据获取中")
        self.worker = SnapshotTask(stocks, self.nodes, asof)
        self.worker.signals.progress.connect(lambda done, total: self.result_status.setText(f"数据获取 {done}/{total}") if revision == self.generation else None)
        def finished(value):
            self.worker = None
            self.run_button.setEnabled(True)
            if revision != self.generation:
                self.result_status.setText("布局已改变，请重新运行")
                return
            self.result = value["result"]
            self.render_pipeline()
            for index, count in enumerate(self.result["stages"]):
                item = self.pipeline.item(len(self.nodes) - 1 - index)
                item.setText(item.text() + f"   · 通过 {count['passed']} / 待核验 {count['unknown']}")
            self.show_results(self.result["stocks"])
            self.set_results_expanded(True)
            warning = " · 部分数据待核验" if value["snapshot"]["warnings"] else ""
            self.result_status.setText(f"通过 {self.result['passed']} / {len(stocks)} · {asof}{warning}")
        def failed(message):
            self.worker = None
            self.run_button.setEnabled(True)
            self.result_status.setText(message)
        self.worker.signals.result.connect(finished)
        self.worker.signals.error.connect(failed)
        QThreadPool.globalInstance().start(self.worker)
