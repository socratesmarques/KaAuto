from PySide6.QtCore import QObject, QSettings, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from kaauto import ui
from kaauto.discovery import LocatedQuiz
from kaauto.domain import Layout, Rect
from kaauto.solver import DEMO_MODEL


def test_start_uses_automatic_discovery_without_a_saved_layout(monkeypatch, tmp_path):
    class Worker(QObject):
        location = Signal(object)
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
    assert window.detected_layout.text() == "Tela 2 · 2 alternativas detectadas"
    window.worker = None
    window.close()
