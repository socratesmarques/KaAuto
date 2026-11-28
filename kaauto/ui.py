from __future__ import annotations

import asyncio
import json
import os
import sqlite3
from dataclasses import asdict
from pathlib import Path
from threading import Event

from mss import MSS, ScreenShotError
from PySide6.QtCore import QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .calibration import Calibration
from .clicks import foreground
from .domain import Layout, Question, Rect, Result, Settings
from .pipeline import Monitor
from .solver import DEFAULT_MODEL, DEFAULT_URL, DEMO_MODEL, DEMO_URL, validate
from .storage import Store
from .vision import monitors

STYLE = """
QWidget { background: #111817; color: #e9f2ed; font-size: 13px; }
QWidget#panel, QFrame#panel, QLabel#panel { background: #182220; border-radius: 12px; }
QWidget#transparent, QLabel { background: transparent; }
QLabel#brand { color: #87ebae; font-size: 27px; font-weight: 800; }
QLabel#section { color: #edf6f1; font-size: 16px; font-weight: 700; }
QLabel#prompt { color: #f0f8f4; font-size: 24px; font-weight: 700; padding: 6px 0px; }
QLabel#muted { color: #a6bdb3; }
QLabel#alert { color: #f2b99e; }
QLabel#choice { background: #202d29; border: 1px solid #2d3c36; border-radius: 9px;
                padding: 9px 12px; color: #e0ede6; }
QLabel#choice[answer="true"] { background: #214734; border-color: #62d690; color: #b9f6cd; }
QLabel#metric { color: #baf3cf; font-size: 23px; font-weight: 700; }
QLabel#status { background: #20312a; border: 1px solid #35483f; border-radius: 11px;
                color: #c8e4d4; padding: 6px 11px; }
QPushButton, QLineEdit, QComboBox, QSpinBox { background: #21302b; border: 1px solid #3b5046;
                    border-radius: 8px; padding: 8px 10px; min-height: 17px; }
QPushButton { font-weight: 650; }
QPushButton:hover { background: #2b4036; }
QPushButton#primary { background: #88e9ad; color: #10251a; border-color: #88e9ad; }
QPushButton#primary:hover { background: #a7f4c1; }
QPushButton:disabled, QPushButton#primary:disabled { color: #789084; background: #202a27;
                                                    border-color: #303d37; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPushButton:focus { border-color: #87ebae; }
QCheckBox { spacing: 8px; background: transparent; }
QCheckBox::indicator { width: 15px; height: 15px; border: 1px solid #66897a;
                       border-radius: 4px; background: #21302b; }
QCheckBox::indicator:checked { background: #88e9ad; border-color: #88e9ad; }
QProgressBar { background: #283a32; border: none; border-radius: 4px; min-height: 8px;
               max-height: 8px; }
QProgressBar::chunk { background: #88e9ad; border-radius: 4px; }
QTabWidget::pane { border: 0px; }
QTabBar::tab { padding: 9px 16px; color: #a6bdb3; border-bottom: 2px solid #26352e; }
QTabBar::tab:selected { color: #a5f1c0; border-color: #88e9ad; }
QHeaderView::section { background: #202d29; border: none; padding: 8px; color: #b9d4c6; }
QTableWidget { border: 1px solid #2e4036; background: #17211d; gridline-color: #283a32;
               alternate-background-color: #202c26; selection-background-color: #2d5640; }
QScrollArea { border: none; }
"""


def label(text="", name="") -> QLabel:
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if name:
        widget.setObjectName(name)
    return widget


def panel() -> tuple[QFrame, QVBoxLayout]:
    box = QFrame()
    box.setObjectName("panel")
    layout = QVBoxLayout(box)
    layout.setContentsMargins(19, 17, 19, 17)
    layout.setSpacing(11)
    return box, layout


class Worker(QThread):
    reading = Signal(object)
    result = Signal(object)
    status = Signal(str)
    fault = Signal(str)

    def __init__(self, layout, settings, data_dir, auto, target_window, parent):
        super().__init__(parent)
        self.stop = Event()
        self.auto = Event()
        if auto:
            self.auto.set()
        self.monitor = Monitor(
            layout,
            settings,
            data_dir,
            self.stop,
            self.auto,
            target_window,
            self.reading.emit,
            self.result.emit,
            self.status.emit,
        )

    def run(self):
        try:
            asyncio.run(self.monitor.run())
        except ValueError as exc:
            self.fault.emit(str(exc))
        except Exception as exc:  # noqa: BLE001 - report worker failures to Qt
            self.fault.emit(
                f"Monitoramento interrompido ({type(exc).__name__}). "
                "Confira o acesso à tela e a instalação dos modelos OCR."
            )


class MainWindow(QMainWindow):
    def __init__(self, data_dir: Path):
        super().__init__()
        self.data_dir = data_dir
        self.prefs = QSettings("KaAuto", "KaAuto")
        self.worker: Worker | None = None
        self.closing = False
        self.layout_profile = self._load_layout()
        self.target_window: int | None = None
        self.setWindowTitle("KaAuto")
        self.resize(1120, 770)
        self.setMinimumSize(700, 560)
        self.setStyleSheet(STYLE)
        self.setFont(QFont("Segoe UI", 10))
        self._build()
        self._load_history()
        self._refresh_monitors()
        self._profile_text()
        self._running(False)

    def _build(self):
        root = QWidget()
        body = QVBoxLayout(root)
        body.setContentsMargins(24, 20, 24, 15)
        body.setSpacing(14)
        header = QHBoxLayout()
        header.addWidget(label("KaAuto", "brand"))
        header.addStretch()
        self.status = label("Monitoramento parado", "status")
        header.addWidget(self.status)
        body.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._monitor_tab(), "Monitor")
        self.tabs.addTab(self._history_tab(), "Histórico")
        body.addWidget(self.tabs, 1)
        self.setCentralWidget(root)

    def _monitor_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        row = QHBoxLayout(content)
        row.setContentsMargins(0, 13, 6, 0)
        row.setSpacing(15)
        main, left = panel()
        left.addWidget(label("Pergunta detectada", "section"))
        self.prompt = label("Aguardando uma pergunta", "prompt")
        self.prompt.setWordWrap(True)
        left.addWidget(self.prompt)

        self.options = []
        for number in range(6):
            choice = label(f"{chr(65 + number)}   —", "choice")
            choice.setWordWrap(True)
            choice.setVisible(number < 4)
            left.addWidget(choice)
            self.options.append(choice)

        self.outcome = label("A resposta aparecerá aqui.", "muted")
        self.outcome.setWordWrap(True)
        left.addWidget(self.outcome)
        left.addStretch()

        summary = QHBoxLayout()
        time_block = QVBoxLayout()
        time_block.addWidget(label("Tempo de resposta", "muted"))
        self.total = label("— ms", "metric")
        time_block.addWidget(self.total)
        summary.addLayout(time_block, 1)
        conf_block = QVBoxLayout()
        conf_block.addWidget(label("Confiança estimada", "muted"))
        self.confidence = label("—", "metric")
        conf_block.addWidget(self.confidence)
        self.conf_bar = QProgressBar()
        self.conf_bar.setAccessibleName("Confiança estimada")
        self.conf_bar.setTextVisible(False)
        conf_block.addWidget(self.conf_bar)
        summary.addLayout(conf_block, 1)
        left.addLayout(summary)
        self.steps = label(
            "Captura · Detecção · Estabilização · OCR · Cache · API · Clique", "muted"
        )
        self.steps.setWordWrap(True)
        left.addWidget(self.steps)
        row.addWidget(main, 3)

        controls, right = panel()
        controls.setMinimumWidth(262)
        controls.setMaximumWidth(345)
        right.addWidget(label("Monitoramento", "section"))
        actions = QHBoxLayout()
        self.start_btn = QPushButton("Iniciar")
        self.start_btn.setObjectName("primary")
        self.start_btn.clicked.connect(self._start)
        self.stop_btn = QPushButton("Interromper")
        self.stop_btn.clicked.connect(self._stop)
        actions.addWidget(self.start_btn)
        actions.addWidget(self.stop_btn)
        right.addLayout(actions)
        self.auto_box = QCheckBox("Clicar automaticamente")
        self.auto_box.toggled.connect(self._toggle_auto)
        right.addWidget(self.auto_box)
        self.mode_note = label("Modo manual · exibe a sugestão", "muted")
        self.mode_note.setWordWrap(True)
        right.addWidget(self.mode_note)

        right.addWidget(label("Região de captura", "section"))
        capture_form = QFormLayout()
        self.screen_box = QComboBox()
        self.screen_box.currentIndexChanged.connect(self._profile_text)
        self.count = QSpinBox()
        self.count.setRange(2, 6)
        self.count.setValue(len(self.layout_profile.options) if self.layout_profile else 4)
        self.count.valueChanged.connect(self._profile_text)
        capture_form.addRow("Tela", self.screen_box)
        capture_form.addRow("Alternativas", self.count)
        right.addLayout(capture_form)
        self.select = QPushButton("Selecionar regiões")
        self.select.clicked.connect(self._select)
        right.addWidget(self.select)
        self.profile_status = label("", "muted")
        self.profile_status.setWordWrap(True)
        right.addWidget(self.profile_status)

        right.addWidget(label("Configuração da API", "section"))
        self.url = QLineEdit(self.prefs.value("url", DEFAULT_URL, type=str))
        self.url.setAccessibleName("URL base da API")
        self.model = QLineEdit(self.prefs.value("model", DEFAULT_MODEL, type=str))
        self.model.setAccessibleName("Modelo da API")
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("Chave de API desta sessão")
        self.key.setAccessibleName("Chave da API")
        self.threshold = QSpinBox()
        self.threshold.setRange(70, 100)
        self.threshold.setSuffix("%")
        self.threshold.setValue(self.prefs.value("confidence", 85, type=int))
        form = QFormLayout()
        form.addRow("URL base", self.url)
        form.addRow("Modelo", self.model)
        form.addRow("Chave", self.key)
        form.addRow("Conf. p/ clique", self.threshold)
        right.addLayout(form)
        self.demo = QPushButton("Configurar simulador local")
        self.demo.clicked.connect(self._demo)
        right.addWidget(self.demo)
        right.addStretch()
        row.addWidget(controls, 2)
        scroll.setWidget(content)
        return scroll

    def _history_tab(self):
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 13, 0, 0)
        self.history = QTableWidget(0, 7)
        self.history.setHorizontalHeaderLabels(
            ["Hora", "Pergunta", "Resposta", "Conf.", "Origem", "Tempo", "Resultado"]
        )
        self.history.setAlternatingRowColors(True)
        self.history.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.history.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.history.verticalHeader().hide()
        header = self.history.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.history.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout.addWidget(self.history)
        return container

    def _insert_history(self, values, row=0):
        self.history.insertRow(row)
        for column, value in enumerate(values):
            item = QTableWidgetItem(str(value) if value is not None else "—")
            item.setToolTip(item.text())
            self.history.setItem(row, column, item)
        if self.history.rowCount() > 150:
            self.history.removeRow(150)

    def _load_history(self):
        try:
            store = Store(self.data_dir / "kaauto.sqlite3")
            try:
                for entry in reversed(store.history()):
                    self._insert_history(
                        [
                            entry["created"][11:],
                            entry["question"],
                            entry["answer"],
                            f"{entry['confidence']:.0%}"
                            if entry["confidence"] is not None
                            else None,
                            entry["source"],
                            f"{entry['ms']:.0f} ms",
                            entry["status"],
                        ]
                    )
            finally:
                store.close()
        except (sqlite3.Error, OSError):
            self.status.setText("Histórico local indisponível")

    def _load_layout(self):
        try:
            data = json.loads(self.prefs.value("layout", "", type=str))
            return Layout(
                Rect(**data["prompt"]),
                tuple(Rect(**rect) for rect in data["options"]),
                Rect(**data["monitor"]),
            )
        except (KeyError, TypeError, ValueError):
            return None

    def _refresh_monitors(self):
        try:
            with MSS() as capture:
                screens = monitors(capture)
                if not screens:
                    raise RuntimeError("Nenhuma tela encontrada")
        except (ScreenShotError, OSError, RuntimeError):
            self.status.setText("Captura de tela indisponível")
            return
        for index, rect in enumerate(screens, 1):
            self.screen_box.addItem(f"{index} · {rect.width} × {rect.height}", rect)
            if self.layout_profile and self.layout_profile.monitor == rect:
                self.screen_box.setCurrentIndex(index - 1)

    def _profile_text(self):
        if not hasattr(self, "profile_status"):
            return
        layout = self.layout_profile
        if (
            layout
            and layout.monitor == self.screen_box.currentData()
            and len(layout.options) == self.count.value()
        ):
            self.profile_status.setText(
                f"Enunciado e {len(layout.options)} alternativas selecionados"
            )
        else:
            self.profile_status.setText("Marque o enunciado e cada alternativa.")

    def _select(self):
        monitor = self.screen_box.currentData()
        if monitor is None:
            return
        self.hide()
        QTimer.singleShot(300, lambda: self._calibrate(monitor))

    def _calibrate(self, monitor):
        target = self._visible_window()
        try:
            image = Calibration.screenshot(monitor)
        except (ScreenShotError, OSError, RuntimeError):
            self.show()
            QMessageBox.warning(self, "Captura", "Não foi possível capturar a tela selecionada.")
            return
        if self._visible_window() != target:
            target = None
        dialog = Calibration(image, monitor, self.count.value(), self)
        if dialog.exec() and dialog.result_layout:
            self.layout_profile = dialog.result_layout
            self.target_window = target
            self.prefs.setValue("layout", json.dumps(asdict(self.layout_profile)))
            self._profile_text()
            self._toggle_auto(self.auto_box.isChecked())
        self.show()

    @staticmethod
    def _visible_window() -> int | None:
        try:
            return foreground()
        except Exception:  # noqa: BLE001 - calibration still works without focus detection
            return None

    def _demo(self):
        self.url.setText(DEMO_URL)
        self.model.setText(DEMO_MODEL)
        self.key.clear()

    def _auto_hint(self) -> str:
        if self.target_window is None:
            return "Modo automático · selecione as regiões com o quiz aberto"
        return "Modo automático · mantenha a janela selecionada em foco"

    def _toggle_auto(self, checked):
        self.mode_note.setText(self._auto_hint() if checked else "Modo manual · exibe a sugestão")
        if self.worker:
            if checked:
                self.worker.auto.set()
            else:
                self.worker.auto.clear()

    def _start(self):
        layout = self.layout_profile
        if (
            layout is None
            or layout.monitor != self.screen_box.currentData()
            or len(layout.options) != self.count.value()
        ):
            QMessageBox.information(
                self, "Região de captura", "Selecione as regiões atuais do quiz."
            )
            return
        url = self.url.text().strip().rstrip("/")
        key = self.key.text().strip()
        if not key and url != DEMO_URL:
            key = os.environ.get("KAAUTO_API_KEY", "")
            if not key and url == DEFAULT_URL:
                key = os.environ.get("OPENAI_API_KEY", "")
        settings = Settings(url, self.model.text().strip(), key, self.threshold.value() / 100)
        try:
            validate(settings)
        except ValueError as exc:
            QMessageBox.warning(self, "Configuração", str(exc))
            return
        self.prefs.setValue("url", settings.url)
        self.prefs.setValue("model", settings.model)
        self.prefs.setValue("confidence", self.threshold.value())
        self._show_question(Question("", ("",) * len(layout.options), 0))
        self.worker = Worker(
            layout, settings, self.data_dir, self.auto_box.isChecked(), self.target_window, self
        )
        self.worker.reading.connect(self._show_question)
        self.worker.result.connect(self._show_result)
        self.worker.status.connect(self.status.setText)
        self.worker.fault.connect(self.status.setText)
        self.worker.finished.connect(self._finished)
        self._running(True)
        self.worker.start()

    def _running(self, running):
        self.start_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        self.select.setEnabled(not running and self.screen_box.count() > 0)
        for widget in (
            self.screen_box,
            self.count,
            self.url,
            self.model,
            self.key,
            self.threshold,
            self.demo,
        ):
            widget.setEnabled(not running)

    def _stop(self):
        if self.worker:
            self.worker.stop.set()
            self.stop_btn.setEnabled(False)
            self.status.setText("Interrompendo…")

    def _finished(self):
        worker, self.worker = self.worker, None
        if worker.stop.is_set():
            self.status.setText("Monitoramento parado")
        worker.deleteLater()
        self._running(False)
        if self.closing:
            self.close()

    def _show_question(self, question: Question):
        self.prompt.setText(question.prompt or "Aguardando uma pergunta")
        for index, item in enumerate(self.options):
            item.setVisible(index < len(question.options))
            if index < len(question.options):
                item.setText(f"{chr(65 + index)}   {question.options[index] or '—'}")
                self._highlight(item, False)
        self.outcome.setText("Analisando…" if question.valid else "Aguardando leitura completa.")
        self.total.setText("— ms")
        self.confidence.setText("—")
        self.conf_bar.setValue(0)
        self.steps.setText("Captura · Detecção · Estabilização · OCR · Cache · API · Clique")

    @staticmethod
    def _highlight(widget, active):
        widget.setProperty("answer", active)
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    def _show_result(self, result: Result):
        from datetime import datetime

        answer = result.answer
        text = None
        if answer and answer.index is not None:
            self._highlight(self.options[answer.index], True)
            text = result.question.options[answer.index]
        conf = f"{result.confidence:.0%}" if result.confidence is not None else "—"
        self.confidence.setText(conf)
        self.conf_bar.setValue(round((result.confidence or 0) * 100))
        self.total.setText(f"{result.timing.total:.0f} ms")
        self.outcome.setText(
            " · ".join(filter(None, [answer.source if answer else None, result.status]))
        )
        data = result.timing
        pairs = [
            ("Captura", data.capture),
            ("Detecção", data.detect),
            ("Estabilização", data.stabilize),
            ("OCR", data.ocr),
            ("Cache", data.cache),
            ("API", data.api),
            ("Clique", data.click),
        ]
        self.steps.setText(
            " · ".join(
                f"{name} {value:.1f} ms" if value is not None else f"{name} —"
                for name, value in pairs
            )
        )
        self._insert_history(
            [
                datetime.now().strftime("%H:%M:%S"),
                result.question.prompt,
                text,
                conf,
                answer.source if answer else None,
                f"{data.total:.0f} ms",
                result.status,
            ]
        )

    def closeEvent(self, event: QCloseEvent):
        if self.worker:
            self.closing = True
            self._stop()
            event.ignore()
        else:
            event.accept()
