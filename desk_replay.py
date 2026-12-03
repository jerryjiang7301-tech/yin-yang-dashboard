"""English desk workflow over the same native map, chart, rule engine and event ledger."""
from collections import Counter
from copy import deepcopy

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QSlider, QSpinBox, QSplitter, QStyle, QTableWidget, QTableWidgetItem,
    QToolButton, QVBoxLayout, QWidget)

from board_engine import add_events, emergence_candidates
from demo_quotes import demo_chart
from stock_chart import StockChartPanel
from structure_view import StructureView


WORDS = {'阳盘': 'Yang', '阴盘': 'Yin', '过去': 'Past', '现在': 'Present', '未来': 'Future',
         'energy': 'Energy', 'risk_real': 'Defensive assets', 'policy_virtual': 'Policy expectations',
         'risk_virtual': 'Defensive expectations', 'process': 'Equipment'}
THEMES = {'自动化': 'Automation', '感知': 'Sensing', '电源': 'Power'}


def region(key):
    return ' / '.join(WORDS.get(part, part.title()) for part in key.replace('|', '/').split('/'))


def ledger(frames):
    events, out = {}, []
    for frame in frames:
        add_events(events, emergence_candidates(frame['rows'], demo=True))
        out.append(dict(events))  # first-hit rows never mutate; scrubbing cannot leak later hits
    return out


class DeskReplay(QWidget):
    def __init__(self, structure, groups, build_frames, concepts, graphics=True):
        super().__init__()
        self.structure, self.groups = structure, groups
        self.build_frames, self.concepts = build_frames, concepts
        self.timer = QTimer(self)
        self.timer.setInterval(1400)
        self.timer.timeout.connect(self.advance)
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.clock = QLabel()
        self.clock.setStyleSheet('font-size:20px;font-weight:600;color:#21463e')
        top.addWidget(self.clock)
        top.addStretch()
        top.addWidget(QLabel('Turnover > CNY'))
        self.limit = QSpinBox()
        self.limit.setRange(1, 500)
        self.limit.setSuffix('m')
        self.limit.setValue(100)
        top.addWidget(self.limit)
        apply = QPushButton('Apply screen')
        apply.clicked.connect(self.rebuild)
        top.addWidget(apply)
        layout.addLayout(top)
        bar = QHBoxLayout()
        self.play = QToolButton()
        self.play.clicked.connect(self.toggle_play)
        bar.addWidget(self.play)
        self.next = QToolButton()
        self.next.setToolTip('Next five-minute observation')
        self.next.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaSkipForward))
        self.next.clicked.connect(self.advance)
        bar.addWidget(self.next)
        self.timeline = QSlider(Qt.Orientation.Horizontal)
        self.timeline.setAccessibleName('Replay clock')
        self.timeline.sliderPressed.connect(self.pause)
        self.timeline.valueChanged.connect(self.refresh)
        bar.addWidget(self.timeline, 1)
        self.speed = QComboBox()
        self.speed.addItems(['1x', '2x', '4x'])
        self.speed.currentIndexChanged.connect(lambda i: self.timer.setInterval(1400 // (2**i)))
        bar.addWidget(self.speed)
        layout.addLayout(bar)
        split = QSplitter()
        layout.addWidget(split, 1)
        def column(title):
            w = QWidget()
            box = QVBoxLayout(w)
            box.setContentsMargins(6, 8, 6, 4)
            label = QLabel(title)
            label.setStyleSheet('color:#365b54;font-size:15px;font-weight:600')
            box.addWidget(label)
            split.addWidget(w)
            return box
        left = column('Industry map')
        self.regions = QComboBox()
        for group in groups:
            self.regions.addItem(region(group['scope']), group['scope'])
        left.addWidget(self.regions)
        self.map = StructureView(compact=True, emergence=True) if graphics else None
        if self.map:
            self.map.bridge.scopeClicked.connect(self.choose)
            self.map.loadFinished.connect(self.map_labels)
            left.addWidget(self.map, 1)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        left.addWidget(self.summary)
        mid = column('Screen monitor')
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['Ticker', 'CNY m', 'First seen', 'Status'])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setAlternatingRowColors(True)
        mid.addWidget(self.table, 1)
        mid.addWidget(QLabel('Recent observations'))
        self.tape = QTableWidget(0, 3)
        self.tape.setHorizontalHeaderLabels(['Shanghai', 'CNY m', 'Gate'])
        self.tape.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tape.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.tape.verticalHeader().hide()
        self.tape.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tape.setMaximumHeight(155)
        mid.addWidget(self.tape)
        self.reason = QLabel()
        self.reason.setWordWrap(True)
        mid.addWidget(self.reason)
        self.tags = QLabel()
        self.tags.setWordWrap(True)
        mid.addWidget(self.tags)
        self.chart = StockChartPanel(self, lambda: '', english=True)
        self.chart.replay_source = demo_chart
        self.graphics = graphics
        split.addWidget(self.chart)
        split.setSizes([320, 380, 540])
        self.regions.currentIndexChanged.connect(self.refresh)
        self.table.itemSelectionChanged.connect(self.inspect)
        self.rebuild()

    def map_labels(self, ok):
        if ok:
            self.map.page().runJavaScript("""for(const [id, name] of Object.entries({overview:'Overview',yang:'Yang',yin:'Yin'}))
                document.getElementById(id).textContent=name;document.getElementById('reset').title='Reset view';""")

    def choose(self, scope):
        idx = self.regions.findData(scope)
        if idx >= 0:
            self.regions.setCurrentIndex(idx)

    def rebuild(self):
        self.pause()
        self.threshold = self.limit.value()
        groups = deepcopy(self.groups)
        for g in groups:
            for node in g['nodes']:
                if node['kind'] == 'turnover':
                    node['params']['min_yi'] = self.threshold / 100
        self.frames = self.build_frames(groups)
        self.history = ledger(self.frames)
        self.timeline.setRange(0, len(self.frames)-1)
        self.timeline.setValue(0)
        self.refresh()

    def pause(self):
        self.timer.stop()
        self.play.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay))
        self.play.setToolTip('Play replay')

    def toggle_play(self):
        if self.timer.isActive():
            self.pause()
        else:
            if self.timeline.value() == self.timeline.maximum():
                self.timeline.setValue(0)
            self.timer.start()
            self.play.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPause))
            self.play.setToolTip('Pause')

    def advance(self):
        self.timeline.setValue(self.timeline.value()+1)
        if self.timeline.value() == self.timeline.maximum():
            self.pause()

    def refresh(self, *_):
        i = self.timeline.value()
        frame, hits, scope = self.frames[i], self.history[i], self.regions.currentData()
        self.rows = [r for r in frame['rows'] if r['scope'] == scope]
        self.clock.setText(frame['time'][:16] + '   Shanghai')
        counts = Counter(k[0] for k in hits)
        self.summary.setText(f'{counts[scope]} of {len(self.rows)} qualified in this region'
                             f'   |   {len(hits)} across the map')
        if self.map:
            self.map.set_state({**self.structure, 'mode':'emergence', 'selectedScope':scope,
                'phases':[region(p) for p in self.structure['phases']],
                'modules':[{**m, 'name':region(m['id']).split(' / ')[-1],
                            'yang':counts['阳盘|'+m['id']], 'yin':counts['阴盘|'+m['id']]}
                           for m in self.structure['modules']]})
        selected = getattr(self, 'selected', '')
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.rows))
        current = 0
        for j, r in enumerate(self.rows):
            first = hits.get((scope, r['ticker']))
            state = 'New' if first and first['time'] == frame['time'] else ('Passed' if r['status']=='通过' else 'Watching')
            for k, val in enumerate([r['ticker'], f"{r['amount']/1e6:.0f}", first['time'][11:16] if first else '-', state]):
                self.table.setItem(j, k, QTableWidgetItem(val))
            if selected == r['ticker']:
                current = j
        self.table.selectRow(current)
        self.table.blockSignals(False)
        self.inspect()

    def inspect(self):
        j = self.table.currentRow()
        if not 0 <= j < len(self.rows):
            return
        row = self.rows[j]
        self.selected = row['ticker']
        end = self.timeline.value() + 1
        recent = [r for f in self.frames[max(0,end-4):end] for r in f['rows']
                  if r['ticker'] == self.selected and r['scope'] == row['scope']]
        self.tape.setRowCount(len(recent))
        for i, r in enumerate(reversed(recent)):
            for col, val in enumerate([r['time'][11:16], f"{r['amount']/1e6:.0f}",
                                       'Passed' if r['status'] == '通过' else 'Below']):
                self.tape.setItem(i, col, QTableWidgetItem(val))
        amount = row['amount']/1e6
        passed = row['status'] == '通过'
        self.reason.setText(f"{'Qualified' if passed else 'Watching'}   |   CNY {amount:.0f}m "
                            f"{'>' if amount > self.threshold else '<='} {self.threshold}m   |   Non-ST")
        tags = self.concepts(int(self.selected[3:7]))
        self.tags.setText('Concepts: ' + ('unavailable' if tags is None else
                          ', '.join(THEMES[t] for t in tags) or 'none'))
        if self.graphics:
            if self.chart.ticker != self.selected:
                self.chart.open_stock(self.selected, 'Simulated equity', row['time'])
            elif self.chart.last_asof != row['time']:
                self.chart.request(row['time'])

    def hideEvent(self, event):
        self.pause()
        super().hideEvent(event)
