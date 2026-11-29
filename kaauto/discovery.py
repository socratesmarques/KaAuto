from __future__ import annotations

import re
from dataclasses import dataclass
from time import perf_counter
from typing import Literal

import cv2
import numpy as np
from mss import MSS

from .clicks import Focus
from .domain import Layout, Rect
from .vision import Image, capture_screen, monitors

# Standard answer colors and common darker variants (RGB).
KAHOOT = (
    ((226, 27, 60), (198, 15, 49)),
    ((19, 104, 206), (0, 87, 186)),
    ((216, 158, 0), (189, 133, 0)),
    ((38, 137, 12), (30, 109, 9)),
    ((134, 76, 191), (112, 63, 161)),
    ((10, 163, 163), (3, 126, 126)),
)
SIMULATOR = (
    ((34, 102, 86),),
    ((48, 61, 119),),
    ((137, 63, 81),),
    ((123, 84, 28),),
    ((99, 61, 135),),
    ((33, 92, 132),),
)


@dataclass(frozen=True)
class Tile:
    rect: Rect
    color: int


class QuizDetector:
    def __init__(self, simulator: bool = False):
        self.simulator = simulator
        palette = SIMULATOR if simulator else KAHOOT
        tolerance = 14 if simulator else 29
        self.bands = [
            [
                (
                    tuple(max(0, v - tolerance) for v in rgb[::-1]) + (0,),
                    tuple(min(255, v + tolerance) for v in rgb[::-1]) + (255,),
                )
                for rgb in colors
            ]
            for colors in palette
        ]

    def find(self, frame: Image, monitor: Rect) -> list[Layout]:
        height, width = frame.shape[:2]
        scale = min(1.0, 1080 / width, 790 / height)
        small = frame
        if scale < 1.0:
            small = cv2.resize(
                frame, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_AREA
            )
        sx, sy = width / small.shape[1], height / small.shape[0]
        tiles = self._tiles(small)
        groups = self._groups(tiles)
        if not groups:
            return []
        gray = cv2.cvtColor(small, cv2.COLOR_BGRA2GRAY)
        layouts = []
        for group in groups:
            bounds = encompassing([tile.rect for tile in group])
            prompt = self._prompt(gray, bounds, group[0].rect.height)
            if prompt is None:
                continue
            options = tuple(self._physical(tile.rect, monitor, sx, sy) for tile in group)
            question = self._physical(prompt, monitor, sx, sy)
            try:
                layouts.append(Layout(question, options, monitor))
            except ValueError:
                continue
        return layouts

    def _tiles(self, frame: Image) -> list[Tile]:
        tiles = []
        for color, bands in enumerate(self.bands):
            mask = np.zeros(frame.shape[:2], dtype=np.uint8)
            for low, high in bands:
                cv2.bitwise_or(mask, cv2.inRange(frame, low, high), dst=mask)
            for contour in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
                x, y, width, height = cv2.boundingRect(contour)
                if (
                    width >= 55
                    and height >= 25
                    and 0 < x < x + width < frame.shape[1]
                    and 0 < y < y + height < frame.shape[0]
                    and width / height >= 0.72
                    and width / height <= 19
                    and cv2.contourArea(contour) >= width * height * 0.83
                ):
                    tiles.append(Tile(Rect(x, y, width, height), color))
        # Limit the comparisons needed on a screen full of unrelated colors.
        return sorted(tiles, key=lambda tile: tile.rect.width * tile.rect.height, reverse=True)[:36]

    @staticmethod
    def _neighbors(first: Rect, second: Rect) -> bool:
        w, h = min(first.width, second.width), min(first.height, second.height)
        if max(first.height, second.height) > h * 1.3:
            return False
        dx, dy = abs(first.center[0] - second.center[0]), abs(first.center[1] - second.center[1])
        adjacent_row = h * 0.86 <= dy <= h * 1.48
        if max(first.width, second.width) <= w * 1.28:
            column = dx <= max(6, w * 0.12) and adjacent_row
            row = dy <= max(5, h * 0.18) and w * 0.89 <= dx <= w * 1.26
            return column or row
        wide, small = sorted((first, second), key=lambda rect: rect.width, reverse=True)
        return (
            adjacent_row
            and 1.8 <= wide.width / small.width <= 2.3
            and wide.left - 4 <= small.left
            and small.right <= wide.right + 4
        )

    def _groups(self, tiles: list[Tile]) -> list[list[Tile]]:
        remaining = set(tiles)
        groups = []
        while remaining:
            group = [remaining.pop()]
            for tile in group:
                attached = {other for other in remaining if self._neighbors(tile.rect, other.rect)}
                group.extend(attached)
                remaining.difference_update(attached)
            colors = {tile.color for tile in group}
            count = len(group)
            if not 2 <= count <= 6 or len(colors) != count:
                continue
            if not set(range(min(count, 4))).issubset(colors):
                continue
            ordered = self._ordered_grid(group)
            if ordered:
                groups.append(ordered)
        return groups

    @staticmethod
    def _ordered_grid(group: list[Tile]) -> list[Tile] | None:
        rows: list[list[Tile]] = []
        tolerance = max(5, min(tile.rect.height for tile in group) * 0.18)
        for tile in sorted(group, key=lambda tile: tile.rect.center[1]):
            if not rows or abs(rows[-1][0].rect.center[1] - tile.rect.center[1]) > tolerance:
                rows.append([])
            rows[-1].append(tile)
        if len(rows) > 3 and any(len(row) > 1 for row in rows):
            return None
        columns = max(map(len, rows))
        if columns > 3 or any(len(row) != columns for row in rows[:-1]):
            return None
        for row in rows:
            row.sort(key=lambda tile: tile.rect.left)
        first_row = [tile.rect for tile in rows[0]]
        for row in rows[1:]:
            if columns == 2 and len(row) == 1:
                wide = row[0].rect
                if (
                    abs(wide.left - first_row[0].left) <= 6
                    and abs(wide.right - first_row[-1].right) <= 6
                ):
                    continue
            if any(
                abs(tile.rect.center[0] - first_row[index].center[0]) > tile.rect.width * 0.15
                or abs(tile.rect.width - first_row[index].width) > first_row[index].width * 0.28
                for index, tile in enumerate(row)
            ):
                return None
        return [tile for row in rows for tile in row]

    @staticmethod
    def _prompt(gray: Image, buttons: Rect, tile_height: int) -> Rect | None:
        pad = max(8, round(buttons.width * 0.13))
        x0, x1 = max(0, buttons.left - pad), min(gray.shape[1], buttons.right + pad)
        y0 = max(0, buttons.top - max(round(tile_height * 2.75), 110))
        patch = gray[y0 : buttons.top, x0:x1]
        if patch.shape[0] < 23:
            return None
        quantized = patch[::4, ::3] // 6
        counts = np.bincount(quantized.ravel(), minlength=43)
        levels = np.argsort(counts[24:])[-6:] + 24
        panels = []
        for level in levels:
            values = patch[::4, ::3][quantized == level]
            if values.size < 18:
                continue
            value = int(np.median(values))
            mask = cv2.inRange(patch, value - 5, value + 5)
            for contour in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
                x, y, width, height = cv2.boundingRect(contour)
                rect = Rect(x + x0, y + y0, width, height)
                if (
                    buttons.width * 0.64 <= width <= buttons.width * 1.18
                    and 22 <= height <= min(buttons.width * 0.50, round(tile_height * 1.9), 172)
                    and abs(rect.center[0] - buttons.center[0]) <= buttons.width * 0.17
                    and 3 <= buttons.top - rect.bottom <= max(56, tile_height * 1.12)
                    and cv2.contourArea(contour) >= width * height * 0.78
                ):
                    panels.append(rect)
        return max(panels, key=lambda rect: (rect.bottom, rect.width), default=None)

    @staticmethod
    def _physical(rect: Rect, monitor: Rect, sx: float, sy: float) -> Rect:
        # Read inside the rounded corners and avoid the button's drop shadow.
        inset = max(3, min(7, round(rect.height * 0.055)))
        left = round((rect.left + inset) * sx)
        top = round((rect.top + inset) * sy)
        right = round((rect.right - inset) * sx)
        bottom = round((rect.bottom - inset) * sy)
        return Rect(monitor.left + left, monitor.top + top, right - left, bottom - top)


def encompassing(rects: list[Rect]) -> Rect:
    left, top = min(rect.left for rect in rects), min(rect.top for rect in rects)
    return Rect(left, top, max(r.right for r in rects) - left, max(r.bottom for r in rects) - top)


def close_layout(first: Layout, second: Layout) -> bool:
    if first.monitor != second.monitor or len(first.tiles) != len(second.tiles):
        return False
    # The small contour image can shift by a rounded pixel on a hover.
    return all(
        max(
            abs(a.left - b.left),
            abs(a.top - b.top),
            abs(a.right - b.right),
            abs(a.bottom - b.bottom),
        )
        <= 4
        for a, b in zip(first.tiles, second.tiles)
    )


QuizSource = Literal["kahoot", "simulator"]


@dataclass(frozen=True)
class LocatedQuiz:
    layout: Layout
    screen_number: int
    window: int | None
    source: QuizSource = "kahoot"


@dataclass(frozen=True)
class Scan:
    location: LocatedQuiz
    frame: Image


def panel_frame(frame: Image, layout: Layout) -> Image:
    rect, monitor = layout.bounds, layout.monitor
    x, y = rect.left - monitor.left, rect.top - monitor.top
    return frame[y : y + rect.height, x : x + rect.width]


BROWSER_SUFFIXES = ("chromium", "chrome", "firefox", "edge", "brave", "vivaldi", "opera")
QUESTION_PROGRESS = re.compile(r"\b\d+\s*(?:/|de|of|von|sur|di|van|av|z)\s*\d+\b")


def quiz_source(title: str) -> QuizSource | None:
    title = " ".join(title.casefold().split())
    parts = re.split(r" [-–—|] ", title)
    browser = len(parts) > 1 and parts[-1].endswith(BROWSER_SUFFIXES)
    if browser:
        parts.pop()
    if parts[0] == "simulador local · kaauto" and (len(parts) == 1 or browser):
        return "simulator"
    names = ("kahoot!", "kahoot", "play kahoot!", "kahoot.it")
    if parts[0] in names and (len(parts) == 1 or browser):
        return "kahoot"
    # The participant tab changes from "Kahoot!" to "Quiz, 11 de 13 - Kahoot!".
    if (
        len(parts) >= 2
        and parts[1] in names
        and QUESTION_PROGRESS.search(parts[0])
        and (len(parts) == 2 or browser)
    ):
        return "kahoot"
    return None


class ScreenLocator:
    def __init__(self, capture: MSS, focus: Focus | None):
        self.capture, self.focus = capture, focus
        self.detectors: dict[QuizSource, QuizDetector] = {
            "kahoot": QuizDetector(),
            "simulator": QuizDetector(simulator=True),
        }
        self.screens = monitors(capture)
        if not self.screens:
            raise ValueError("Nenhuma tela disponível para captura.")
        primary = capture.primary_monitor or {}
        self.primary = next(
            (
                screen
                for screen in self.screens
                if all(primary.get(key) == value for key, value in screen.as_mss().items())
            ),
            None,
        )

    @staticmethod
    def accepts_title(title: str) -> bool:
        return quiz_source(title) is not None

    def scan(self, previous: LocatedQuiz | None) -> tuple[Scan | None, float]:
        active = self.focus.active() if self.focus else None
        active_source = quiz_source(active.title) if active else None
        capture_ms = 0.0
        frames = {}
        for screen in self.screens:
            started = perf_counter()
            frames[screen] = capture_screen(self.capture, screen)
            capture_ms += (perf_counter() - started) * 1000

        preferred = active_source or (previous.source if previous else "kahoot")
        candidates = []
        for source in (preferred, "simulator" if preferred == "kahoot" else "kahoot"):
            matches = [
                match
                for screen, frame in frames.items()
                for match in self._matches(frame, screen, source)
            ]
            if active_source == source:
                foreground = [match for match in matches if match.location.window == active.handle]
                if foreground:
                    return (foreground[0] if len(foreground) == 1 else None), capture_ms
            candidates.extend(matches)
        return (candidates[0] if len(candidates) == 1 else None), capture_ms

    def _matches(self, frame: Image, screen: Rect, source: QuizSource) -> list[Scan]:
        matches = []
        for layout in self.detectors[source].find(frame, screen):
            window = None
            if self.focus:
                window = self.focus.visible(tuple(rect.center for rect in layout.tiles))
                if window is None or quiz_source(window.title) != source:
                    continue
            location = LocatedQuiz(
                layout, self.screens.index(screen) + 1, window.handle if window else None, source
            )
            matches.append(Scan(location, frame))
        return matches

    def confirm(self, location: LocatedQuiz) -> Image | None:
        active = self.focus.active() if self.focus else None
        if (
            active is None
            or active.handle != location.window
            or quiz_source(active.title) != location.source
        ):
            return None
        screen = location.layout.monitor
        frame = capture_screen(self.capture, screen)
        matches = [
            match
            for match in self._matches(frame, screen, location.source)
            if match.location.window == active.handle
        ]
        if len(matches) == 1 and close_layout(location.layout, matches[0].location.layout):
            return panel_frame(frame, location.layout)
        return None
