from types import SimpleNamespace
from unittest.mock import Mock

from kaauto.clicks import Clicker, WindowInfo


def clicker():
    mouse = SimpleNamespace(
        onScreen=Mock(return_value=True),
        click=Mock(),
        FailSafeException=type("FailSafeException", (Exception,), {}),
    )
    target = object.__new__(Clicker)
    target.mouse, target.bound, target.disarmed = mouse, 10, False
    target.focus = SimpleNamespace(
        window=Mock(return_value=10), active=Mock(return_value=WindowInfo(10, "Kahoot!"))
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
    target.focus.active.side_effect = [WindowInfo(10, "Kahoot!"), WindowInfo(10, "Outra aba")]
    assert not target.click(10, 0, lambda: True, lambda: True)[0]
    target.mouse.click.assert_not_called()


def test_win32_name_and_pointer_check_work_for_a_background_browser(monkeypatch):
    import ctypes

    from kaauto.clicks import WindowsFocus

    def get_title(handle, buffer, size):
        buffer.value = "Quiz, 11 de 13 - Kahoot! - Google Chrome" if handle == 20 else "KaAuto"
        return len(buffer.value)

    api = SimpleNamespace(
        GetForegroundWindow=Mock(return_value=32),
        WindowFromPoint=Mock(side_effect=lambda point: 21 if point.x < 1100 else 33),
        GetAncestor=Mock(side_effect=lambda handle, mode: {21: 20, 33: 32}[handle]),
        GetWindowTextW=Mock(side_effect=get_title),
    )
    monkeypatch.setattr(ctypes, "WinDLL", lambda *args, **kwargs: api, raising=False)
    focus = WindowsFocus()
    quiz = ((50, 700), (400, 830), (880, 910))
    assert focus.visible(quiz) == WindowInfo(20, "Quiz, 11 de 13 - Kahoot! - Google Chrome")
    assert focus.active() == WindowInfo(32, "KaAuto")
    assert focus.window(quiz) is None
    assert focus.visible((*quiz, (1300, 950))) is None
    api.GetForegroundWindow.return_value = 20
    assert focus.window(quiz) == 20
