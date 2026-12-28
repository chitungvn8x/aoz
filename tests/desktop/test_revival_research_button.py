"""Nut xanh "Nghien cuu": doc duoc tren ca S10+ va Note10+, va nhiem vu nghien cuu nhan ra du OCR sai chu."""
import os
import sys

import cv2
import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_reward_plans import ESC, GO, OPEN, frame, play, rp  # noqa: E402,F401
import city_expansion_task as ce  # noqa: E402
import roi_adapter  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "revival_plan")


def note10(img):
    """Khung Note10+ (861 = vien 39 + 822): bang o giua man hinh thap hon 8 px."""
    game = cv2.copyMakeBorder(img[39:], 8, 9, 0, 0, cv2.BORDER_REPLICATE)
    return np.vstack([np.zeros((39, 400, 3), np.uint8), game])


def test_button_is_read_on_both_phones():
    for img, y in ((frame("science_start"), 630), (note10(frame("science_start")), 638)):
        text, screen = ce.recognise(img)
        assert rp.find_page(img, text, screen) == rp.Page.SCIENCE_START
        spot = rp.find_research_button(img)
        assert spot and abs(spot[0] - 290) < 6 and abs(spot[1] - y) < 5
        x, y = spot
        img[y - 20:y + 20, x - 75:x + 75] = img[y - 20:y + 20, x - 75:x + 75].mean(axis=2, keepdims=True).astype(np.uint8)
        assert rp.find_research_button(img) is None               # nut xam: thieu dieu kien
    for name in ("convoy_open", "science_busy", "science_busy_gold", "commander_skill"):
        assert rp.find_research_button(frame(name)) is None, name


class Screens:
    """Hai man hinh Note10+: bang cong nghe, bam trung nut thi sang bang dang chay."""

    def __init__(self):
        self.now, self.taps = "science_start", []

    def capture(self):
        return note10(frame(self.now))

    def click(self, x, y):
        self.taps.append((x, y))
        if self.now == "science_start" and 220 < x < 360 and 623 < y < 655:
            self.now = "science_busy"


def test_the_task_presses_it_on_the_note10():
    game = Screens()
    task = rp.RevivalPlanTask(game, sleep_fn=lambda s: None)
    task._quest = rp.QuestRow(500, False, "batdaunghiencuukientruchoc", "0/1")
    img = game.capture()
    task._on_science_start(img, ce.recognise(img)[0])
    assert game.now == "science_busy" and task.stats["researches"] == 1 and not task._blocked


@pytest.mark.parametrize("label", [
    "beitdiunehiencuukonhoclvttrongtrunctamcangnghe", "beitdiunehiencuukionhoclvttrongtrunctamcongnghe",
    "lchh0t2haicongnghekhacnhautrongtung0mkhoahec", "bstdiunehiencuukienhocitv1tronetrunctamcone"])
def test_research_quest_is_known_through_ocr_mistakes(label):
    assert rp.menu_for(label) == "menu_research"


@pytest.mark.parametrize("label,menu", [
    ("dondepdubngph6no10", None), ("chieumeiodonvibinhsitoidoanhtraidungsi", None), ("tuscratrungtamchihuy", None),
    ("tienhanhchieumesiquancaocap1lin", "menu_recruit"), ("bonhiem2siquantrongtrungtamchihuy", "menu_appoint"),
    ("capcaasiquanbatkdatlv3", "menu_officer"), ("diemsang1congnghechihuybatk", None)])
def test_other_quests_keep_their_button(label, menu):
    assert rp.menu_for(label) == menu


def test_portrait_beside_the_menu_is_not_the_guide_ring():
    """Phone 4, 27/12: menu Trung tam khoa hoc da mo ma bot bam vong xanh quanh chan dung o cot trai."""
    img = cv2.imread(os.path.join(os.path.dirname(FIX), "revival_research", "menu_research_portrait.png"))

    class Game:
        taps = []

        def capture(self):
            return img

        def click(self, x, y):
            self.taps.append((x, y))

    for label in ("beitdiunehiencuukonhoclvttrongtrunctamcangnghe", "khong doc duoc gi"):
        Game.taps = []
        task = rp.RevivalPlanTask(Game(), sleep_fn=lambda s: None)
        task._quest = rp.QuestRow(500, False, label, "0/1")
        assert task._walk(task.adapter.capture())
        assert not Game.taps or abs(Game.taps[0][0] - 281) < 12, Game.taps      # nut Nghien cuu, khong phai (33, 557)
