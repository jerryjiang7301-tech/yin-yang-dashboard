"""Launch the original desktop interface with fictional, temporary data."""
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import QApplication, QComboBox, QLabel

import provider
from core import write_json
from demo_quotes import demo_quote, demo_chart, demo_time, FRAME_MINUTES
from foundation import Foundation, THRESHOLD
from filter_store import FilterStore
from board_engine import evaluate_tick
from main import STYLE, Window
from matrix_workflow import Workflow
from desk_replay import DeskReplay


def _offline(*_args, **_kwargs):
    raise RuntimeError('Offline portfolio demo: live data and credentials are disabled.')




def demo_concepts(number):
    # None is missing metadata; an empty tuple is a known, untagged stock.
    themes = (('自动化', '感知', '电源'), ('自动化', '感知'), ('电源',),
              ('感知', '电源'), ('自动化',), ('感知',))
    if number % 13 == 0:
        return None
    if number % 11 == 0:
        return ()
    return themes[(number // 2 + number // 48) % len(themes)]




def start_demo_replay(board):
    board.stop()
    board.mode = 'replay'
    board.reset_view()
    groups = board.chosen_groups()
    board.groups = groups
    board.signature = board.fingerprint(groups)
    board.chart_panel.replay_source = demo_chart
    board.concept_cache = {}
    for group in groups:
        for stock in group['stocks']:
            ticker = stock['ticker']
            tags = demo_concepts(int(ticker[3:7]))
            if tags is not None:
                board.concept_cache[ticker] = {'tags': tags, 'text': '、'.join(tags) or '暂无概念'}
    board.stats_signature = None
    board.frames, board.position = build_frames(groups), 0
    board.session.setDate(QDate(2026, 3, 10))
    board.replay_meta = '虚构数据 · 临时内存回放 · 非真实行情'
    board.set_health('离线模拟', 'amber')
    board.health.setText('● 离线模拟')
    board.replay_timer.start()
    board.next_frame()


def build_frames(groups):
    frames = []
    for minute in FRAME_MINUTES:
        stamp = demo_time(minute).isoformat(sep=' ')
        rows = []
        for group in groups:
            for stock in group['stocks']:
                number = int(stock['ticker'][3:7])
                snapshot = demo_quote(number, minute)
                rows.append(evaluate_tick(group, stock, snapshot, [], False, '2026-03-10'))
        frames.append({'time': stamp, 'rows': rows})
    return frames


def prepare_demo(root):
    foundation = Foundation(root)
    write_json(Path(root) / 'board-display.json',
               {'columns': ['ticker', 'name', 'first_emergence', 'change', 'amount'],
                'returns_columns_v1': True, 'activity_column_v1': True})
    modules = [name for name, _label, _block in foundation.modules()]
    for index, industry in enumerate(foundation.industries):
        foundation.assign(industry, modules[index % len(modules)])
    stocks = foundation.universe()
    date = '2026-03-10'
    records = {stock['ticker']: {'free_float_mv': THRESHOLD * (1.5 if i % 2 == 0 else .5), 'date': date}
               for i, stock in enumerate(stocks)}
    foundation.replace_snapshot({'date': date, 'records': records, 'source': 'Fictional demo'}, records)
    workflow = Workflow(foundation)
    workflow.confirm(1)
    workflow.confirm(2)
    plans = FilterStore(foundation)
    for scope, _count in workflow.occupied_scopes():
        plans.save_both(scope, [plans.create('exclude_st'), plans.create('turnover')], [plans.create('exclude_bj')])
    workflow.confirm(3)


def main():
    provider.IFind.credential = staticmethod(lambda _name: '')
    provider.IFind.bundled_credential = staticmethod(lambda _name: '')
    provider.IFind.save_credentials = staticmethod(_offline)
    provider.IFind.token = _offline
    provider.requests.sessions.Session.request = _offline
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv[:1])
    app.setApplicationName('Yin Yang Dashboard - Offline Demo')
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    with tempfile.TemporaryDirectory(prefix='yinyang-demo-') as root:
        prepare_demo(root)
        window = Window(root, enable_concepts=False)
        window.setWindowTitle('Yin Yang Dashboard | 离线模拟 · 非真实行情')
        window.settings_button.setEnabled(False)
        board = window.replay_workspace
        board.replay_button.clicked.disconnect()
        board.replay_button.clicked.connect(lambda: start_demo_replay(board))
        board.replay_button.setText('播放模拟数据')
        board.session.setDate(QDate(2026, 3, 10))
        board.session.setEnabled(False)
        window.apply_template_button.setEnabled(False)
        window.tabs.setTabText(2, '03 看板（离线）')
        window.tabs.setTabText(3, '04 模拟回放')
        desk = DeskReplay(window.data.structure(), board.chosen_groups(), build_frames, demo_concepts)
        en = window.tabs.addTab(desk, 'Desk replay')
        language = QComboBox()
        language.setAccessibleName('Workspace language')
        language.addItems(['English', '中文'])
        window.centralWidget().layout().itemAt(0).layout().insertWidget(2, language)
        title = window.findChild(QLabel, 'title')
        def switch(index):
            english = index == 0
            for tab in range(en):
                window.tabs.setTabVisible(tab, not english)
            window.tabs.setTabVisible(en, english)
            window.tabs.setCurrentIndex(en if english else 3)
            title.setText('Yin Yang Dashboard' if english else '产业矩阵 · 概念联动')
            window.code_button.setVisible(not english)
            window.settings_button.setVisible(not english)
            if english:
                board.replay_timer.stop()
            window.statusBar().showMessage('Offline replay  /  Fictional securities and prices  /  No accounts or orders'
                if english else '离线模拟数据 · 无真实行情或账户 · 关闭后清理临时文件')
        language.currentIndexChanged.connect(switch)
        switch(0)
        window.show()
        if len(sys.argv) == 3 and sys.argv[1] == '--check-packaged-gui':
            from release_tools.gui_check import check
            check(app, desk, Path(sys.argv[2]))
        return app.exec()


if __name__ == '__main__':
    sys.exit(main())
