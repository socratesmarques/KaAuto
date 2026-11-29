from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from kaauto.clicks import ActiveWindow
from kaauto.discovery import KAHOOT, QuizDetector, ScreenLocator, supported_title
from kaauto.domain import Rect


def image(width=1250, height=880):
    return np.full((height, width, 4), [24, 18, 24, 255], dtype=np.uint8)


def board(frame, x, y, count=4, *, width=344, columns=2, palette=KAHOOT):
    gap = 8
    button_w = (width - gap * (columns - 1)) // columns
    button_h = 54
    prompt = Rect(x, y, width, 42)
    cv2.rectangle(frame, (x, y), (prompt.right - 1, prompt.bottom - 1), (206, 206, 206, 255), -1)
    for index in range(count):
        top = y + 57 + (index // columns) * (button_h + gap)
        left = x + (index % columns) * (button_w + gap)
        color = (*palette[index][0][::-1], 255)
        cv2.rectangle(frame, (left, top), (left + button_w - 1, top + button_h - 1), color, -1)


@pytest.mark.parametrize(("count", "columns"), [(2, 2), (3, 2), (4, 2), (5, 2), (6, 2), (2, 1)])
def test_detects_count_and_option_order_without_coordinates(count, columns):
    display = Rect(-1250, 100, 1250, 880)
    frame = image()
    board(frame, 413, 302, count, columns=columns)
    [layout] = QuizDetector().find(frame, display)
    assert len(layout.options) == count
    assert layout.monitor == display
    assert display.left + 413 <= layout.prompt.left <= display.left + 421
    assert display.top + 302 <= layout.prompt.top <= display.top + 310
    assert sorted(layout.options, key=lambda r: (r.top, r.left)) == list(layout.options)


def test_color_blocks_without_a_question_panel_do_not_trigger():
    frame = image()
    board(frame, 185, 305)
    frame[300:350] = image()[300:350]
    assert QuizDetector().find(frame, Rect(0, 0, 1250, 880)) == []


class Capture:
    def __init__(self, screens):
        self.frames = screens
        sizes = [rect.as_mss() for rect in screens]
        self.primary_monitor = sizes[0]
        self.monitors = [sizes[0], *sizes]

    def grab(self, region):
        return self.frames[Rect(**region)]


def test_locator_checks_windows_and_adapts_to_new_monitors():
    primary = Rect(0, 0, 1250, 880)
    secondary = Rect(-1250, 0, 1250, 880)
    primary_frame, secondary_frame = image(), image()
    board(primary_frame, 525, 330)
    board(secondary_frame, 140, 170, count=2)
    focus = SimpleNamespace(
        active=lambda: ActiveWindow(17, "Kahoot! - Chromium"),
        window=lambda points: 17 if all(x < 0 for x, _ in points) else None,
    )
    locator = ScreenLocator(
        Capture({primary: primary_frame, secondary: secondary_frame}), focus, False
    )
    first, _ = locator.scan(None)
    assert first.location.screen_number == 2
    assert len(first.location.layout.options) == 2
    assert locator.confirm(first.location) is not None
    focus.window = lambda points: 17 if all(x >= 0 for x, _ in points) else None
    second, _ = locator.scan(first.location)
    assert second.location.screen_number == 1
    assert len(second.location.layout.options) == 4
    assert locator.confirm(first.location) is None


def test_locator_rejects_ambiguous_choices_and_stale_geometry():
    screen = Rect(0, 0, 1250, 880)
    frame = image()
    board(frame, 85, 190, count=2)
    focus = SimpleNamespace(active=lambda: ActiveWindow(17, "Kahoot!"), window=lambda points: 17)
    locator = ScreenLocator(Capture({screen: frame}), focus, False)
    found, _ = locator.scan(None)
    assert found is not None
    board(frame, 85, 190, count=4)
    assert locator.confirm(found.location) is None
    board(frame, 715, 215, count=4)
    assert locator.scan(found.location)[0] is None
    focus.active = lambda: ActiveWindow(17, "Portal de suporte - Chromium")
    assert locator.scan(None)[0] is None


def test_expected_window_title_depends_on_quiz_mode():
    assert supported_title("Kahoot! – Microsoft Edge", False)
    assert supported_title("Kahoot! - Google Chrome", False)
    assert not supported_title("Como jogar Kahoot! - Google Chrome", False)
    assert supported_title("Simulador local · KaAuto - Chromium", True)
    assert not supported_title("Simulador local · KaAuto - Chromium", False)


def test_last_option_can_span_two_columns():
    screen = Rect(0, 0, 1250, 880)
    frame = image()
    board(frame, 413, 302, 3)
    top = 302 + 57 + 62
    cv2.rectangle(frame, (413, top), (756, top + 53), (*KAHOOT[2][0][::-1], 255), -1)
    [layout] = QuizDetector().find(frame, screen)
    assert len(layout.options) == 3
    assert layout.options[-1].width > 1.9 * layout.options[0].width
