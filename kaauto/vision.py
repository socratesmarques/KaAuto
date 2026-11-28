from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from mss import MSS
from numpy.typing import NDArray

from .domain import Layout, Question, Rect

Image = NDArray[np.uint8]
Signature = tuple[Image, ...]


def monitors(capture: MSS) -> list[Rect]:
    return [
        Rect(**{name: item[name] for name in ("left", "top", "width", "height")})
        for item in capture.monitors[1:]
    ]


def capture_screen(capture: MSS, rect: Rect) -> Image:
    return np.asarray(capture.grab(rect.as_mss()))


class Vision:
    def __init__(self, layout: Layout):
        self.bounds = layout.bounds
        self.slices = [
            (
                slice(rect.top - self.bounds.top, rect.bottom - self.bounds.top),
                slice(rect.left - self.bounds.left, rect.right - self.bounds.left),
            )
            for rect in layout.tiles
        ]

    def signature(self, frame: Image) -> Signature:
        parts = []
        for tile in self.slices:
            gray = cv2.cvtColor(frame[tile], cv2.COLOR_BGRA2GRAY)
            height, width = gray.shape
            if width > 384:
                gray = cv2.resize(
                    gray, (384, max(1, round(height * 384 / width))), interpolation=cv2.INTER_AREA
                )
            parts.append(gray)
        return tuple(parts)

    def crops(self, frame: Image) -> tuple[Image, ...]:
        return tuple(cv2.cvtColor(frame[tile], cv2.COLOR_BGRA2BGR) for tile in self.slices)

    @staticmethod
    def fingerprint(crops: tuple[Image, ...]) -> str:
        digest = hashlib.blake2b(digest_size=24)
        for crop in crops:
            digest.update(f"{crop.shape[0]}x{crop.shape[1]}:".encode())
            digest.update(crop)
        return digest.hexdigest()


def same_view(first: Signature, second: Signature, *, strict: bool = False) -> bool:
    """Check both the whole tile and smaller areas for localized text changes."""
    if len(first) != len(second):
        return False
    for left, right in zip(first, second):
        if left.shape != right.shape:
            return False
        diff = cv2.absdiff(left, right)
        mask = cv2.compare(diff, 22 if strict else 30, cv2.CMP_GT)
        if cv2.countNonZero(mask) / mask.size > (0.0015 if strict else 0.004):
            return False
        width, height = min(8, mask.shape[1]), min(4, mask.shape[0])
        cells = cv2.resize(mask, (width, height), interpolation=cv2.INTER_AREA)
        if cells.max() > (7 if strict else 13):
            return False
    return True


@dataclass
class ViewState:
    baseline: Signature | None = None
    since: float = 0
    frames: int = 0
    epoch: int = 0

    def observe(self, signature: Signature, timestamp: float) -> bool:
        if self.baseline is not None and same_view(self.baseline, signature):
            self.frames += 1
            return False
        self.baseline, self.since, self.frames = signature, timestamp, 1
        self.epoch += 1
        return True


@dataclass(frozen=True)
class Readout:
    question: Question
    blank: bool


class OCR:
    def __init__(self, models_dir: Path):
        from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR

        cv2.setNumThreads(1)
        models_dir.mkdir(parents=True, exist_ok=True)
        self.engine = RapidOCR(
            params={
                "Global.model_root_dir": str(models_dir),
                "Global.use_cls": False,
                "Global.log_level": "error",
                "Global.text_score": 0.35,
                "Det.model_type": ModelType.MOBILE,
                "Det.ocr_version": OCRVersion.PPOCRV5,
                "Det.limit_side_len": 864,
                "Det.limit_type": "max",
                "Rec.model_type": ModelType.MOBILE,
                "Rec.lang_type": LangRec.LATIN,
                "Rec.ocr_version": OCRVersion.PPOCRV5,
                "EngineConfig.onnxruntime.intra_op_num_threads": 2,
                "EngineConfig.onnxruntime.inter_op_num_threads": 1,
            }
        )
        warm = np.full((105, 390, 3), 244, dtype=np.uint8)
        cv2.putText(
            warm,
            "KaAuto OCR",
            (20, 66),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.35,
            (15, 15, 15),
            2,
            cv2.LINE_AA,
        )
        self.engine(warm)

    def read(self, crops: tuple[Image, ...]) -> Readout:
        # Pack all regions into one detector pass. Gutters keep text boxes separate.
        images = []
        for image in crops:
            height, width = image.shape[:2]
            scale = min(1.0, 768 / width, 220 / height)
            if scale < 1:
                image = cv2.resize(
                    image,
                    (round(width * scale), round(height * scale)),
                    interpolation=cv2.INTER_AREA,
                )
            images.append(image)
        # A two-column sheet keeps the long side small and preserves text scale.
        pairs = [images[i : i + 2] for i in range(1, len(images), 2)]
        rows = [[images[0]], *pairs]
        gutter = 16
        width = max(sum(img.shape[1] + gutter for img in row) for row in rows) + gutter
        height = sum(max(img.shape[0] for img in row) + gutter for row in rows) + gutter
        sheet = np.full((height, width, 3), 232, dtype=np.uint8)
        regions = []
        y = gutter
        for row in rows:
            x = gutter
            for img in row:
                h, w = img.shape[:2]
                sheet[y : y + h, x : x + w] = img
                regions.append(Rect(x, y, w, h))
                x += w + gutter
            y += max(img.shape[0] for img in row) + gutter

        output = self.engine(sheet, use_det=True, use_cls=False)
        lines: list[list[tuple[float, float, str, float]]] = [[] for _ in regions]
        if output.boxes is not None and output.txts and output.scores is not None:
            for box, text, score in zip(output.boxes, output.txts, output.scores):
                x, y = box.mean(axis=0)
                for region, tile_lines in zip(regions, lines):
                    if region.left <= x < region.right and region.top <= y < region.bottom:
                        clean = text.strip()
                        if clean:
                            tile_lines.append((float(y), float(x), clean, float(score)))
                        break
        if lines[0]:
            for i in range(1, len(lines)):
                if not lines[i] or (len(lines[i]) == 1 and lines[i][0][3] < 0.8):
                    direct = self._short_option(crops[i])
                    if direct is not None:
                        lines[i] = [direct]
        ordered = [self._reading_order(tile) for tile in lines]
        confidence = min((score for tile in lines for _, _, _, score in tile), default=0.0)
        return Readout(Question(ordered[0], tuple(ordered[1:]), confidence), not any(lines))

    @staticmethod
    def _foreground(image: Image) -> Image | None:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        border = np.concatenate([gray[0], gray[-1], gray[:, 0], gray[:, -1]])
        background = int(np.median(border))
        if np.mean(np.abs(border.astype(np.int16) - background) > 30) > 0.03:
            return None
        return cv2.compare(cv2.absdiff(gray, background), 45, cv2.CMP_GT)

    def _short_option(self, image: Image) -> tuple[float, float, str, float] | None:
        # The text detector can miss isolated digits on uniform answer buttons.
        mask = self._foreground(image)
        if mask is None:
            return None
        x, y, width, height = cv2.boundingRect(mask)
        if not (
            height >= 9
            and 3 <= width <= height * 5
            and x > 1
            and y > 1
            and x + width < mask.shape[1] - 1
            and y + height < mask.shape[0] - 1
        ):
            return None
        crop = cv2.bitwise_not(mask[y : y + height, x : x + width])
        cut = cv2.copyMakeBorder(crop, 5, 5, 5, 5, cv2.BORDER_CONSTANT, value=255)
        result = self.engine(cv2.cvtColor(cut, cv2.COLOR_GRAY2BGR), use_det=False, use_cls=False)
        if result.txts and result.scores is not None:
            text, score = result.txts[0].strip(), float(result.scores[0])
            if 1 <= len(text) <= 6 and score >= 0.82:
                return float(y), float(x), text, score * 0.94
        return None

    @staticmethod
    def _reading_order(lines: list[tuple[float, float, str, float]]) -> str:
        rows: list[list[tuple[float, float, str, float]]] = []
        for line in sorted(lines):
            if not rows or line[0] - rows[-1][0][0] > 9:
                rows.append([])
            rows[-1].append(line)
        return " ".join(item[2] for row in rows for item in sorted(row, key=lambda line: line[1]))
