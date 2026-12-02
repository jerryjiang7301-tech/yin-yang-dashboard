"""Launch the original desktop interface with fictional, temporary data."""
import sys
import tempfile
from datetime import datetime, timedelta
import math

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import QApplication

import provider
from foundation import Foundation, THRESHOLD
from filter_store import FilterStore
from board_engine import evaluate_tick
from main import STYLE, Window
from matrix_workflow import Workflow


def _offline(*_args, **_kwargs):
    raise RuntimeError('Offline portfolio demo: live data and credentials are disabled.')


def start_demo_replay(board):
    board.stop()
    board.mode = 'replay'
    board.reset_view()
    groups = board.chosen_groups()
    board.groups = groups
    board.signature = board.fingerprint(groups)
    start = datetime(2026, 3, 10, 9, 30)
    frames = []
    for minute in range(0, 180, 5):
        time = start + timedelta(minutes=minute if minute < 120 else minute + 90)
        stamp = time.strftime('%Y-%m-%d %H:%M:%S')
        rows = []
        for group in groups:
            for stock in group['stocks']:
                number = int(stock['ticker'][3:7])
                base = 10 + number * .15
                change = .5 * math.sin(minute / 27 + number / 8) + minute * .008
                snapshot = {'time': stamp, 'price': round(base * (1 + change / 100), 2),
                            'change': change, 'amount': (minute + number + 10) * 1_000_000,
                            'volume': (minute + number + 10) * 10_000, 'tradeStatus': '交易'}
                rows.append(evaluate_tick(group, stock, snapshot, [], False, '2026-03-10'))
        frames.append({'time': stamp, 'rows': rows})
    board.frames, board.position = frames, 0
    board.session.setDate(QDate(2026, 3, 10))
    board.replay_meta = '虚构数据 · 临时内存回放 · 非真实行情'
    board.set_health('离线模拟', 'amber')
    board.replay_timer.start()
    board.next_frame()


def prepare_demo(root):
    foundation = Foundation(root)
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
        window.statusBar().showMessage('离线模拟数据 · 无真实行情或账户 · 关闭后清理临时文件')
        window.show()
        return app.exec()


if __name__ == '__main__':
    sys.exit(main())
