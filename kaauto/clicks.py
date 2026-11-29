from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .domain import Layout


@dataclass(frozen=True)
class WindowInfo:
    handle: int
    title: str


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
        self.user.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        self.buffer = ctypes.create_unicode_buffer(512)

    def _info(self, handle: int) -> WindowInfo:
        size = self.user.GetWindowTextW(handle, self.buffer, len(self.buffer))
        return WindowInfo(handle, self.buffer.value if size else "")

    def active(self) -> WindowInfo | None:
        handle = self.user.GetForegroundWindow()
        return self._info(handle) if handle else None

    def _at(self, point: tuple[int, int]) -> int | None:
        hwnd = self.user.WindowFromPoint(self.point(*point))
        return self.user.GetAncestor(hwnd, 2) if hwnd else None

    def visible(self, points: tuple[tuple[int, int], ...]) -> WindowInfo | None:
        handle = self._at(points[0])
        if handle and all(self._at(point) == handle for point in points[1:]):
            return self._info(handle)
        return None

    def window(self, points: tuple[tuple[int, int], ...]) -> int | None:
        active = self.user.GetForegroundWindow()
        if active and all(self._at(point) == active for point in points):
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
        self.net_name = self.display.intern_atom("_NET_WM_NAME")
        self.utf8 = self.display.intern_atom("UTF8_STRING")

    def _ancestry(self):
        focus = self.display.get_input_focus().focus
        while not isinstance(focus, int) and focus.id != self.root.id:
            yield focus
            focus = focus.query_tree().parent

    def _title(self, window) -> str:
        prop = window.get_full_property(self.net_name, self.utf8)
        title = prop.value if prop else window.get_wm_name()
        if isinstance(title, bytes):
            return title.decode("utf-8", errors="replace")
        return title if isinstance(title, str) else ""

    def active(self) -> WindowInfo | None:
        try:
            chain = list(self._ancestry())
            if chain:
                title = next(filter(None, map(self._title, reversed(chain))), "")
                return WindowInfo(chain[-1].id, title)
        except self.error:
            return None
        return None

    def _top_visible(self, points: tuple[tuple[int, int], ...]):
        # All points must be visible in the same top-level window.
        points = set(points)
        for window in reversed(self.root.query_tree().children):
            if window.get_attributes().map_state != self.viewable:
                continue
            geo = window.get_geometry()
            pos = self.root.translate_coords(window, 0, 0)
            covered = sum(
                pos.x <= x < pos.x + geo.width and pos.y <= y < pos.y + geo.height
                for x, y in points
            )
            if covered:
                return window if covered == len(points) else None
        return None

    def visible(self, points: tuple[tuple[int, int], ...]) -> WindowInfo | None:
        try:
            window = self._top_visible(points)
            if window is None:
                return None
            title = self._title(window)
            if not title:
                # Reparenting window managers put the client inside a frame.
                children = (
                    child
                    for child in reversed(window.query_tree().children)
                    if child.get_attributes().map_state == self.viewable
                )
                title = next(filter(None, map(self._title, children)), "")
            return WindowInfo(window.id, title)
        except self.error:
            return None

    def window(self, points: tuple[tuple[int, int], ...]) -> int | None:
        try:
            chain = list(self._ancestry())
            if not chain:
                return None
            if not points:
                return chain[-1].id
            window = self._top_visible(points)
            if window is not None and window.id == chain[-1].id:
                return window.id
        except self.error:
            return None
        return None

    def close(self) -> None:
        self.display.close()


Focus = WindowsFocus | X11Focus


def focus_backend() -> Focus:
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
    def __init__(self, focus: Focus, accepts_title: Callable[[str], bool]):
        import pyautogui

        self.mouse: Any = pyautogui
        self.focus = focus
        self.accepts_title = accepts_title
        self.points: tuple[tuple[int, int], ...] = ()
        self.bound: int | None = None
        self.disarmed = False

    def bind(self, layout: Layout, target_window: int | None) -> None:
        self.points = tuple(rect.center for rect in layout.tiles)
        self.bound = target_window

    def current_window(self) -> int | None:
        if self.bound is None:
            return None
        active = self.focus.active()
        if active is None or active.handle != self.bound or not self.accepts_title(active.title):
            return None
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
