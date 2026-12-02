"""A credential-free native desktop presentation of the original workflow."""
from collections import Counter
import sys
import time

from PySide6.QtCore import Qt, QTimer, QPointF
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QHeaderView, QInputDialog,
                               QLabel, QMainWindow, QMessageBox, QPushButton, QSplitter,
                               QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from .layout import decode_layout, encode_layout
from .original_board_stats import distributions
from .replay import INSTRUMENTS, demo_times, frame
from .structure_view import StructureView

STYLE = '''
QWidget { background: #f5f8f7; color: #263b3b; font-size: 13px; }
QLabel#title { font-size: 21px; font-weight: 700; color: #193d36; }
QLabel#notice { background: #e8f1ed; color: #476b60; padding: 10px; }
QLabel#metric { font-size: 18px; font-weight: 700; color: #1b6755; }
QPushButton, QComboBox { background: white; border: 1px solid #c8d9d2; border-radius: 4px; padding: 7px 11px; }
QPushButton:hover { border-color: #428b75; }
QPushButton#primary { background: #236e5a; color: white; border-color: #236e5a; }
QTableWidget { background: white; border: 1px solid #d8e4df; gridline-color: #edf1ef; }
QHeaderView::section { background: #edf4f1; border: 0; padding: 7px; color: #58736c; }
QTabBar::tab { background: #e7efec; padding: 9px 16px; }
QTabBar::tab:selected { background: white; border-bottom: 2px solid #236e5a; }
'''


class TrendChart(QWidget):
    def __init__(self):
        super().__init__()
        self.points = []
        self.setMinimumHeight(150)

    def set_points(self, values):
        self.points = values
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor('#ffffff'))
        width, height = self.width(), self.height()
        painter.setPen(QPen(QColor('#e3ece8'), 1))
        for part in (0.2, 0.5, 0.8):
            painter.drawLine(12, int(height * part), width - 12, int(height * part))
        if len(self.points) < 2:
            painter.end()
            return
        low, high = min(self.points), max(self.points)
        span = max(high - low, 0.01)
        points = QPolygonF([QPointF(12 + i * (width - 24) / max(len(self.points) - 1, 1),
                                   height - 18 - (value - low) / span * (height - 36))
                            for i, value in enumerate(self.points)])
        painter.setPen(QPen(QColor('#24806c'), 2))
        painter.drawPolyline(points)
        painter.end()


class Dashboard(QMainWindow):
    def __init__(self, with_3d=True):
        super().__init__()
        self.setWindowTitle('Yin Yang Dashboard — Offline Demo')
        self.resize(1250, 760)
        self.setMinimumSize(900, 600)
        self.minute = 0
        self.selected_symbol = INSTRUMENTS[0].symbol
        self.assignments = {'Technology': 'Present', 'Industrials': 'Past', 'Healthcare': 'Future'}
        self.timer = QTimer(self)
        self.last_3d_update = 0.0
        self.timer.timeout.connect(self.advance)
        root = QWidget()
        vertical = QVBoxLayout(root)
        vertical.setContentsMargins(24, 18, 24, 18)
        title = QLabel('Yin Yang Dashboard')
        title.setObjectName('title')
        vertical.addWidget(title)
        note = QLabel('OFFLINE DEMO  ·  Fictional instruments and generated prices  ·  Not investment advice')
        note.setObjectName('notice')
        note.setWordWrap(True)
        vertical.addWidget(note)

        controls = QHBoxLayout()
        self.market = QComboBox()
        self.market.addItems(['US', 'CN'])
        self.market.currentTextChanged.connect(self.reset)
        controls.addWidget(QLabel('Market'))
        controls.addWidget(self.market)
        self.play = QPushButton('Start replay')
        self.play.setObjectName('primary')
        self.play.clicked.connect(self.toggle_play)
        controls.addWidget(self.play)
        self.step_button = QPushButton('Step')
        self.step_button.clicked.connect(self.advance)
        controls.addWidget(self.step_button)
        reset = QPushButton('Reset')
        reset.clicked.connect(self.reset)
        controls.addWidget(reset)
        self.speed = QComboBox()
        self.speed.addItems(['1×', '5×', '10×'])
        self.speed.currentIndexChanged.connect(self.set_speed)
        controls.addWidget(QLabel('Speed'))
        controls.addWidget(self.speed)
        controls.addStretch()
        self.clock = QLabel()
        self.clock.setObjectName('metric')
        controls.addWidget(self.clock)
        vertical.addLayout(controls)

        self.tabs = QTabWidget()
        split = QSplitter(Qt.Orientation.Horizontal)
        panel = QWidget()
        left = QVBoxLayout(panel)
        self.summary = QLabel()
        self.summary.setObjectName('metric')
        left.addWidget(self.summary)
        self.status = QLabel('Waiting for demo replay')
        self.status.setWordWrap(True)
        left.addWidget(self.status)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(['Symbol', 'Industry', 'Price', 'Change', 'Concept'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.cellClicked.connect(self.select_security)
        left.addWidget(self.table)
        self.chart_label = QLabel()
        left.addWidget(self.chart_label)
        self.chart = TrendChart()
        left.addWidget(self.chart)
        split.addWidget(panel)
        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.addWidget(QLabel('INDUSTRY MAP'))
        self.industry = QComboBox()
        self.industry.addItems(sorted(self.assignments))
        self.area = QComboBox()
        self.area.addItems(['Past', 'Present', 'Future'])
        self.industry.currentTextChanged.connect(self.sync_area)
        self.area.currentTextChanged.connect(self.assign_area)
        side_layout.addWidget(QLabel('Industry'))
        side_layout.addWidget(self.industry)
        side_layout.addWidget(QLabel('Area'))
        side_layout.addWidget(self.area)
        self.map_summary = QLabel()
        self.map_summary.setWordWrap(True)
        side_layout.addWidget(self.map_summary)
        export = QPushButton('Copy layout code')
        export.clicked.connect(self.export_layout)
        side_layout.addWidget(export)
        restore = QPushButton('Import layout code')
        restore.clicked.connect(self.import_layout)
        side_layout.addWidget(restore)
        caveat = QLabel('Layout codes contain readable configuration; they are not passwords.')
        caveat.setWordWrap(True)
        side_layout.addWidget(caveat)
        side_layout.addStretch()
        split.addWidget(side)
        split.setSizes([850, 270])
        self.tabs.addTab(split, 'Opening replay')
        self.structure = StructureView() if with_3d else None
        if self.structure:
            self.tabs.addTab(self.structure, '3D industry map')
            self.tabs.currentChanged.connect(self.on_tab_changed)
        vertical.addWidget(self.tabs, 1)
        footer = QLabel('In-memory demonstration only. No account, API connection or database is included.')
        footer.setWordWrap(True)
        vertical.addWidget(footer)
        self.setCentralWidget(root)
        self.sync_area(self.industry.currentText())
        self.render()

    def set_speed(self):
        if self.timer.isActive():
            self.timer.start([350, 100, 50][self.speed.currentIndex()])

    def on_tab_changed(self, _index):
        self.last_3d_update = 0.0
        self.render()

    def toggle_play(self):
        if self.timer.isActive():
            self.timer.stop()
            self.play.setText('Resume replay')
        else:
            if self.minute >= len(demo_times(self.market.currentText())) - 1:
                self.minute = 0
            self.timer.start([350, 100, 50][self.speed.currentIndex()])
            self.play.setText('Pause replay')

    def reset(self, *_):
        self.timer.stop()
        self.minute = 0
        self.play.setText('Start replay')
        self.render()

    def advance(self):
        if self.minute < len(demo_times(self.market.currentText())) - 1:
            self.minute += 1
            self.render()
        else:
            self.timer.stop()
            self.play.setText('Replay again')
            self.status.setText('Demo session complete · no data saved')

    def sync_area(self, name):
        self.area.blockSignals(True)
        self.area.setCurrentText(self.assignments[name])
        self.area.blockSignals(False)

    def assign_area(self, area):
        name = self.industry.currentText()
        if name:
            self.assignments[name] = area
            self.render()

    def select_security(self, row, column):
        item = self.table.item(row, 0)
        if item:
            self.selected_symbol = item.text()
            self.render()

    def export_layout(self):
        QApplication.clipboard().setText(encode_layout(self.assignments))
        self.statusBar().showMessage('Layout code copied; it is readable and not encrypted.', 5000)

    def import_layout(self):
        code, accepted = QInputDialog.getMultiLineText(self, 'Import layout', 'Paste a layout code:')
        if not accepted:
            return
        try:
            result = decode_layout(code)
            if set(result) != set(self.assignments):
                raise ValueError('Code does not match the current industries.')
            self.assignments = result
            self.sync_area(self.industry.currentText())
            self.render()
        except ValueError as exc:
            QMessageBox.warning(self, 'Invalid layout', str(exc))

    def render(self):
        market = self.market.currentText()
        rows = frame(market, self.minute)
        timestamp = demo_times(market)[self.minute]
        self.clock.setText(timestamp.strftime('%H:%M') + (' ET' if market == 'US' else ' China'))
        self.summary.setText(f'{len(rows)} of {len(INSTRUMENTS)} example securities')
        lookup = {row['symbol']: {'tags': None if row['concept'] is None else [row['concept']]} for row in rows}
        distribution = distributions([{'ticker': row['symbol'], 'level3': row['industry']} for row in rows], lookup.get)
        remaining = distribution['missing_concept']
        self.status.setText(f'Quotes arrive in batches · {remaining} metadata pending · replay minute {self.minute + 1}/180')
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            values = (row['symbol'], row['industry'], f"{row['price']:.2f}", f"{row['change']:+.2f}%", row['concept'] or 'Loading…')
            for j, value in enumerate(values):
                self.table.setItem(i, j, QTableWidgetItem(value))
        self.chart_label.setText(f'{self.selected_symbol} · illustrative price path')
        history = []
        for minute in range(self.minute + 1):
            match = next((row for row in frame(market, minute) if row['symbol'] == self.selected_symbol), None)
            if match is not None:
                history.append(match['price'])
        self.chart.set_points(history)
        counts = Counter(row['industry'] for row in rows)
        self.map_summary.setText('\n'.join(f'{name}: {self.assignments[name]} · {counts[name]} visible' for name in sorted(self.assignments)))
        now = time.monotonic()
        if self.structure and self.tabs.currentIndex() == 1 and (not self.timer.isActive() or now - self.last_3d_update >= 0.3):
            self.last_3d_update = now
            slots = []
            for phase in ['Past', 'Present', 'Future']:
                for zone in ['Upstream', 'Mid', 'Downstream', 'Tools']:
                    matched = [row for row in rows if self.assignments[row['industry']] == phase]
                    slots.append({'id': f'{phase}/{zone}', 'name': f'{phase} · {zone}',
                                  'yang': sum(row['change'] >= 0 for row in matched) if zone == 'Upstream' else 0,
                                  'yin': sum(row['change'] < 0 for row in matched) if zone == 'Upstream' else 0, 'pending': 0})
            self.structure.set_state({'phase': 'complete', 'phases': ['Past', 'Present', 'Future'], 'modules': slots})


def main():
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv[:1])
    app.setApplicationName('Yin Yang Dashboard')
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    window = Dashboard()
    window.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
