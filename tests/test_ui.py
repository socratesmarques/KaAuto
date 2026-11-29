from PySide6.QtCore import QObject, QSettings, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from kaauto import ui
from kaauto.discovery import LocatedQuiz
from kaauto.domain import Layout, Rect
from kaauto.solver import DEFAULT_MODEL, DEFAULT_URL, DEMO_MODEL, OLLAMA_MODEL, OLLAMA_URL


def test_start_uses_automatic_discovery_without_a_saved_layout(monkeypatch, tmp_path):
    class Worker(QObject):
        location = Signal(object)
        preview = Signal(object)
        reading = Signal(object)
        result = Signal(object)
        status = Signal(str)
        fault = Signal(str)
        finished = Signal()

        def __init__(self, settings, data_dir, auto, parent):
            super().__init__(parent)
            assert not auto
            assert settings.model == DEMO_MODEL
            self.did_start = False

        def start(self):
            self.did_start = True

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(
        ui,
        "QSettings",
        lambda *_: QSettings(str(tmp_path / "test.ini"), QSettings.Format.IniFormat),
    )
    monkeypatch.setattr(ui, "Worker", Worker)
    app = QApplication.instance() or QApplication([])
    window = ui.MainWindow(tmp_path)
    window.show()
    app.processEvents()
    QTest.mouseClick(window.demo, Qt.MouseButton.LeftButton)
    QTest.mouseClick(window.start_btn, Qt.MouseButton.LeftButton)
    assert window.worker.did_start
    layout = Layout(
        Rect(100, 100, 600, 60),
        (Rect(100, 174, 260, 65), Rect(385, 174, 260, 65)),
        Rect(0, 0, 800, 600),
    )
    window.worker.location.emit(LocatedQuiz(layout, 2, 17))
    assert "Kahoot · Tela 2 · 2 alternativas" in window.detected_layout.text()
    assert "API de teste ativa" in window.detected_layout.text()
    window.worker = None
    window._running(False)
    QTest.mouseClick(window.openai, Qt.MouseButton.LeftButton)
    assert (window.url.text(), window.model.text()) == (DEFAULT_URL, DEFAULT_MODEL)
    window.key.setText("chave-de-teste")
    QTest.mouseClick(window.ollama, Qt.MouseButton.LeftButton)
    assert window.url.text() == OLLAMA_URL
    assert window.model_slot.currentWidget() == window.local_model
    assert not window.local_model.isEditable()
    assert not window.start_btn.isEnabled()
    window._models_loaded(["outro:latest", OLLAMA_MODEL])
    assert window.local_model.currentText() == OLLAMA_MODEL
    assert window.start_btn.isEnabled()
    window.local_model.setCurrentText("outro:latest")
    window.local_model.activated.emit(window.local_model.currentIndex())
    window._models_loaded([OLLAMA_MODEL, "outro:latest"])
    assert window.local_model.currentText() == "outro:latest"
    assert window.prefs.value("ollama_model") == "outro:latest"
    assert window.overlay.isVisible()
    assert not window.key.text()
    assert not window.key.isEnabled()
    window.close()
