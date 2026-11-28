import cv2
import numpy as np
import pytest

from kaauto.domain import Layout, Question, Rect
from kaauto.vision import ViewState, Vision, same_view


def test_layout_rejects_overlapping_and_outside_regions():
    monitor, prompt = Rect(-500, 0, 500, 500), Rect(-490, 10, 430, 80)
    option = Rect(-490, 130, 200, 80)
    with pytest.raises(ValueError, match="separadas"):
        Layout(prompt, (option, option), monitor)
    with pytest.raises(ValueError, match="dentro"):
        Layout(prompt, (option, Rect(-10, 130, 100, 80)), monitor)
    layout = Layout(prompt, (option, Rect(-280, 130, 190, 80)), monitor)
    assert layout.bounds == Rect(-490, 10, 430, 200)


def test_view_ignores_animation_outside_tiles_and_detects_one_digit():
    monitor = Rect(0, 0, 800, 500)
    layout = Layout(
        Rect(70, 50, 620, 100), (Rect(100, 220, 220, 90), Rect(460, 220, 220, 90)), monitor
    )
    vision = Vision(layout)
    area = vision.bounds
    frame = np.full((area.height, area.width, 4), 245, dtype=np.uint8)

    def draw(digit):
        img = frame.copy()
        text = f"Quanto é 7 x {digit}?"
        cv2.putText(img, text, (170, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.25, (0, 0, 0, 255), 3)
        return img

    initial = draw(6)
    animated = initial.copy()
    animated[110:145, 10:100, :3] = 0
    first, second = vision.signature(initial), vision.signature(animated)
    assert same_view(first, second)
    state = ViewState()
    assert state.observe(first, 1)
    assert not state.observe(second, 2)
    assert state.frames == 2
    third = vision.signature(draw(8))
    assert state.observe(third, 3)
    assert not same_view(first, third, strict=True)
    assert state.epoch == 2


def test_empty_or_duplicate_options_need_more_ocr():
    assert not Question("Qual é a capital?", ("", "Brasília"), 0.98).valid
    assert not Question("Qual é a capital?", ("Brasília", " Brasília "), 0.98).valid
    assert Question("Qual é a capital?", ("Recife", "Brasília"), 0.98).valid


def test_visual_cache_key_detects_pixel_changes_and_reordered_options():
    prompt = np.full((25, 50, 3), 30, dtype=np.uint8)
    left, right = np.zeros((30, 60, 3), dtype=np.uint8), np.ones((30, 60, 3), dtype=np.uint8)
    key = Vision.fingerprint((prompt, left, right))
    assert key == Vision.fingerprint((prompt.copy(), left, right))
    assert key != Vision.fingerprint((prompt, right, left))
    left[10, 10, 2] += 1
    assert key != Vision.fingerprint((prompt, left, right))
