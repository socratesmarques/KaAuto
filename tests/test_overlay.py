from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from kaauto.discovery import LocatedQuiz
from kaauto.domain import Answer, Layout, Question, Rect, Result, Timing
from kaauto.overlay import QuizOverlay, panel_position


def test_overlay_is_placed_outside_the_quiz():
    screen = Rect(-1920, 0, 1920, 1080)
    quiz = Rect(-1900, 675, 1120, 295)
    position = panel_position(screen, quiz, 332, 170)
    assert position is not None
    assert screen.contains(position)
    assert not quiz.intersects(position)
    assert position.bottom < quiz.top
    assert panel_position(screen, screen, 332, 170) is None


def test_overlay_shows_and_clears_detected_answer(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    geo = app.primaryScreen().geometry()
    monitor = Rect(geo.x(), geo.y(), geo.width(), geo.height())
    layout = Layout(
        Rect(90, 460, 620, 66), (Rect(90, 550, 300, 68), Rect(405, 550, 300, 68)), monitor
    )
    overlay = QuizOverlay()
    flags = overlay.windowFlags()
    assert flags & Qt.WindowType.WindowTransparentForInput
    assert flags & Qt.WindowType.WindowDoesNotAcceptFocus
    overlay.set_enabled(True)
    assert overlay.isVisible()
    assert overlay.status.text() == "Monitoramento parado"
    assert overlay.confidence.text() == "Confiança —"
    overlay.set_monitoring(True)
    assert overlay.isVisible() and "Procurando" in overlay.status.text()
    overlay.set_location(LocatedQuiz(layout, 1, 555))
    question = Question("Qual é a capital do Brasil?", ("Manaus", "Brasília"), 0.99)
    overlay.read(question)
    assert overlay.isVisible()
    assert overlay.prompt.text() == question.prompt
    assert overlay.options[1].text().endswith("Brasília")
    overlay.show_result(Result(question, Answer(1, 0.93), Timing(), "Modo manual"))
    assert overlay.options[1].property("chosen")
    assert overlay.confidence.text() == "Confiança 93%"
    overlay.show_result(None)
    assert "Lendo" in overlay.prompt.text()
    assert overlay.options[1].isHidden()
    assert overlay.confidence.text() == "Confiança —"
    overlay.set_location(None)
    assert overlay.isVisible() and "Procurando" in overlay.status.text()
    overlay.set_monitoring(False)
    assert overlay.isVisible() and overlay.status.text() == "Monitoramento parado"
    overlay.set_enabled(False)
    assert not overlay.isVisible()
    overlay.close()
