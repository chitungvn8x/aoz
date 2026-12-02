"""Read-only, color-aware drawer status gates. Unknown never authorizes an action."""
from functools import lru_cache
from pathlib import Path
import re
import unicodedata

import cv2


@lru_cache(maxsize=1)
def _reader():
    import easyocr
    import torch
    torch.set_num_threads(1)
    return easyocr.Reader(['vi', 'en'], gpu=False, download_enabled=False, verbose=False)


def _ocr(crop, digits=False):
    up = cv2.resize(crop, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
    if digits:
        rows = _reader().recognize(up, allowlist='0123456789:')
    else:
        rows = _reader().readtext(up)
    return [(text, float(conf)) for _, text, conf in rows]


def _plain(text):
    return ''.join(c for c in unicodedata.normalize('NFD', text.lower())
                   if unicodedata.category(c) != 'Mn')


def inspect_status(screenshot, kind):
    """Caller must first verify the existing drawer slot; no clicks or fallbacks.

    Coordinates are width-400 / height-652 with explicit CENTER anchoring.
    Source strips are real crops; never use full-tile SQDIFF or RGB reversal.
    """
    result = {'state': 'UNKNOWN', 'kind': kind}
    if screenshot is None or len(screenshot.shape) != 3 or screenshot.shape[1] != 400:
        return result
    dy = (screenshot.shape[0] - 652) // 2
    box = (90, 350 + dy, 181, 369 + dy) if kind == 'hospital' else (172, 426 + dy, 275, 455 + dy)
    x1, y1, x2, y2 = box
    crop = screenshot[y1:y2, x1:x2]
    result['roi'] = box
    if crop.shape[:2] != (y2-y1, x2-x1):
        return result
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    white = cv2.inRange(hsv, (0, 0, 160), (179, 65, 255))
    green = cv2.inRange(hsv, (35, 80, 100), (95, 255, 255))
    if kind == 'hospital':
        # Exclude the neighboring command tile's overflowing green label.
        white[:, 80:] = 0
        green[:, 80:] = 0
    result.update(white=cv2.countNonZero(white), green=cv2.countNonZero(green))
    if result['white'] < 40 and result['green'] < 30:
        return result
    try:
        rows = _ocr(crop)
        result['ocr'] = rows
        text = _plain(' '.join(t for t, c in rows if c >= .15))
        if kind == 'donation':
            numbers = re.findall(r'\d+', text)
            if len(numbers) != 1:
                return result
            number = int(numbers[0])
            if number > 0 and result['green'] >= 30:
                result['state'] = 'AVAILABLE'
                result['number'] = number
            elif numbers == ['0'] and result['white'] >= 40 and result['green'] <= 3:
                score = -1.
                for name, scales in [('donation_zero_text.png', (1., 1.08)),
                                     ('donation_zero_652_text.png', (1.,))]:
                    template = cv2.imread(str(Path(__file__).parent / 'patterns/EarlyExit' / name))
                    for scale in scales:
                        t = cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
                        if t.shape[0] <= crop.shape[0] and t.shape[1] <= crop.shape[1]:
                            score = max(score, float(cv2.minMaxLoc(cv2.matchTemplate(crop, t, cv2.TM_CCOEFF_NORMED))[1]))
                result['score'] = score
                if score >= .82:
                    result['state'] = 'ZERO'
                    result['number'] = 0
        elif result['white'] >= 40 and result['green'] <= 3:
            if ('khong co' in text and ('thuong' in text or 'tam thoi' in text)):
                result['state'] = 'NO_WORK'
            else:
                # Countdown is a compact white component inside this text row.
                points = cv2.findNonZero(white)
                if points is not None:
                    x, y, w, h = cv2.boundingRect(points)
                    if 18 <= w <= 50 and h >= 5:
                        digit_crop = crop[max(0,y-3):min(crop.shape[0],y+h+4), max(0,x-5):min(crop.shape[1],x+w+12)]
                        digits = _ocr(digit_crop, digits=True)
                        result['digits'] = digits
                        if any(re.fullmatch(r'\d{2}:\d{2}(?::\d{2})?', t) and c >= .6
                               and all(int(n) < 60 for n in t.split(':')[1:]) for t, c in digits):
                            result['state'] = 'HEALING_IN_PROGRESS'
    except Exception as exc:
        result['error'] = type(exc).__name__
    return result
