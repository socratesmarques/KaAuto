from __future__ import annotations

import asyncio
import os
import sqlite3
from pathlib import Path
from threading import Event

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
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .discovery import LocatedQuiz
from .domain import Question, Result, Settings
from .ollama_models import OllamaModels
from .overlay import QuizOverlay
from .pipeline import Monitor
from .solver import (
    DEFAULT_MODEL,
    DEFAULT_URL,
    DEMO_MODEL,
    DEMO_URL,
    OLLAMA_MODEL,
    OLLAMA_URL,
    is_demo_api,
    is_ollama_api,
    validate,
)
from .storage import Store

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
    location = Signal(object)
    preview = Signal(object)
    reading = Signal(object)
    result = Signal(object)
    status = Signal(str)
    fault = Signal(str)

    def __init__(self, settings, data_dir, auto, parent):
        super().__init__(parent)
        self.stop = Event()
        self.auto = Event()
        if auto:
            self.auto.set()
        self.monitor = Monitor(
            settings,
            data_dir,
            self.stop,
            self.auto,
            self.reading.emit,
            self.result.emit,
            self.status.emit,
            self.location.emit,
            self.preview.emit,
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
        self.overlay = QuizOverlay()
        previous_url = self.prefs.value("url", OLLAMA_URL, type=str)
        legacy_model = (
            self.prefs.value("model", OLLAMA_MODEL, type=str)
            if is_ollama_api(previous_url)
            else OLLAMA_MODEL
        )
        self.preferred_local_model = self.prefs.value("ollama_model", legacy_model, type=str)
        self.local_endpoint = None
        self.model_catalog = OllamaModels(self)
        self.model_catalog.loaded.connect(self._models_loaded)
        self.model_catalog.unavailable.connect(self._models_unavailable)
        self.model_timer = QTimer(self)
        self.model_timer.setSingleShot(True)
        self.model_timer.setInterval(240)
        self.model_timer.timeout.connect(self._reload_models)
        self.setWindowTitle("KaAuto")
        self.resize(1120, 770)
        self.setMinimumSize(700, 560)
        self.setStyleSheet(STYLE)
        self.setFont(QFont("Segoe UI", 10))
        self._build()
        self._load_history()
        self._show_location(None)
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
            choice.hide()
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
        self.overlay_box = QCheckBox("Mostrar overlay")
        self.overlay_box.setChecked(self.prefs.value("overlay", True, type=bool))
        self.overlay_box.toggled.connect(self._toggle_overlay)
        right.addWidget(self.overlay_box)

        right.addWidget(label("Detecção de tela", "section"))
        self.detected_layout = label("", "muted")
        self.detected_layout.setWordWrap(True)
        right.addWidget(self.detected_layout)

        right.addWidget(label("Configuração da API", "section"))
        self.ollama = QPushButton("Ollama local · grátis")
        self.ollama.clicked.connect(self._ollama)
        right.addWidget(self.ollama)
        presets = QHBoxLayout()
        self.openai = QPushButton("OpenAI")
        self.openai.clicked.connect(self._openai)
        self.demo = QPushButton("Simulador local")
        self.demo.clicked.connect(self._demo)
        presets.addWidget(self.openai)
        presets.addWidget(self.demo)
        right.addLayout(presets)
        self.url = QLineEdit(self.prefs.value("url", OLLAMA_URL, type=str))
        self.url.setAccessibleName("URL base da API")
        external_model = (
            DEFAULT_MODEL
            if is_ollama_api(self.url.text())
            else self.prefs.value("model", DEFAULT_MODEL, type=str)
        )
        self.model = QLineEdit(external_model)
        self.model.setAccessibleName("Modelo da API externa")
        self.local_model = QComboBox()
        self.local_model.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.local_model.setAccessibleName("Modelo instalado no Ollama")
        self.local_model.setPlaceholderText("Selecione um modelo")
        self.local_model.activated.connect(self._remember_local_model)
        self.model_slot = QStackedWidget()
        self.model_slot.addWidget(self.model)
        self.model_slot.addWidget(self.local_model)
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
        form.addRow("Modelo", self.model_slot)
        form.addRow("Chave", self.key)
        form.addRow("Conf. p/ clique", self.threshold)
        right.addLayout(form)
        self.refresh_models = QPushButton("Atualizar modelos")
        self.refresh_models.clicked.connect(self._reload_models)
        right.addWidget(self.refresh_models)
        self.api_note = label("", "muted")
        self.api_note.setWordWrap(True)
        self.url.textChanged.connect(self._update_api_controls)
        right.addWidget(self.api_note)
        self._update_api_controls()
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

    def _show_location(self, location: LocatedQuiz | None):
        self.overlay.set_location(location)
        if location is None:
            self.detected_layout.setText("Abra o quiz e deixe o enunciado e as opções visíveis.")
            return
        count = len(location.layout.options)
        source = "Kahoot" if location.source == "kahoot" else "Simulador"
        detail = f"{source} · Tela {location.screen_number} · {count} alternativas"
        if location.source == "kahoot" and is_demo_api(self.url.text(), self._model_name()):
            detail += "\nAPI de teste ativa. Interrompa e selecione Ollama local ou configure outro provedor."
        self.detected_layout.setText(detail)

    def _model_name(self) -> str:
        if self.local_endpoint:
            return self.local_model.currentText()
        return self.model.text().strip()

    def _update_api_controls(self):
        url = self.url.text().strip().rstrip("/")
        endpoint = url if is_ollama_api(url) else None
        self.model_slot.setCurrentWidget(self.local_model if endpoint else self.model)
        self.api_note.setVisible(endpoint is not None)
        self.refresh_models.setVisible(endpoint is not None)
        self.key.setPlaceholderText(
            "Sem chave no Ollama local" if endpoint else "Chave de API desta sessão"
        )
        self.key.setEnabled(self.worker is None and endpoint is None)
        if endpoint != self.local_endpoint:
            self.local_endpoint = endpoint
            self.model_timer.stop()
            self.model_catalog.cancel()
            self.local_model.clear()
            if endpoint:
                self._models_loading()
                self.model_timer.start()
        self._update_start()

    def _models_loading(self):
        self.local_model.setPlaceholderText("Consultando o Ollama…")
        self.api_note.setText("Buscando os modelos instalados.")
        self.local_model.setEnabled(False)

    def _reload_models(self):
        if self.local_endpoint and self.worker is None:
            self.model_timer.stop()
            self.local_model.clear()
            self._models_loading()
            self._update_start()
            self.model_catalog.load(self.local_endpoint)

    def _models_loaded(self, models: list[str]):
        self.local_model.clear()
        if not models:
            self.local_model.setPlaceholderText("Nenhum modelo instalado")
            self.api_note.setText(
                f"Execute ollama pull {OLLAMA_MODEL} e clique em Atualizar modelos."
            )
        else:
            self.local_model.addItems(models)
            preferred = self.preferred_local_model
            if preferred not in models:
                preferred = OLLAMA_MODEL if OLLAMA_MODEL in models else models[0]
            self.local_model.setCurrentText(preferred)
            self.api_note.setText("Selecione um modelo instalado no Ollama.")
        self.local_model.setEnabled(bool(models))
        self._update_start()

    def _models_unavailable(self):
        self.local_model.setPlaceholderText("Ollama indisponível")
        self.api_note.setText("Abra o Ollama e clique em Atualizar modelos.")
        self._update_start()

    def _remember_local_model(self, _index: int):
        model = self.local_model.currentText()
        if model:
            self.preferred_local_model = model
            self.prefs.setValue("ollama_model", model)

    def _update_start(self):
        self.start_btn.setEnabled(
            self.worker is None
            and (not self.local_endpoint or self.local_model.currentIndex() >= 0)
        )

    def _ollama(self):
        self.key.clear()
        if self.local_endpoint == OLLAMA_URL:
            self._reload_models()
        else:
            self.url.setText(OLLAMA_URL)

    def _openai(self):
        if self.url.text().strip().rstrip("/") != DEFAULT_URL:
            self.key.clear()
        self.url.setText(DEFAULT_URL)
        self.model.setText(DEFAULT_MODEL)

    def _demo(self):
        self.url.setText(DEMO_URL)
        self.model.setText(DEMO_MODEL)
        self.key.clear()

    def _toggle_auto(self, checked):
        self.mode_note.setText(
            "Modo automático · mantenha o quiz em foco na tela principal"
            if checked
            else "Modo manual · exibe a sugestão"
        )
        if self.worker:
            if checked:
                self.worker.auto.set()
            else:
                self.worker.auto.clear()

    def _toggle_overlay(self, checked):
        self.prefs.setValue("overlay", checked)
        self.overlay.set_enabled(checked)

    def _start(self):
        url = self.url.text().strip().rstrip("/")
        key = self.key.text().strip()
        if not key and not is_ollama_api(url) and not is_demo_api(url, self._model_name()):
            key = os.environ.get("KAAUTO_API_KEY", "")
            if not key and url == DEFAULT_URL:
                key = os.environ.get("OPENAI_API_KEY", "")
        settings = Settings(url, self._model_name(), key, self.threshold.value() / 100)
        try:
            validate(settings)
        except ValueError as exc:
            QMessageBox.warning(self, "Configuração", str(exc))
            return
        self.prefs.setValue("url", settings.url)
        self.prefs.setValue("model", settings.model)
        if self.local_endpoint:
            self._remember_local_model(self.local_model.currentIndex())
        self.prefs.setValue("confidence", self.threshold.value())
        self._show_question(Question("", (), 0))
        self._show_location(None)
        self.worker = Worker(settings, self.data_dir, self.auto_box.isChecked(), self)
        self.worker.location.connect(self._show_location)
        self.worker.preview.connect(self.overlay.show_result)
        self.worker.reading.connect(self._show_question)
        self.worker.result.connect(self._show_result)
        self.worker.status.connect(self.status.setText)
        self.worker.fault.connect(self.status.setText)
        self.worker.finished.connect(self._finished)
        self._running(True)
        self.worker.start()

    def _running(self, running):
        self._update_start()
        self.stop_btn.setEnabled(running)
        self.overlay.set_monitoring(running)
        self.overlay.set_enabled(self.overlay_box.isChecked())
        for widget in (
            self.url,
            self.model_slot,
            self.refresh_models,
            self.threshold,
            self.ollama,
            self.openai,
            self.demo,
        ):
            widget.setEnabled(not running)
        self.key.setEnabled(not running and not is_ollama_api(self.url.text().strip()))

    def _stop(self):
        if self.worker:
            self.worker.stop.set()
            self.overlay.set_monitoring(False)
            self.stop_btn.setEnabled(False)
            self.status.setText("Interrompendo…")

    def _finished(self):
        worker, self.worker = self.worker, None
        if worker.stop.is_set():
            self.status.setText("Monitoramento parado")
            self._show_location(None)
        worker.deleteLater()
        self._running(False)
        if self.closing:
            self.close()

    def _show_question(self, question: Question):
        self.overlay.read(question)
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

        self.overlay.show_result(result)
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
            self.model_timer.stop()
            self.model_catalog.cancel()
            self.overlay.close()
            event.accept()
