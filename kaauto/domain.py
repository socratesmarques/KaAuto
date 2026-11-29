from __future__ import annotations

import hashlib
import json
import unicodedata
from dataclasses import dataclass, field
from typing import Literal


def normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    @property
    def center(self) -> tuple[int, int]:
        return self.left + self.width // 2, self.top + self.height // 2

    def contains(self, other: Rect) -> bool:
        return (
            self.left <= other.left < other.right <= self.right
            and self.top <= other.top < other.bottom <= self.bottom
        )

    def intersects(self, other: Rect) -> bool:
        return (
            self.left < other.right
            and other.left < self.right
            and self.top < other.bottom
            and other.top < self.bottom
        )

    def as_mss(self) -> dict[str, int]:
        return {"left": self.left, "top": self.top, "width": self.width, "height": self.height}


@dataclass(frozen=True)
class Layout:
    prompt: Rect
    options: tuple[Rect, ...]
    monitor: Rect

    def __post_init__(self) -> None:
        if not 2 <= len(self.options) <= 6:
            raise ValueError("O quiz precisa ter de duas a seis alternativas.")
        for index, rect in enumerate(self.tiles):
            if rect.width < 30 or rect.height < 20 or not self.monitor.contains(rect):
                raise ValueError(
                    "A área de leitura precisa ter tamanho suficiente e ficar dentro da tela."
                )
            if any(rect.intersects(other) for other in self.tiles[:index]):
                raise ValueError("As regiões de leitura precisam ficar separadas.")

    @property
    def tiles(self) -> tuple[Rect, ...]:
        return (self.prompt, *self.options)

    @property
    def bounds(self) -> Rect:
        left = min(rect.left for rect in self.tiles)
        top = min(rect.top for rect in self.tiles)
        return Rect(
            left,
            top,
            max(rect.right for rect in self.tiles) - left,
            max(rect.bottom for rect in self.tiles) - top,
        )


@dataclass(frozen=True)
class Question:
    prompt: str
    options: tuple[str, ...]
    ocr_confidence: float

    @property
    def identity(self) -> str:
        value = json.dumps(
            [normalized(self.prompt), sorted(map(normalized, self.options))],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(value.encode()).hexdigest()

    @property
    def valid(self) -> bool:
        options = set(map(normalized, self.options))
        return (
            len(normalized(self.prompt)) >= 3
            and "" not in options
            and 2 <= len(options) == len(self.options) <= 6
        )


@dataclass(frozen=True)
class Answer:
    index: int | None
    confidence: float
    source: Literal["API", "Cache"] = "API"


@dataclass(frozen=True)
class Settings:
    url: str
    model: str
    key: str = field(repr=False)
    min_confidence: float = 0.85
    fps: int = 35
    max_age: float = 8.0

    @property
    def namespace(self) -> str:
        return f"{self.url.rstrip('/')}|{self.model}|1"


@dataclass
class Timing:
    capture: float = 0
    detect: float = 0
    stabilize: float = 0
    ocr: float | None = None
    cache: float = 0
    api: float | None = None
    click: float | None = None
    total: float = 0


@dataclass(frozen=True)
class Result:
    question: Question
    answer: Answer | None
    timing: Timing
    status: str
    clicked: bool = False

    @property
    def confidence(self) -> float | None:
        if self.answer is None or self.answer.index is None:
            return None
        return min(self.answer.confidence, self.question.ocr_confidence)
