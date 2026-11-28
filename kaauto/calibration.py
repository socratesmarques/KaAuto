from __future__ import annotations

from mss import MSS
from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QImage, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .domain import Layout, Rect
from .vision import capture_screen


class Canvas(QWidget):
    selected = Signal(object)

    def __init__(self, image: QImage, screen: Rect):
        super().__init__()
        self.image, self.screen = image, screen
        self.marked: list[Rect] = []
        self.start: QPoint | None = None
        self.end: QPoint | None = None
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMinimumSize(480, 300)

    def image_area(self) -> QRect:
        scale = min(self.width() / self.image.width(), self.height() / self.image.height())
        width = max(1, round(self.image.width() * scale))
        height = max(1, round(self.image.height() * scale))
        return QRect((self.width() - width) // 2, (self.height() - height) // 2, width, height)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#0b1011"))
        area = self.image_area()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(area, self.image)
        for index, rect in enumerate(self.marked):
            sx, sy = area.width() / self.screen.width, area.height() / self.screen.height
            drawn = QRect(
                area.left() + round((rect.left - self.screen.left) * sx),
                area.top() + round((rect.top - self.screen.top) * sy),
                round(rect.width * sx),
                round(rect.height * sy),
            )
            painter.setPen(QPen(QColor("#71f1aa"), 2))
            painter.fillRect(drawn, QColor(38, 170, 105, 42))
            painter.drawRect(drawn)
            label = "Pergunta" if index == 0 else chr(64 + index)
            badge = QRect(drawn.left() + 3, drawn.top() + 3, 84 if index == 0 else 24, 23)
            painter.fillRect(badge, QColor("#0c231b"))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, label)
        if self.start is not None:
            drag = QRect(self.start, self.end).normalized().intersected(area)
            painter.setPen(QPen(QColor("#e5fff0"), 2, Qt.PenStyle.DashLine))
            painter.drawRect(drag)
        painter.end()

    def mousePressEvent(self, event: QMouseEvent):
        point = event.position().toPoint()
        if self.image_area().contains(point) and event.button() == Qt.MouseButton.LeftButton:
            self.start = self.end = point
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent):
        if self.start is not None:
            self.end = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent):
        if self.start is None or event.button() != Qt.MouseButton.LeftButton:
            return
        area = self.image_area()
        box = QRect(self.start, event.position().toPoint()).normalized().intersected(area)
        self.start = self.end = None
        self.update()
        if box.isEmpty():
            return
        sx, sy = self.screen.width / area.width(), self.screen.height / area.height()
        left = round((box.left() - area.left()) * sx)
        top = round((box.top() - area.top()) * sy)
        right = round((box.left() + box.width() - area.left()) * sx)
        bottom = round((box.top() + box.height() - area.top()) * sy)
        self.selected.emit(
            Rect(self.screen.left + left, self.screen.top + top, right - left, bottom - top)
        )


class Calibration(QDialog):
    def __init__(self, image: QImage, screen: Rect, count: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("KaAuto · Selecionar regiões")
        sizing = self.screen().availableGeometry()
        self.resize(min(1180, sizing.width() - 30), min(840, sizing.height() - 45))
        self.count, self.monitor = count, screen
        self.result_layout: Layout | None = None
        self.canvas = Canvas(image, screen)
        self.canvas.selected.connect(self.add_rect)
        self.title = QLabel()
        self.title.setObjectName("section")
        self.hint = QLabel(
            "Arraste em volta do texto. Nas opções, mantenha o centro dentro do botão."
        )
        self.hint.setWordWrap(True)
        self.hint.setObjectName("muted")
        self.error = QLabel()
        self.error.setObjectName("alert")
        self.error.setWordWrap(True)
        self.undo = QPushButton("Desfazer")
        self.undo.clicked.connect(self.undo_rect)
        cancel = QPushButton("Cancelar")
        cancel.clicked.connect(self.reject)
        self.save = QPushButton("Salvar regiões")
        self.save.setObjectName("primary")
        self.save.clicked.connect(self.save_layout)
        buttons = QHBoxLayout()
        buttons.addWidget(self.undo)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(self.save)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 17, 20, 17)
        layout.addWidget(self.title)
        layout.addWidget(self.hint)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.error)
        layout.addLayout(buttons)
        self.update_step()

    @staticmethod
    def screenshot(monitor: Rect) -> QImage:
        with MSS() as capture:
            pixels = capture_screen(capture, monitor)
            return QImage(
                pixels.data,
                monitor.width,
                monitor.height,
                pixels.strides[0],
                QImage.Format.Format_RGB32,
            ).copy()

    def add_rect(self, rect: Rect):
        if len(self.canvas.marked) == self.count + 1:
            return
        if rect.width < 30 or rect.height < 20:
            self.error.setText("Selecione um retângulo maior.")
            return
        if any(rect.intersects(other) for other in self.canvas.marked):
            self.error.setText("Selecione uma área separada das outras.")
            return
        self.canvas.marked.append(rect)
        self.update_step()

    def undo_rect(self):
        self.canvas.marked.pop()
        self.update_step()

    def update_step(self):
        index = len(self.canvas.marked)
        if index == self.count + 1:
            title = "Regiões prontas para salvar"
        elif index:
            title = f"Selecione a alternativa {chr(64 + index)} de {self.count}"
        else:
            title = "Selecione o enunciado"
        self.title.setText(title)
        self.error.clear()
        self.undo.setEnabled(index > 0)
        self.save.setEnabled(index == self.count + 1)
        self.canvas.update()

    def save_layout(self):
        prompt, *options = self.canvas.marked
        self.result_layout = Layout(prompt, tuple(options), self.monitor)
        self.accept()
