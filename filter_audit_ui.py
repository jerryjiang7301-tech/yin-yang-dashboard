"""Isolated, on-demand filter audit; never writes the active layout."""
import csv
import json
import time
from datetime import date, timedelta
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QDate, QModelIndex, QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDateEdit, QDialog, QFileDialog, QHBoxLayout, QHeaderView,
                               QLabel, QMessageBox, QPushButton, QTableView, QVBoxLayout)

from filter_audit import NODES, run
from filter_engine import RULES
from filter_transfer import export_v3


class AuditSignals(QObject):
    progress = Signal(int, int)
    result = Signal(object)
    error = Signal(str)


class AuditTask(QRunnable):
    def __init__(self, code, root, day):
        super().__init__()
        self.code, self.root, self.day = code, root, day
        self.signals = AuditSignals()

    def run(self):
        try:
            out = self.root / "filter_audits" / (self.day + "-" + str(time.time_ns()))
            out.mkdir(parents=True)
            layout_path = out / "layout.txt"
            layout_path.write_text(self.code, encoding="utf-8")
            summary = run(layout_path, out, self.day, progress=self.signals.progress.emit)
            self.signals.result.emit({"summary": summary, "out": str(out)})
        except Exception as error:
            message = str(error)
            self.signals.error.emit(message if message and "signs_" not in message and len(message) < 200 else "测试失败，请检查数据源和额度")


class AuditTable(QAbstractTableModel):
    columns = [("代码", "ticker"), ("名称", "name"), ("结果", "status"), ("交叉计算", "reference"), ("原因", "reason")]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.columns)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.columns[section][0]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and role == Qt.ItemDataRole.DisplayRole:
            return str(self.rows[index.row()].get(self.columns[index.column()][1], ""))
        return None

    def replace(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()


class FilterAuditDialog(QDialog):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.worker = None
        self.rows = []
        self.summary = None
        self.setWindowTitle("筛选积木独立测试")
        self.resize(950, 650)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.day = QDateEdit()
        default = date.today()
        while default.weekday() >= 5:
            default -= timedelta(days=1)
        self.day.setDate(QDate(default.year, default.month, default.day))
        self.day.setCalendarPopup(True)
        self.day.setDisplayFormat("yyyy-MM-dd")
        controls.addWidget(self.day)
        self.execute = QPushButton("全股票库测试")
        self.execute.clicked.connect(self.start)
        controls.addWidget(self.execute)
        self.open_button = QPushButton("打开测试报告")
        self.open_button.clicked.connect(self.open_report)
        controls.addWidget(self.open_button)
        controls.addStretch()
        layout.addLayout(controls)
        self.status = QLabel("选择测试日期或打开已有报告")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.rules = QComboBox()
        for node in NODES:
            self.rules.addItem(RULES[node["kind"]]["name"], node["kind"])
        self.rules.currentIndexChanged.connect(self.display_rule)
        layout.addWidget(self.rules)
        self.without_st = QCheckBox("剔除已确认 ST（ST 状态不明不计入）")
        self.without_st.setChecked(True)
        self.without_st.toggled.connect(self.display_rule)
        layout.addWidget(self.without_st)
        self.counts = QLabel()
        layout.addWidget(self.counts)
        self.table = QTableView()
        self.model = AuditTable(self)
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table, 1)

    def start(self):
        board = self.host.board_workspace
        replay = self.host.replay_workspace
        if board.running or board.worker or replay.worker or replay.replay_timer.isActive():
            QMessageBox.information(self, "监测进行中", "请先停止看板监测，再运行全库测试。")
            return
        self.worker = AuditTask(export_v3(self.host.data), self.host.data.root, self.day.date().toString("yyyy-MM-dd"))
        self.worker.signals.progress.connect(lambda done, total: self.status.setText(f"正在测试 {done}/{total} 只"))
        self.worker.signals.result.connect(self.finished)
        self.worker.signals.error.connect(self.failed)
        self.execute.setEnabled(False)
        self.open_button.setEnabled(False)
        QThreadPool.globalInstance().start(self.worker)

    def finished(self, result):
        self.worker = None
        self.execute.setEnabled(True)
        self.open_button.setEnabled(True)
        self.load_report(Path(result["out"]) / "summary.json")

    def failed(self, message):
        self.worker = None
        self.execute.setEnabled(True)
        self.open_button.setEnabled(True)
        self.status.setText("测试未完成：" + message)

    def open_report(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择 summary.json", str(Path.home() / "Desktop"), "测试报告 (summary.json)")
        if path:
            try:
                self.load_report(Path(path))
            except (OSError, ValueError, KeyError, csv.Error) as error:
                QMessageBox.warning(self, "报告不可用", str(error))

    def load_report(self, path):
        summary = json.loads(path.read_text(encoding="utf-8"))
        with (path.parent / "results.csv").open(encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
        if not isinstance(summary.get("rules"), dict) or not all(key in summary for key in ("date", "tested", "universe", "dataVol")):
            raise ValueError("测试报告格式不完整")
        self.summary, self.rows = summary, rows
        self.status.setText(f"{summary['date']} · {summary['tested']}/{summary['universe']}只 · 同源交叉计算，非独立行情源验证")
        self.display_rule()

    def display_rule(self):
        if not self.summary:
            return
        kind = self.rules.currentData()
        after_st = self.without_st.isChecked() and kind != "exclude_st" and "afterST" in self.summary
        counts = self.summary["afterST" if after_st else "rules"].get(kind, {})
        self.counts.setText("通过 {} · 未通过 {} · 待核验 {} · 计算不一致 {}".format(
            counts.get("通过", 0), counts.get("未通过", 0), counts.get("待核验", 0), counts.get("不一致", 0)))
        allowed = {row["ticker"] for row in self.rows if row.get("kind") == "exclude_st" and row.get("status") == "通过"} if after_st else None
        self.model.replace([row for row in self.rows if row.get("kind") == kind and (allowed is None or row.get("ticker") in allowed)])

    def closeEvent(self, event):
        if self.worker:
            QMessageBox.information(self, "测试进行中", "请等待当前测试结束。")
            event.ignore()
        else:
            event.accept()
