from __future__ import annotations

import sys
from collections.abc import Callable
from typing import Any

from .domain import Layout


class WindowsFocus:
    def __init__(self):
        import ctypes
        from ctypes import wintypes

        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.point = wintypes.POINT
        self.user.GetForegroundWindow.restype = wintypes.HWND
        self.user.WindowFromPoint.argtypes = (wintypes.POINT,)
        self.user.WindowFromPoint.restype = wintypes.HWND
        self.user.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
        self.user.GetAncestor.restype = wintypes.HWND

    def window(self, points: tuple[tuple[int, int], ...]) -> int | None:
        active = self.user.GetForegroundWindow()
        if active and all(
            self.user.GetAncestor(self.user.WindowFromPoint(self.point(x, y)), 2) == active
            for x, y in points
        ):
            return active
        return None

    def close(self) -> None:
        pass


class X11Focus:
    def __init__(self):
        from Xlib import X, display, error

        self.display = display.Display()
        self.root = self.display.screen().root
        self.viewable = X.IsViewable
        self.error = error.XError

    def window(self, points: tuple[tuple[int, int], ...]) -> int | None:
        try:
            focus = self.display.get_input_focus().focus
            if isinstance(focus, int) or focus.id == self.root.id:
                return None
            while True:
                parent = focus.query_tree().parent
                if parent.id == self.root.id:
                    break
                focus = parent
            if not points:
                return focus.id
            # Top-level stacking check also rejects independent pop-ups over a button.
            remaining = set(points)
            for window in reversed(self.root.query_tree().children):
                if window.get_attributes().map_state != self.viewable:
                    continue
                geo = window.get_geometry()
                position = self.root.translate_coords(window, 0, 0)
                covered = {
                    (x, y)
                    for x, y in remaining
                    if position.x <= x < position.x + geo.width
                    and position.y <= y < position.y + geo.height
                }
                if covered and window.id != focus.id:
                    return None
                remaining -= covered
                if not remaining:
                    return focus.id
        except self.error:
            return None
        return None

    def close(self) -> None:
        self.display.close()


def focus_backend() -> WindowsFocus | X11Focus:
    if sys.platform == "win32":
        return WindowsFocus()
    if sys.platform == "linux":
        return X11Focus()
    raise OSError("Verificação de janela indisponível.")


def foreground() -> int | None:
    backend = focus_backend()
    try:
        return backend.window(())
    finally:
        backend.close()


class Clicker:
    def __init__(self, layout: Layout, target_window: int):
        import pyautogui

        self.mouse: Any = pyautogui
        self.focus = focus_backend()
        self.points = tuple(rect.center for rect in layout.tiles)
        self.bound = target_window
        self.disarmed = False

    def current_window(self) -> int | None:
        window = self.focus.window(self.points)
        return window if window == self.bound else None

    def click(
        self,
        window: int | None,
        index: int,
        still_safe: Callable[[], bool],
        enabled: Callable[[], bool],
    ) -> tuple[bool, str]:
        if self.disarmed:
            return False, "Modo automático desarmado pelo mouse"
        if window is None or window != self.bound or self.current_window() != window:
            return False, "Janela do quiz sem foco ou obstruída"
        if not still_safe() or self.current_window() != window:
            return False, "A tela mudou antes do clique"
        x, y = self.points[index + 1]
        if not self.mouse.onScreen(x, y):
            return False, "Posição fora da tela principal"
        if not enabled():
            return False, "Clique automático interrompido"
        try:
            # Keep PyAutoGUI's corner fail-safe, skip its usual 100 ms post-click pause.
            self.mouse.click(x, y, _pause=False)
        except self.mouse.FailSafeException:
            self.disarmed = True
            return False, "Modo automático desarmado pelo mouse"
        except OSError:
            self.disarmed = True
            return False, "Falha ao acionar o mouse"
        return True, "Clique enviado"

    def close(self) -> None:
        self.focus.close()
