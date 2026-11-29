from types import SimpleNamespace
from unittest.mock import Mock

from kaauto.clicks import ActiveWindow, Clicker


def clicker():
    mouse = SimpleNamespace(
        onScreen=Mock(return_value=True),
        click=Mock(),
        FailSafeException=type("FailSafeException", (Exception,), {}),
    )
    target = object.__new__(Clicker)
    target.mouse, target.bound, target.disarmed = mouse, 10, False
    target.focus = SimpleNamespace(
        window=Mock(return_value=10), active=Mock(return_value=ActiveWindow(10, "Kahoot!"))
    )
    target.accepts_title = lambda title: title == "Kahoot!"
    target.points = ((20, 30), (60, 70), (80, 70))
    return target


def test_click_checks_window_again_after_fresh_frame():
    click = clicker()
    click.focus.window.side_effect = [10, 11]
    assert not click.click(10, 1, lambda: True, lambda: True)[0]
    click.mouse.click.assert_not_called()


def test_click_checks_visible_frame_and_current_mode():
    click = clicker()
    assert not click.click(10, 1, lambda: False, lambda: True)[0]
    assert not click.click(10, 1, lambda: True, lambda: False)[0]
    click.mouse.click.assert_not_called()
    assert click.click(10, 1, lambda: True, lambda: True)[0]
    click.mouse.click.assert_called_once_with(80, 70, _pause=False)


def test_corner_failsafe_disarms_the_session():
    click = clicker()
    click.mouse.click.side_effect = click.mouse.FailSafeException
    assert not click.click(10, 1, lambda: True, lambda: True)[0]
    assert click.disarmed
    assert not click.click(10, 0, lambda: True, lambda: True)[0]
    click.mouse.click.assert_called_once()


def test_same_window_with_a_different_tab_title_cannot_click():
    target = clicker()
    target.focus.active.side_effect = [ActiveWindow(10, "Kahoot!"), ActiveWindow(10, "Outra aba")]
    assert not target.click(10, 0, lambda: True, lambda: True)[0]
    target.mouse.click.assert_not_called()
