from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QScreen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .discovery import LocatedQuiz
from .domain import Question, Rect, Result

PANEL_WIDTH = 332
MARGIN = 12

STYLE = """
QWidget#quizOverlay {
    color: #eef7f2;
    background: #14201d;
    border: 1px solid #4c6e60;
    border-radius: 11px;
}
QLabel { color: #eef7f2; background: transparent; font-size: 12px; }
QLabel#overlaySource { color: #9ee8bd; font-size: 11px; font-weight: 700; }
QLabel#overlayConfidence {
    color: #e3fff0; background: #284536; border-radius: 5px; padding: 3px 6px;
    font-size: 11px; font-weight: 700;
}
QLabel#overlayPrompt { font-size: 14px; font-weight: 700; }
QLabel#overlayOption { background: #20312a; border-radius: 4px; padding: 4px 7px; }
QLabel#overlayOption[chosen="true"] { background: #307751; color: #ffffff; font-weight: 700; }
QLabel#overlayStatus { color: #bdcfc6; font-size: 11px; }
"""


def panel_position(work: Rect, quiz: Rect, width: int, height: int) -> Rect | None:
    if width > work.width or height > work.height:
        return None
    aligned_right = min(max(quiz.right - width, work.left), work.right - width)
    aligned_top = min(max(quiz.top, work.top), work.bottom - height)
    candidates = (
        (aligned_right, quiz.top - height - MARGIN),
        (quiz.right + MARGIN, aligned_top),
        (quiz.left - width - MARGIN, aligned_top),
        (aligned_right, quiz.bottom + MARGIN),
    )
    for left, top in candidates:
        panel = Rect(left, top, width, height)
        if work.contains(panel) and not panel.intersects(quiz):
            return panel
    return None


def work_area(screen: QScreen) -> Rect:
    area = screen.availableGeometry()
    return Rect(area.x(), area.y(), area.width(), area.height())


def corner(work: Rect, width: int, height: int) -> Rect:
    return Rect(
        max(work.left, work.right - width - MARGIN),
        work.top + min(MARGIN, max(0, work.height - height)),
        width,
        height,
    )


def fit_between_tiles(work: Rect, tiles: list[Rect], width: int, height: int) -> Rect | None:
    # Try the individual tile edges if the combined layout occupies most of the screen.
    xs = {work.left, corner(work, width, height).left, work.right - width}
    ys = {work.top, work.bottom - height}
    for tile in tiles:
        xs.update((tile.left - width - 2, tile.right + 2))
        ys.update((tile.top - height - 2, tile.bottom + 2))
    for left in sorted(xs, reverse=True):
        for top in sorted(ys):
            candidate = Rect(left, top, width, height)
            if work.contains(candidate) and not any(candidate.intersects(tile) for tile in tiles):
                return candidate
    return None


def screen_for(monitor: Rect) -> QScreen | None:
    matching = []
    for screen in QGuiApplication.screens():
        geometry, ratio = screen.geometry(), screen.devicePixelRatio()
        if (
            abs(geometry.width() * ratio - monitor.width) <= 4
            and abs(geometry.height() * ratio - monitor.height) <= 4
        ):
            matching.append(screen)
    for screen in matching:
        geometry = screen.geometry()
        if abs(geometry.x() - monitor.left) <= 4 and abs(geometry.y() - monitor.top) <= 4:
            return screen
    # Some platform plugins use logical origins for secondary screens.
    return matching[0] if len(matching) == 1 else None


def logical_bounds(bounds: Rect, monitor: Rect, screen: QScreen) -> Rect:
    geometry = screen.geometry()
    sx, sy = geometry.width() / monitor.width, geometry.height() / monitor.height
    left = geometry.x() + round((bounds.left - monitor.left) * sx)
    top = geometry.y() + round((bounds.top - monitor.top) * sy)
    right = geometry.x() + round((bounds.right - monitor.left) * sx)
    bottom = geometry.y() + round((bounds.bottom - monitor.top) * sy)
    return Rect(left, top, right - left, bottom - top)


class QuizOverlay(QWidget):
    def __init__(self):
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        if QGuiApplication.platformName() == "xcb":
            # A window-manager frame can intercept input even when the Qt window is transparent.
            flags |= Qt.WindowType.BypassWindowManagerHint
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setObjectName("quizOverlay")
        self.setWindowTitle("KaAuto · Overlay")
        self.setStyleSheet(STYLE)
        self.setFixedWidth(PANEL_WIDTH)
        self.enabled = False
        self.monitoring = False
        self.location: LocatedQuiz | None = None
        self.question: Question | None = None
        self.result: Result | None = None

        self.content = QVBoxLayout(self)
        self.content.setContentsMargins(12, 9, 12, 9)
        self.content.setSpacing(4)
        header = QHBoxLayout()
        header.setSpacing(6)
        self.content.addLayout(header)
        self.source = self._label("overlaySource", header)
        header.addStretch()
        self.confidence = self._label("overlayConfidence", header)
        self.prompt = self._label("overlayPrompt")
        self.options = [self._label("overlayOption") for _ in range(6)]
        self.status = self._label("overlayStatus")

    def _label(self, name: str, layout: QHBoxLayout | None = None) -> QLabel:
        label = QLabel()
        label.setObjectName(name)
        label.setTextFormat(Qt.TextFormat.PlainText)
        (layout if layout is not None else self.content).addWidget(label)
        return label

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        self._refresh()

    def set_monitoring(self, monitoring: bool) -> None:
        self.monitoring = monitoring
        if not monitoring:
            self.set_location(None)
        else:
            self._refresh()

    def set_location(self, location: LocatedQuiz | None) -> None:
        self.location = location
        if location is None:
            self.question = self.result = None
        self._refresh()

    def read(self, question: Question | None) -> None:
        self.question, self.result = question, None
        self._refresh()

    def show_result(self, result: Result | None) -> None:
        self.question = result.question if result else None
        self.result = result
        self._refresh()

    def _prompt_text(self, text: str) -> str:
        metrics = self.prompt.fontMetrics()
        width = PANEL_WIDTH - 26
        words = text.split()
        lines = [""]
        for index, word in enumerate(words):
            joined = f"{lines[-1]} {word}".strip()
            if metrics.horizontalAdvance(joined) <= width or not lines[-1]:
                lines[-1] = joined
            elif len(lines) < 3:
                lines.append(word)
            else:
                lines[-1] = metrics.elidedText(
                    " ".join([lines[-1], *words[index:]]), Qt.TextElideMode.ElideRight, width
                )
                break
        return "\n".join(
            metrics.elidedText(line, Qt.TextElideMode.ElideRight, width) for line in lines
        )

    def _refresh(self) -> None:
        if not self.enabled:
            self.hide()
            return
        location = self.location if self.monitoring else None
        layout = location.layout if location else None
        quiz_screen = screen_for(layout.monitor) if layout else None
        screen = quiz_screen or QGuiApplication.primaryScreen()
        if screen is None:
            self.hide()
            return

        work = work_area(screen)
        question = self.question if location else None
        result = self.result if location else None
        value = result.confidence if result else None
        confidence = f"{value:.0%}" if value is not None else "—"
        self.confidence.setText(f"Confiança {confidence}")
        if location:
            game = "Kahoot" if location.source == "kahoot" else "Simulador"
            self.source.setText(f"{game} · {len(layout.options)} alternativas")
        else:
            self.source.setText("KaAuto")
        self.prompt.setVisible(location is not None)
        self.prompt.setText(
            self._prompt_text(
                question.prompt if question and question.prompt else "Lendo o enunciado…"
            )
        )
        selected = result.answer.index if result and result.answer else None
        for index, label in enumerate(self.options):
            visible = question is not None and index < len(question.options)
            label.setVisible(visible)
            if not visible:
                continue
            text = question.options[index] or "…"
            line = f"{chr(65 + index)}  {text}"
            label.setText(
                label.fontMetrics().elidedText(line, Qt.TextElideMode.ElideRight, PANEL_WIDTH - 44)
            )
            chosen = index == selected
            if label.property("chosen") != chosen:
                label.setProperty("chosen", chosen)
                label.style().unpolish(label)
                label.style().polish(label)

        if not self.monitoring:
            status = "Monitoramento parado"
        elif location is None:
            status = "Procurando o quiz na tela…"
        elif result is None:
            status = "Buscando resposta…" if question and question.valid else "Lendo a tela…"
        elif selected is None:
            status = result.status
        else:
            status = "Resposta sugerida"
        self._set_status(status)

        self.content.activate()
        height = self.content.sizeHint().height()
        position = None
        if quiz_screen is not None:
            quiz = logical_bounds(layout.bounds, layout.monitor, quiz_screen)
            position = panel_position(work, quiz, PANEL_WIDTH, height)
            if position is None:
                self.prompt.hide()
                for label in self.options:
                    label.hide()
                if selected is not None:
                    self._set_status(
                        f"Resposta · {chr(65 + selected)}  {question.options[selected]}"
                    )
                self.content.activate()
                height = self.content.sizeHint().height()
                tiles = [logical_bounds(tile, layout.monitor, quiz_screen) for tile in layout.tiles]
                position = fit_between_tiles(work, tiles, PANEL_WIDTH, height)
                if position is None:
                    other = next((s for s in QGuiApplication.screens() if s != quiz_screen), None)
                    if other is not None:
                        work = work_area(other)

        position = position or corner(work, PANEL_WIDTH, height)
        self.resize(PANEL_WIDTH, height)
        self.move(position.left, position.top)
        if not self.isVisible():
            self.show()

    def _set_status(self, text: str) -> None:
        self.status.setText(
            self.status.fontMetrics().elidedText(
                text, Qt.TextElideMode.ElideRight, PANEL_WIDTH - 24
            )
        )
