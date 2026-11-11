import cv2, os, pytest
from quest_task import QuestDetector

@pytest.fixture
def detector():
    return QuestDetector()

def test_popup_detected_live023(detector):
    p = r"D:\Automation AI Tool\AOZ_DEVICE_ISOLATION\debug\quest\quest_0011.png"
    assert os.path.exists(p)
    sc = cv2.imread(p)
    det, score = detector.detect_quest_reward_popup(sc)
    assert det is True
    assert score <= 0.15

def test_popup_detected_live029(detector):
    p = r"D:\Automation AI Tool\AOZ_DEVICE_ISOLATION\artifacts\codex_review_20261105\live_029_final.png"
    assert os.path.exists(p)
    raw = cv2.imread(p)
    sc = cv2.resize(raw, (400, round(raw.shape[0]*400.0/raw.shape[1])), interpolation=cv2.INTER_AREA)
    det, score = detector.detect_quest_reward_popup(sc)
    assert det is True
    assert score <= 0.15

@pytest.mark.parametrize("path", [
    r"D:\Automation AI Tool\AOZ_DEVICE_ISOLATION\artifacts\codex_review_20261105\live_029_input_001_before.png",
    r"D:\Automation AI Tool\AOZ_DEVICE_ISOLATION\artifacts\codex_review_20261105\live_029_input_002_before.png",
    r"D:\Automation AI Tool\AOZ_DEVICE_ISOLATION\artifacts\codex_review_20261105\live_029_input_003_before.png",
    r"D:\Automation AI Tool\AOZ_DEVICE_ISOLATION\artifacts\codex_review_20261105\live_029_before.png",
    r"D:\Automation AI Tool\AOZ_DEVICE_ISOLATION\artifacts\codex_review_20261105\live_029_main_city_verified.png",
    r"D:\Automation AI Tool\AOZ_DEVICE_ISOLATION\debug\quest\quest_0006.png",
    r"D:\Automation AI Tool\AOZ_DEVICE_ISOLATION\debug\quest\quest_0012.png",
])
def test_no_false_positive_popup(detector, path):
    if not os.path.exists(path):
        pytest.skip("file not found")
    sc = cv2.imread(path)
    if sc.shape[1] != 400:
        sc = cv2.resize(sc, (400, round(sc.shape[0]*400.0/sc.shape[1])), interpolation=cv2.INTER_AREA)
    det, score = detector.detect_quest_reward_popup(sc)
    assert det is False
    assert score > 0.15
