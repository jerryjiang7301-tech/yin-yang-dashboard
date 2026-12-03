"""Exercise the actual desktop widgets and both local WebEngine views."""
import json
from time import monotonic

from PySide6.QtCore import QTimer


def check(app, desk, report):
    deadline = monotonic() + 60
    stages = []

    def finish(ok, detail):
        report.write_text(json.dumps({'passed': ok, 'checks': stages, 'detail': detail},
                                     indent=2), encoding='utf-8')
        app.exit(0 if ok else 1)

    def poll():
        try:
            if not stages:
                desk.timeline.setValue(8)
                row = next(i for i, r in enumerate(desk.rows) if r['ticker'] == 'SIM0049.SZ')
                desk.table.selectRow(row)
                if desk.table.item(row, 2).text() != '-':
                    raise ValueError('unexpected early hit')
                desk.advance()
                if desk.table.item(row, 2).text() != '10:15':
                    raise ValueError('first hit missing')
                stages.append('10:10 to 10:15 threshold crossing')
                desk.timeline.setValue(8)
                if desk.table.item(row, 2).text() != '-' or desk.chart.last_asof[-8:] != '10:10:00':
                    raise ValueError('rewind leaked a later observation')
                stages.append('stock chart and first hit rewind together')
            chart = desk.chart.view
            errors = desk.map.scene_page.errors + chart.chart_page.errors
            if errors:
                raise ValueError('; '.join(errors))
            if desk.isVisible() and desk.map.applied and chart.applied:
                stages.append('visible Qt window; map and chart acknowledged current data')
                finish(True, 'Automated GUI check, not physical-device sign-off')
            elif monotonic() >= deadline:
                finish(False, f'render timeout: map={desk.map.applied}, chart={chart.applied}')
            else:
                QTimer.singleShot(250, poll)
        except Exception as exc:
            finish(False, str(exc))

    QTimer.singleShot(100, poll)
