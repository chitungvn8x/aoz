"""tools/collect_shop_shots.py: only looks, saves each new page of goods once, stops when it has enough."""
import glob
import os

import cv2
import numpy as np

from tools import collect_shop_shots as cs

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def shot(name):
    return cv2.imread(os.path.join(FIX, name))


class Phone:
    """Every other method (click, swipe...) is missing on purpose."""
    def __init__(self, frames):
        self.frames = iter(frames)

    def capture_raw(self):
        frame = next(self.frames, None)
        if frame is None:
            raise KeyboardInterrupt
        if isinstance(frame, Exception):
            raise frame
        return frame


def pages():
    found = {}
    for folder in ("black_market", "z_coin_shop"):
        for path in sorted(glob.glob(os.path.join(FIX, folder, "*.png"))):
            img = cv2.imread(path)
            if img.shape[0] > 1.8 * img.shape[1]:
                found.setdefault(cs.which_page(cs.normal(img)), img)
    return found


def test_saves_each_page_once_and_waits_for_a_still_screen(tmp_path, monkeypatch):
    monkeypatch.setattr(cs.time, "sleep", lambda s: None)
    found = pages()
    other = found.pop(None)
    found = {k: v for k, v in found.items() if k[1] != "khac"}
    assert set(found) == {("cho_den", "mua"), ("cho_den", "ban"), ("cho_den", "doi"), ("xu_z", "mua"), ("xu_z", "ban")}
    frames = [OSError("wifi"), other, other]
    for img in list(found.values()) * 2:                     # the same goods a second time
        frames += [img, img, img]
    moving = np.roll(found["cho_den", "doi"], 60, axis=0)    # seen for one frame only: still scrolling
    collector = cs.Collector(str(tmp_path))
    try:
        cs.watch(collector, Phone(frames + [moving, other]), every=0)
    except KeyboardInterrupt:
        pass
    assert {k: len(v) for k, v in collector.saved.items()} == {k: 1 for k in found}
    assert len(glob.glob(str(tmp_path / "*" / "*.png"))) == 5
    assert len(collector.sheets()) == 2


def test_stops_by_itself_when_full(tmp_path, monkeypatch):
    monkeypatch.setattr(cs.time, "sleep", lambda s: None)
    img = pages()["xu_z", "ban"]
    collector = cs.Collector(str(tmp_path), {"xu_z": {"ban": 1}})
    cs.watch(collector, Phone([img] * 9), every=0)
    assert collector.full()


def test_reads_the_pictures_the_bot_saved(tmp_path):
    """Popups over a shop are kept in their own group; broken files and other screens are passed over."""
    logs = tmp_path / "logs" / "black_market"
    logs.mkdir(parents=True)
    for key, img in pages().items():
        cv2.imwrite(str(logs / f"{key}.png".replace("'", "")), img)
    (logs / "broken.png").write_bytes(b"x")
    (logs / "empty.png").write_bytes(b"")
    limits = {s: {**tabs, "khac": cs.OTHER} for s, tabs in cs.LIMITS.items()}
    collector = cs.Collector(str(tmp_path / "out"), limits)
    cs.read_folders(collector, [str(tmp_path / "logs")])
    assert all(len(v) == 1 for v in collector.saved.values()), collector.progress()
