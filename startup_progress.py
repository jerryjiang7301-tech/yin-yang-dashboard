"""Low-cost stage progress with a heartbeat while a synchronous API request waits."""
import time
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QWidget


def duration(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 60}分{seconds % 60:02d}秒" if seconds >= 60 else f"{seconds}秒"


class StartupProgress(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.active = False
        self.revision = 0
        self.started = self.stage_started = self.last_progress = 0
        self.stage, self.done, self.total = "", 0, 0
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setFixedHeight(8)
        self.bar.setTextVisible(False)
        self.bar.setMinimumWidth(120)
        self.bar.setMaximumWidth(260)
        self.bar.setStyleSheet("QProgressBar { border:0; background:#e9eded; } QProgressBar::chunk { background:#a54250; }")
        layout.addWidget(self.bar, 1)
        layout.addWidget(self.label, 4)
        self.heartbeat = QTimer(self)
        self.heartbeat.setInterval(1000)
        self.heartbeat.timeout.connect(self.refresh_text)
        self.hide()

    def begin(self, stage, reset=True):
        self.revision += 1
        self.active = True
        now = time.monotonic()
        if reset or not self.started:
            self.started = now
        self.stage_started = self.last_progress = now
        self.stage, self.done, self.total = stage, 0, 0
        self.bar.setRange(0, 0)
        self.show()
        self.heartbeat.start()
        self.refresh_text()

    def update_stage(self, stage, done, total):
        if not self.active:
            self.begin(stage)
        now = time.monotonic()
        if stage != self.stage:
            self.stage_started = now
        self.stage, self.done, self.total = stage, max(0, int(done)), max(0, int(total))
        self.last_progress = now
        self.bar.setRange(0, self.total if self.total else 0)
        self.bar.setValue(min(self.done, self.total))
        self.refresh_text()

    def refresh_text(self):
        if not self.active:
            return
        now = time.monotonic()
        elapsed = now - self.started
        stage_elapsed = now - self.stage_started
        counter = f" {self.done}/{self.total}" if self.total else ""
        estimate = ""
        if now - self.last_progress >= 15:
            estimate = " · 等待iFinD响应"
        elif self.done > 0 and self.total > self.done and stage_elapsed >= 3:
            estimate = " · 本阶段约剩" + duration(stage_elapsed * (self.total - self.done) / self.done)
        self.label.setText(f"{self.stage}{counter} · 已用{duration(elapsed)}{estimate}")

    def finish(self, text, hide_after_ms=None):
        self.revision += 1
        self.active = False
        self.heartbeat.stop()
        self.bar.setRange(0, 100)
        self.bar.setValue(100)
        self.label.setText(text)
        if hide_after_ms is not None:
            revision = self.revision
            QTimer.singleShot(hide_after_ms, lambda: self.hide() if revision == self.revision and not self.active else None)

    def stop(self):
        self.revision += 1
        self.active = False
        self.heartbeat.stop()
        self.started = 0
        self.hide()
