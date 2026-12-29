"""Level limits of the building task: Main Hall 20, workshop and barracks 10 unless the user says otherwise."""
import os
import subprocess
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

import building_upgrade_task as bu
from aoz_desktop.core.task_registry import get_default_config, get_task_ui_schema
from aoz_desktop.core.task_ui_schema_adapter import ENUM_LOCALIZATION_VI, TaskUiSchemaAdapter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
R = bu.BuildingUpgradeResult
HALL, CAMP, SHOP, FARM = "building_main_hall", "building_camp", "building_workshop", "building_farm"


def picture(name):
    img = cv2.imread(os.path.join(HERE, "fixtures", "city_expansion", name))
    assert img is not None, name
    return img


class PhoneFarmAdapter:                      # the name switches the phone checks on
    target_width, norm_height = 400, 844

    def __init__(self):
        self.taps = []

    def click(self, x, y):
        self.taps.append((x, y))

    def press_esc(self, *a, **k):
        pass

    swipe = press_esc


def make(target=HALL, screen=None, **cfg):
    config = bu.BuildingUpgradeConfig(
        target_building=target, landmark_dir=os.path.join(ROOT, "screenshots", "building_upgrade"),
        zones_config_path=os.path.join(ROOT, "config", "building_zones.json"), **cfg)
    task = bu.BuildingUpgradeTask(PhoneFarmAdapter(), config, entry_recovery=SimpleNamespace(adapter=None), sleep_fn=lambda s: None)
    task.screen = screen
    task._capture_screen = lambda *a, **k: task.screen
    task._press_esc = lambda *a, **k: True
    return task


# -- values ----------------------------------------------------------------------------------------------------------

def test_defaults_also_for_old_configs_and_bad_values():
    assert bu.level_limits(bu.BuildingUpgradeConfig()) == {HALL: 20, SHOP: 10, CAMP: 10}
    odd = bu.BuildingUpgradeConfig(main_hall_max_level="25", workshop_max_level=0, camp_max_level=99)
    assert bu.level_limits(odd) == {HALL: 25, SHOP: 10, CAMP: bu.GAME_MAX_LEVEL}
    assert bu.level_limits(bu.BuildingUpgradeConfig(camp_max_level="abc", workshop_max_level=1))[CAMP] == 10
    assert bu.level_limits(bu.BuildingUpgradeConfig(workshop_max_level=1))[SHOP] == 1
    defaults = get_default_config("building_upgrade_task")
    assert [defaults[k] for k in ("main_hall_max_level", "workshop_max_level", "camp_max_level")] == [20, 10, 10]


def test_ui_shows_three_number_boxes_and_the_name_of_the_game():
    schema = get_task_ui_schema("building_upgrade_task")
    for key, (name, default, label) in bu.LEVEL_LIMITS.items():
        spec = schema[name]
        assert (spec["type"], spec["default"], spec["minimum"], spec["maximum"]) == ("integer", default, 1, bu.GAME_MAX_LEVEL)
        assert label in spec["title"]
        assert schema["target_building"]["enum_titles"][key] == ENUM_LOCALIZATION_VI["target_building"][key] == label
    fields = {d.key: d for d in TaskUiSchemaAdapter.adapt_schema("building_upgrade_task", schema)}
    assert (fields["camp_max_level"].max_value, fields["camp_max_level"].default_value) == (bu.GAME_MAX_LEVEL, 10)


# -- one panel -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, kind, level", [
    ("dev_up_gold.jpg", CAMP, 4), ("dev_up_free.jpg", CAMP, 1), ("up_days_note10.jpg", HALL, 17), ("up_forward.jpg", HALL, 6)])
def test_real_panels_stop_exactly_at_the_limit(name, kind, level):
    field = bu.LEVEL_LIMITS[kind][0]
    for expected in (kind, None):                        # looked for directly, reached by "Chuyen tiep"
        assert make(screen=picture(name), **{field: level + 1})._level_hold(picture(name), expected) is None
        assert make(screen=picture(name), **{field: level})._level_hold(picture(name), expected) is R.LEVEL_LIMIT_REACHED
        assert make(screen=picture(name), **{field: max(1, level - 1)})._level_hold(picture(name), expected) is R.LEVEL_LIMIT_REACHED


def test_other_buildings_are_free():
    tight = dict(main_hall_max_level=1, workshop_max_level=1, camp_max_level=1)
    for name in ("up_paid.jpg", "up_science.png"):       # wall Lv.4, academy Lv.5
        assert make(FARM, picture(name), **tight)._level_hold(picture(name), None) is None


def test_badly_read_garage_is_not_mistaken_for_a_capped_building(monkeypatch):
    class Text:
        def __init__(self, title): self.title = title
        def line_texts(self): return [(self.title, None)]
    task = make()
    for title, kind in (("Xtrdng xe", "building_garage"), ("Xtrdng co gidi", SHOP), ("Xtrdng c\u00f4ng ngh\u00ea", "building_factory"),
                        ("Doanh trai d\u00fcng si", CAMP), ("Ch\u00fc th\u00e5nh", HALL), ("11.0K 165.2K", None)):
        monkeypatch.setattr("screen_text.read_text", lambda *a, title=title, **k: Text(title))
        assert task._panel_kind(np.zeros((844, 400, 3), np.uint8)) == kind, title


def test_unreadable_level_is_never_pressed(monkeypatch):
    blank = np.zeros((844, 400, 3), np.uint8)
    monkeypatch.setattr(bu, "read_panel_level", lambda img: None)
    task = make(CAMP, blank)
    assert task._level_hold(blank, CAMP) is R.LEVEL_UNREADABLE
    assert "không đọc được cấp" in task._limit_note
    assert make(FARM, blank)._level_hold(blank, FARM) is None
    # A dependency without a readable name may be a capped one: only a level below every limit is safe.
    assert make(FARM, blank)._level_hold(blank, None) is R.LEVEL_UNREADABLE
    monkeypatch.setattr(bu, "read_panel_level", lambda img: 9)
    assert make(FARM, blank)._level_hold(blank, None) is None
    monkeypatch.setattr(bu, "read_panel_level", lambda img: 10)
    assert make(FARM, blank)._level_hold(blank, None) is R.LEVEL_UNREADABLE


def test_a_passing_glitter_is_waited_out(monkeypatch):
    levels = iter([None, 9])
    monkeypatch.setattr(bu, "read_panel_level", lambda img: next(levels))
    blank = np.zeros((844, 400, 3), np.uint8)
    assert make(CAMP, blank)._level_hold(blank, CAMP) is None


# -- dependencies ----------------------------------------------------------------------------------------------------

def test_target_at_its_limit_does_not_go_on_to_its_dependencies():
    task = make(HALL, picture("up_needs_training.png"), main_hall_max_level=8)
    assert task._resolve_dependencies() is R.LEVEL_LIMIT_REACHED
    assert task.adapter.taps == [] and task._dependency_depth == 0


def test_capped_building_is_not_upgraded_as_a_dependency():
    task = make(HALL, picture("up_needs_training.png"), camp_max_level=4)

    def forward(cancel_token=None):
        task.screen, task._last_dependency_key = picture("dev_up_gold.jpg"), "dep_hop_1"
        return R.SUCCESS
    task._open_forward_dependency_panel = forward
    assert task._resolve_dependencies() is R.LEVEL_LIMIT_REACHED
    assert len(task.adapter.taps) == 1                   # Chuyen tiep only
    assert "Doanh trại Dũng sĩ đã Lv.4" in task._limit_note and "Chủ thành đang cần" in task._limit_note


# -- the whole run ---------------------------------------------------------------------------------------------------

def run_over(monkeypatch, target, answers, depth=0):
    """run() with one tap answer per copy found in the first zone."""
    task = make(target, np.zeros((844, 400, 3), np.uint8), lowest_first=False)
    answers, tapped, pressed = list(answers), [], []
    monkeypatch.setattr(task, "_normalize_entry_state", lambda: (True, None, task.screen))
    monkeypatch.setattr(task, "_detect_queue_status", lambda *a, **k: ("IDLE", None, {}))
    monkeypatch.setattr(task, "_is_main_city_screen", lambda *a: True)
    monkeypatch.setattr(task, "reset_to_main_zone", lambda *a, **k: True)
    monkeypatch.setattr(task.navigator, "navigate_to_zone", lambda *a, **k: True)
    monkeypatch.setattr(task.navigator, "get_other_zones", lambda key: [])
    monkeypatch.setattr(task.navigator, "get_zones_for_building", lambda key: ["ZONE_00_MAIN"])
    monkeypatch.setattr(task, "_follow_camera", lambda *a: True)
    monkeypatch.setattr(task, "_clear_of_side_icons", lambda *a: True)
    copies = [bu.CandidateBuilding(target, .2 + .2 * i, .5, 0, 0, .9, "ZONE_00_MAIN", 0) for i in range(len(answers))]
    monkeypatch.setattr(task.scanner, "scan_current_view", lambda *a, **k: copies)

    def evaluate(cand, **kw):
        res = answers[len(tapped)]
        tapped.append(cand)
        task._limit_note, task._dependency_depth = "Xưởng cơ giới đã Lv.10", depth
        return res is R.SUCCESS, res

    def press():
        pressed.append(1)
        return R.INSUFFICIENT_RESOURCES                  # far enough: the panel would be pressed from here on
    monkeypatch.setattr(task, "_evaluate_candidate", evaluate)
    monkeypatch.setattr(task, "_handle_resource_guard", press)
    return task, task.run(), len(tapped), len(pressed)


def test_a_lower_copy_is_still_upgraded(monkeypatch):
    _, result, tapped, pressed = run_over(monkeypatch, SHOP, [R.LEVEL_LIMIT_REACHED, R.SUCCESS])
    assert (tapped, pressed, result) == (2, 1, R.INSUFFICIENT_RESOURCES)


def test_all_copies_at_the_limit_is_a_normal_end(monkeypatch):
    task, result, tapped, pressed = run_over(monkeypatch, SHOP, [R.LEVEL_LIMIT_REACHED] * 2)
    last = task.last_result()
    assert (result, tapped, pressed) == (R.LEVEL_LIMIT_REACHED, 2, 0)
    assert last.success and last.error_code is None and last.summary == "Xưởng cơ giới đã Lv.10"
    assert not [e for e in task.events if e.get("event") == "ERROR" or e.get("event_type") == "ERROR"]


@pytest.mark.parametrize("target, answers, depth, taps, expected", [
    (HALL, [R.LEVEL_LIMIT_REACHED, R.SUCCESS], 0, 1, R.LEVEL_LIMIT_REACHED),          # there is only one hall
    (SHOP, [R.LEVEL_LIMIT_REACHED, R.SUCCESS], 1, 1, R.LEVEL_LIMIT_REACHED),          # the camera left with the dependency
    (SHOP, [R.LEVEL_LIMIT_REACHED, R.LEVEL_UNREADABLE], 0, 2, R.LEVEL_UNREADABLE),
    (SHOP, [R.LEVEL_LIMIT_REACHED, R.BLOCKED_BY_CITY_HALL], 0, 2, R.BLOCKED_BY_CITY_HALL),
    (SHOP, [R.LEVEL_LIMIT_REACHED, R.TECHNICAL_FAILURE], 0, 2, R.LEVEL_LIMIT_REACHED)])
def test_how_the_run_ends(monkeypatch, target, answers, depth, taps, expected):
    task, result, tapped, pressed = run_over(monkeypatch, target, answers, depth)
    assert (result, tapped, pressed) == (expected, taps, 0)
    assert task.last_result().success is (expected is R.LEVEL_LIMIT_REACHED)


# -- neighbours ------------------------------------------------------------------------------------------------------

def test_filler_jobs_keep_their_own_rules():
    import side_upgrade
    side_task = side_upgrade._task_class()[0]
    assert side_task._resolve_dependencies is not bu.BuildingUpgradeTask._resolve_dependencies      # no limit check there
    assert side_task._evaluate_candidate is not bu.BuildingUpgradeTask._evaluate_candidate


def test_form_saves_only_allowed_levels():
    code = """
      global.window = {};
      const {TaskConfigRenderer: T} = require('./aoz_desktop/web/scripts/task_config_renderer.js');
      const box = v => ({value: v, max: '30', getAttribute: () => '10'});
      console.log(JSON.stringify(['', '0', '-3', '45', '12', '7.9'].map(v => T.levelLimitValue(box(v)))));
      const s = {resource_type: {}, max_level: {}, fleet_count: {}, use_preset: {}};
      console.log(T.formatSummary(s, {resource_type: 'oil', random_resource: true}).split('\\n')[0]);
      console.log(T.formatSummary(s, {resource_type: 'oil'}).split('\\n')[0]);
    """
    out = subprocess.run(["node", "-e", code], cwd=ROOT, capture_output=True, encoding="utf-8", timeout=30)
    assert out.stdout.splitlines() == ["[10,10,10,30,12,7]", "• Loại tài nguyên: Ngẫu nhiên", "• Loại tài nguyên: Dầu mỏ"], out.stderr
