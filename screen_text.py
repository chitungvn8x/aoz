"""screen_text.py - Doc chu tren man hinh game bang Windows OCR va tim cum tu gan dung.

May chi co goi OCR en-US nen chu Viet bi doc sai dau ("Miễn phí" -> "Mién phi").
Module bo dau ca hai phia roi so khop mo, nen chi can viet cum tu khong dau.
"""
from __future__ import annotations

import asyncio
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import List, Optional, Sequence, Tuple

import cv2
import numpy as np

Box = Tuple[float, float, float, float]  # x0, y0, x1, y1 (pixel cua anh goc)


def fold(text: str) -> str:
    """Bo dau, viet thuong, chi giu chu va so."""
    text = text.replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFD", text)
    return "".join(c for c in text.lower() if c.isascii() and c.isalnum())


@dataclass(frozen=True)
class Word:
    text: str
    box: Box


@dataclass(frozen=True)
class Hit:
    score: float
    box: Box

    @property
    def center(self) -> Tuple[int, int]:
        return round((self.box[0] + self.box[2]) / 2), round((self.box[1] + self.box[3]) / 2)


class ScreenText:
    """Cac dong chu doc duoc tren mot anh."""

    def __init__(self, lines: Sequence[Sequence[Word]], width: int, height: int):
        self.lines = [list(line) for line in lines if line]
        self.width, self.height = width, height

    def line_texts(self) -> List[Tuple[str, Box]]:
        return [(" ".join(w.text for w in line), _union(line)) for line in self.lines]

    def find_all(self, phrase: str, region: Optional[Box] = None, threshold: float = 0.76) -> List[Hit]:
        """Tim cum tu; region la ty le (x0, y0, x1, y1) 0..1, xet theo tam cua cum tu."""
        want = fold(phrase)
        n = max(1, len(phrase.split()))
        hits: List[Hit] = []
        for line in self.lines:
            best: Optional[Hit] = None
            for size in range(max(1, n - 2), n + 2):
                for i in range(0, len(line) - size + 1):
                    words = line[i:i + size]
                    got = fold("".join(w.text for w in words))
                    if not got or abs(len(got) - len(want)) > max(2, len(want) // 3):
                        continue
                    score = SequenceMatcher(None, want, got).ratio()
                    if score < threshold or (best is not None and score <= best.score):
                        continue
                    box = _union(words)
                    if region is not None:
                        cx = (box[0] + box[2]) / 2 / self.width
                        cy = (box[1] + box[3]) / 2 / self.height
                        if not (region[0] <= cx <= region[2] and region[1] <= cy <= region[3]):
                            continue
                    best = Hit(score, box)
            if best is not None:
                hits.append(best)
        return sorted(hits, key=lambda h: (h.box[1], h.box[0]))

    def find(self, phrase: str, region: Optional[Box] = None, threshold: float = 0.76) -> Optional[Hit]:
        hits = self.find_all(phrase, region, threshold)
        return max(hits, key=lambda h: h.score) if hits else None


GOLD_PROMPTS = ("ngai se su dung vang de mua", "ngai muon dung mot it vang de")


def asks_for_gold(text: "ScreenText") -> bool:
    """Popup giua man hinh hoi dung vang (mua phan tai nguyen thieu, hoac hoan thanh ngay)."""
    return any(text.find(p, (0, .20, 1, .70), .82) for p in GOLD_PROMPTS)


def _union(words: Sequence[Word]) -> Box:
    return (min(w.box[0] for w in words), min(w.box[1] for w in words),
            max(w.box[2] for w in words), max(w.box[3] for w in words))


def _new_engine():
    from winrt.windows.globalization import Language
    from winrt.windows.media.ocr import OcrEngine

    engine = OcrEngine.try_create_from_language(Language("en-US"))
    if engine is None:
        engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        raise RuntimeError("Windows OCR khong co goi ngon ngu nao (can en-US)")
    return engine


def read_text(image: np.ndarray, crop: Optional[Box] = None, scale: float = 2.5) -> ScreenText:
    """OCR ca anh, hoac mot vung crop (ty le 0..1). Toa do tra ve luon theo anh goc."""
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.storage.streams import DataWriter

    h, w = image.shape[:2]
    x0, y0, x1, y1 = (0, 0, w, h) if crop is None else (
        max(0, int(crop[0] * w)), max(0, int(crop[1] * h)), min(w, int(crop[2] * w)), min(h, int(crop[3] * h)))
    part = image[y0:y1, x0:x1]
    if part.size == 0:
        return ScreenText([], w, h)
    big = cv2.resize(part, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    bgra = cv2.cvtColor(big, cv2.COLOR_BGR2BGRA)
    writer = DataWriter()
    writer.write_bytes(bgra.tobytes())
    bitmap = SoftwareBitmap.create_copy_from_buffer(
        writer.detach_buffer(), BitmapPixelFormat.BGRA8, bgra.shape[1], bgra.shape[0])
    engine = _new_engine()

    async def _go():
        return await engine.recognize_async(bitmap)

    lines = []
    for line in asyncio.run(_go()).lines:
        words = []
        for word in line.words:
            r = word.bounding_rect
            words.append(Word(word.text, (x0 + r.x / scale, y0 + r.y / scale,
                                          x0 + (r.x + r.width) / scale, y0 + (r.y + r.height) / scale)))
        lines.append(words)
    return ScreenText(lines, w, h)


_TIME_RE = re.compile(r"(?:(\d+)\s*d\s*)?(\d{1,2}):(\d{2})(?::(\d{2}))?")


def dark_on_white(image: np.ndarray, floor: int = 110, gain: float = 1.76) -> np.ndarray:
    """Light letters (white, red, yellow) on a dark picture -> black on white, everything darker than floor blank.

    Windows OCR often returns nothing for one short line on a dark background; with this it reads."""
    bright = image.max(axis=2).astype(np.int16)
    gray = 255 - np.clip((bright - floor) * gain, 0, 255).astype(np.uint8)
    return np.dstack([gray] * 3)


def parse_duration(text: str) -> Optional[int]:
    """'03:34:01' -> 12841, '34:00' -> 2040, '1d 02:00:00' -> 93600; None neu khong doc duoc."""
    clean = text.replace("O", "0").replace("o", "0").replace("l", "1")
    clean = re.sub(r"\s*[•·:.]+\s*", ":", clean)     # OCR hay doc ':' thanh '•.' hoac '.'
    clean = re.sub(r"(?<=\d) (?=\d:)", "", clean)      # '2 7:57' -> '27:57'
    m = _TIME_RE.search(clean)
    if not m:
        return None
    days, a, b, c = int(m.group(1) or 0), int(m.group(2)), int(m.group(3)), m.group(4)
    if b > 59 or (c is not None and int(c) > 59):
        return None
    seconds = a * 3600 + b * 60 + int(c) if c is not None else a * 60 + b
    return days * 86400 + seconds
