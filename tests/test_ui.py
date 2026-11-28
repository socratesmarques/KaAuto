from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from kaauto.calibration import Calibration
from kaauto.domain import Rect


def test_calibration_maps_drag_to_physical_monitor_coordinates(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    image = QImage(900, 600, QImage.Format.Format_RGB32)
    image.fill(QColor("#ffffff"))
    monitor = Rect(-900, 0, 900, 600)
    dialog = Calibration(image, monitor, 2)
    dialog.show()
    app.processEvents()
    area = dialog.canvas.image_area()
    regions = [(0.15, 0.1, 0.7, 0.25), (0.15, 0.45, 0.4, 0.6), (0.55, 0.45, 0.8, 0.6)]
    for x1, y1, x2, y2 in regions:
        start = QPoint(area.x() + round(x1 * area.width()), area.y() + round(y1 * area.height()))
        end = QPoint(area.x() + round(x2 * area.width()), area.y() + round(y2 * area.height()))
        QTest.mousePress(dialog.canvas, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(dialog.canvas, end)
        QTest.mouseRelease(dialog.canvas, Qt.MouseButton.LeftButton, pos=end)
    assert dialog.save.isEnabled()
    QTest.mouseClick(dialog.save, Qt.MouseButton.LeftButton)
    assert dialog.result_layout is not None
    assert abs(dialog.result_layout.prompt.left - (-765)) <= 2
    assert abs(dialog.result_layout.prompt.top - 60) <= 2
    assert len(dialog.result_layout.options) == 2
