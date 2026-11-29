from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from kaauto.clicks import WindowInfo
from kaauto.discovery import KAHOOT, QuizDetector, ScreenLocator, quiz_source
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
        active=lambda: WindowInfo(17, "Kahoot! - Chromium"),
        visible=lambda points: (
            WindowInfo(17, "Kahoot! - Chromium") if all(x < 0 for x, _ in points) else None
        ),
    )
    locator = ScreenLocator(Capture({primary: primary_frame, secondary: secondary_frame}), focus)
    first, _ = locator.scan(None)
    assert first.location.screen_number == 2
    assert len(first.location.layout.options) == 2
    assert locator.confirm(first.location) is not None
    focus.visible = lambda points: (
        WindowInfo(17, "Kahoot! - Chromium") if all(x >= 0 for x, _ in points) else None
    )
    second, _ = locator.scan(first.location)
    assert second.location.screen_number == 1
    assert len(second.location.layout.options) == 4
    assert locator.confirm(first.location) is None


def test_locator_rejects_ambiguous_choices_and_stale_geometry():
    screen = Rect(0, 0, 1250, 880)
    frame = image()
    board(frame, 85, 190, count=2)
    focus = SimpleNamespace(active=lambda: WindowInfo(17, "Kahoot!"))
    focus.visible = lambda points: focus.active()
    locator = ScreenLocator(Capture({screen: frame}), focus)
    found, _ = locator.scan(None)
    assert found is not None
    board(frame, 85, 190, count=4)
    assert locator.confirm(found.location) is None
    board(frame, 715, 215, count=4)
    assert locator.scan(found.location)[0] is None
    focus.active = lambda: WindowInfo(17, "Portal de suporte - Chromium")
    assert locator.scan(None)[0] is None


@pytest.mark.parametrize(
    ("title", "source"),
    [
        ("Kahoot! – Microsoft Edge", "kahoot"),
        ("Quiz, 11 de 13 - Kahoot! - Google Chrome", "kahoot"),
        ("Verdadeiro ou falso, 1 de 2 - Kahoot! - Pessoal - Microsoft Edge", "kahoot"),
        ("Quiz, 11 of 13 - Kahoot!", "kahoot"),
        ("Quiz, 3/8 — Kahoot! — Mozilla Firefox", "kahoot"),
        ("Como jogar Kahoot! - Google Chrome", None),
        ("Configurações - Kahoot! - Google Chrome", None),
        ("Simulador local · KaAuto - Chromium", "simulator"),
    ],
)
def test_desktop_tab_titles(title, source):
    assert quiz_source(title) == source


@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5])
def test_wide_desktop_quiz_is_located_with_the_app_in_foreground(scale):
    frame = image(1920, 1080)
    # Desktop browser with a wide board and a separate active desktop app on the right.
    frame[125:1020, 20:1200] = (126, 55, 100, 255)
    cv2.rectangle(frame, (270, 212), (950, 670), (52, 42, 15, 255), -1)
    cv2.rectangle(frame, (38, 690), (1185, 792), (229, 215, 222, 255), -1)
    for i, (rgb, *_) in enumerate(KAHOOT[:4]):
        left, top = 38 + (i % 2) * 579, 813 + (i // 2) * 77
        cv2.rectangle(frame, (left, top), (left + 568, top + 67), (*rgb[::-1], 255), -1)
    if scale != 1:
        frame = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    height, width = frame.shape[:2]
    screen = Rect(0, 0, width, height)
    quiz = WindowInfo(52, "Quiz, 11 de 13 - Kahoot! - Google Chrome")
    focus = SimpleNamespace(
        visible=lambda points: quiz if all(x < 1200 * scale for x, _ in points) else None,
        active=lambda: WindowInfo(33, "KaAuto"),
    )
    locator = ScreenLocator(Capture({screen: frame}), focus)
    found, _ = locator.scan(None)
    assert found is not None
    assert found.location.window == quiz.handle
    assert found.location.source == "kahoot"
    assert len(found.location.layout.options) == 4
    assert locator.confirm(found.location) is None
    focus.active = lambda: quiz
    assert locator.confirm(found.location) is not None


def test_last_option_can_span_two_columns():
    screen = Rect(0, 0, 1250, 880)
    frame = image()
    board(frame, 413, 302, 3)
    top = 302 + 57 + 62
    cv2.rectangle(frame, (413, top), (756, top + 53), (*KAHOOT[2][0][::-1], 255), -1)
    [layout] = QuizDetector().find(frame, screen)
    assert len(layout.options) == 3
    assert layout.options[-1].width > 1.9 * layout.options[0].width
