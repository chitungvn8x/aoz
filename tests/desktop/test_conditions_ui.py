"""Run conditions, level range of a script, automatic monster level: registry, bridge and page."""
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from aoz_desktop.bridge import aoz_bridge
from aoz_desktop.core.models import ScriptTaskItem
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import (CONDITION_FIELDS, GAMEPLAY_TASK_KEYS, get_condition_schema, get_default_config,
                                            get_task_ui_schema, has_user_parameters)
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService

WEB = Path(__file__).resolve().parents[2] / "aoz_desktop" / "web" / "scripts"


def run_js(script):
    if not shutil.which("node"):
        pytest.skip("node missing")
    source = ("global.window=global;global.document={getElementById:()=>null,querySelectorAll:()=>[],"
              "addEventListener(){},readyState:'loading'};window.addEventListener=()=>{};\n"
              + "\n".join((WEB / name).read_text(encoding="utf-8") for name in ("task_config_renderer.js", "app.js"))
              + "\nwindow.AOZApp=window.AOZApp||AOZApp;\n" + (WEB / "wall_ui.js").read_text(encoding="utf-8")
              + "\nconst R=window.TaskConfigRenderer,app=window.AOZApp;const say=(x)=>process.stdout.write('@@'+JSON.stringify(x));\n" + script)
    out = subprocess.run(["node", "-"], input=source, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr[-1500:]
    return json.loads(out.stdout.split("@@")[1])


# ---- Registry -------------------------------------------------------------------------------------------------------
def test_every_task_of_the_user_has_the_conditions_and_none_is_set():
    for key in GAMEPLAY_TASK_KEYS:
        schema = json.loads(aoz_bridge.TaskBridge().getTaskSchema(key))
        assert [k for k in schema if k.startswith("cond_")] == list(CONDITION_FIELDS)
        assert all(schema[k]["default"] == 0 == schema[k]["minimum"] for k in CONDITION_FIELDS)
        assert not [k for k in get_default_config(key) if k.startswith("cond_")]
    assert get_condition_schema("switch_account_task") == {}
    assert has_user_parameters("city_harvest_task") is False        # still "runs by itself"


def test_the_conditions_are_the_ones_the_engine_knows():
    conditions = pytest.importorskip("aoz_desktop.runtime.run_conditions")
    assert set(conditions.COND_KEYS) == set(CONDITION_FIELDS)


def test_new_fields_and_their_defaults():
    monster, army = get_task_ui_schema("monster_task"), get_task_ui_schema("army_task")
    assert monster["auto_level"]["default"] is False and monster["configured_level"]["hidden_if"] == ["auto_level", True]
    assert get_default_config("monster_task")["auto_level"] is False
    assert army["target_level"]["enum"][0] == 0 and army["target_level"]["enum_titles"][0] == "Cao nhất đang mở"
    assert army["auto_level_4"]["title"].startswith("Tự lên lính")
    assert get_default_config("army_task")["target_level"] == 1
    assert get_default_config("city_development_task")["harvest_bubbles"] is True


# ---- Page -----------------------------------------------------------------------------------------------------------
def test_summary_line():
    got = run_js("""say([{cond_from_level:8,cond_max_runs:2,cond_min_hours:6},{cond_from_level:1,cond_to_level:12},
      {cond_to_level:12},{cond_min_hours:4,cond_rest_hours:3},{cond_from_level:0,x:1},{}].map(v=>R.conditionSummary(v)))""")
    assert got == ["Từ cấp 8 · 2 lượt/ngày · cách 6 giờ", "Cấp 1 đến 12", "Đến cấp 12",
                   "Cách 4 giờ · hỏng 3 lần nghỉ 3 giờ", "", ""]


def test_summary_of_a_task_leaves_out_what_does_not_apply():
    schema = json.dumps(json.loads(aoz_bridge.TaskBridge().getTaskSchema("monster_task")))
    on, off = run_js(f"const s={schema};say([true,false].map(a=>R.formatSummary(s,{{auto_level:a,configured_level:9,cond_from_level:8}})))")
    assert "Cấp độ quái mục tiêu" not in on and "Cấp độ quái mục tiêu: 9" in off
    assert on.endswith("• Điều kiện: Từ cấp 8") and "Hỏng 3 lần" not in on


def test_highest_open_troop_level_survives_the_form():
    got = run_js("say([{target_level:0},{},{soldier_level:3},{target_level:'0',troop_level:4}].map(c=>R.normalizeArmyConfig(c).target_level))")
    assert got == [0, 1, 3, 0]


def test_empty_condition_is_saved_as_none():
    assert run_js("say([['',40],['7',40],['99',40],['-2',40],['x',40]].map(([value,max])=>R.conditionValue({value,max})))") == [0, 7, 40, 0, 0]


def test_monster_goes_first_only_when_the_script_says_so():
    got = run_js("""const keys=(first)=>{const t=['army_task','monster_task','gather_task','quest_task'].map(task_key=>({task_key}));
        app.selectedScript={monster_first:first,tasks:t};app.pinMonsterAndGather(t);return [t.map(x=>x.task_key[0]).join(''),t.map((x,i)=>app.isPinnedTask(t,i))]};
      say([keys(undefined),keys(false)])""")
    assert got == [["maqg", [True, False, False, True]], ["amqg", [False, False, False, True]]]


def test_card_tells_the_stage_the_wait_and_what_was_left_out():
    html, note, plain = run_js("""const a={id:'1',name:'Thử',stage:'Mẫu đầu, thành phố cấp 9',script_names:['Đầu','Sau'],
        waits:[{script:'Sau',reason:'Chờ cấp 13, hiện <9>'}],skipped:[{task_key:'x',name:'Diệt quái',reason:'Đã đủ 2/2 lượt hôm nay'}]};
      const p={id:'p',profile_name:'Farm_Phone_01',online:true,state:'idle',accounts:[a]};
      const held={...a,waits:[...a.waits,{script:'Đầu',reason:'Chờ đọc được cấp thành phố'}]};
      say([app.laneHtml(p),app.accountNote(p,held),app.laneHtml({...p,accounts:[{id:'1',name:'Thử'}]})])""")
    assert "Mẫu đầu, thành phố cấp 9" in html and "Sau: Chờ cấp 13, hiện &lt;9&gt;" in html and "Đã đủ 2/2 lượt hôm nay" in html
    assert note == "Chờ cấp 13, hiện <9>"
    assert "Bỏ qua" not in plain and "undefined" not in plain


# ---- Bridge ---------------------------------------------------------------------------------------------------------
@pytest.fixture
def farm(tmp_path):
    service = ProfileService(EncryptedLocalStorage(storage_path=str(tmp_path / "s.enc")))
    scripts = ScriptService(service.storage)
    phone = service.create_profile(name="P1", device_type="PHONE", device_id="d1")
    account = service.add_farm_account(phone.id, "A", "a@x", "pw")
    made = [scripts.create_script(n, tasks=[ScriptTaskItem(task_key="monster_task")]) for n in ("Đầu", "Sau")]
    bridge = aoz_bridge.ProfileBridge(service, scripts)
    for s in made:
        assert json.loads(bridge.assignProfileScript(phone.id, s.id))["success"]
        scripts.set_profile_script_toggle(phone.id, s.id, True)
    return SimpleNamespace(service=service, scripts=scripts, bridge=bridge, phone=phone.id, account=account.id,
                           early=made[0].id, late=made[1].id)


def test_level_range_and_monster_place_are_saved_with_the_script(farm):
    bridge = aoz_bridge.ScriptBridge(farm.scripts)
    script = json.loads(bridge.getScript(farm.early))
    assert (script["level_from"], script["level_to"], script["monster_first"]) == (0, 0, True)
    assert json.loads(bridge.saveScript(json.dumps({**script, "level_from": 1, "level_to": 99, "monster_first": False})))["success"]
    script = json.loads(bridge.getScript(farm.early))
    assert (script["level_from"], script["level_to"], script["monster_first"]) == (1, 40, False)
    old_page = {k: v for k, v in script.items() if k not in ("level_from", "level_to", "monster_first")}
    bridge.saveScript(json.dumps(old_page))
    assert json.loads(bridge.getScripts())[[s["id"] for s in json.loads(bridge.getScripts())].index(farm.early)]["level_to"] == 40


@pytest.mark.parametrize("tier", ["script", "phone", "account"])
def test_a_condition_can_be_set_at_each_place_and_the_nearest_one_wins(farm, tier):
    script = json.loads(aoz_bridge.ScriptBridge(farm.scripts).getScript(farm.early))
    script["tasks"][0]["config"]["cond_max_runs"] = 2
    aoz_bridge.ScriptBridge(farm.scripts).saveScript(json.dumps(script))
    if tier != "script":
        farm.bridge.setProfileTaskOverride(farm.phone, farm.early, "monster_task", True, '{"cond_max_runs": 3}')
    if tier == "account":
        farm.bridge.setAccountTaskOverride(farm.account, farm.early, "monster_task", True, '{"cond_max_runs": 0}')
    shown = json.loads(farm.bridge.getAccountEffectiveScripts(farm.phone, farm.account))["scripts"][0]["tasks"][0]
    assert shown["config"]["cond_max_runs"] == {"script": 2, "phone": 3, "account": 0}[tier]
    assert shown["badge_source"] == {"script": "Kế thừa Kịch bản", "phone": "Kế thừa Profile", "account": "Tùy chỉnh"}[tier]


def test_reasons_reach_the_dashboard_and_the_account_page(farm, monkeypatch):
    monkeypatch.setattr(farm.service, "stage_view", lambda a: {"stage": "STEADY", "level": 15, "text": "Mẫu sau"}, raising=False)
    monkeypatch.setattr(farm.service, "script_wait_reason", lambda p, a, s: "Chỉ chạy đến cấp 12" if s == farm.early else None, raising=False)
    monkeypatch.setattr(aoz_bridge, "monster_note", lambda *_: "Đang đánh Lv.17 với 2 xe")
    runner = SimpleNamespace(_current_account_id=farm.account, _run_account_id=None, script_history=[], task_history=[
        {"task_key": "monster_task", "task_name": "Diệt quái", "status": "SKIPPED", "reason": "Đã đủ 2/2 lượt hôm nay", "timestamp": 5}])
    engine = SimpleNamespace(_runners={farm.phone: runner}, is_armed=lambda _: False)
    account = aoz_bridge.build_dashboard_data(farm.service, farm.scripts, engine)["rows"][0]["accounts"][0]
    assert (account["stage"], account["script"], account["script_names"]) == ("Mẫu sau", "Sau", ["Sau", "Đầu"])
    assert account["waits"] == [{"script": "Đầu", "reason": "Chỉ chạy đến cấp 12"}]
    assert account["skipped"][0]["reason"] == "Đã đủ 2/2 lượt hôm nay"
    farm.bridge.engine = engine
    early, late = json.loads(farm.bridge.getAccountEffectiveScripts(farm.phone, farm.account))["scripts"]
    assert (early["wait_reason"], late["wait_reason"]) == ("Chỉ chạy đến cấp 12", "")
    assert early["tasks"][0]["skip_reason"] == "Đã đủ 2/2 lượt hôm nay"
    assert early["tasks"][0]["monster_note"] == "Đang đánh Lv.17 với 2 xe"


def test_a_question_the_services_do_not_know_or_fail_at_hides_nothing(farm, monkeypatch):
    def broken(*_):
        raise RuntimeError("x")
    monkeypatch.setattr(farm.service, "stage_view", broken, raising=False)
    monkeypatch.setattr(farm.service, "script_wait_reason", None, raising=False)
    account = aoz_bridge.build_dashboard_data(farm.service, farm.scripts, None)["rows"][0]["accounts"][0]
    assert (account["stage"], account["waits"], account["skipped"], account["script"]) == ("", [], [], "Đầu")


def test_skipped_steps_belong_to_the_newest_turn_of_their_account():
    def step(at, reason, status="SKIPPED"):
        return {"task_key": f"t{at}", "task_name": "T", "status": status, "reason": reason, "timestamp": at}
    runner = SimpleNamespace(_run_account_id="c", script_history=[{"account_id": x, "timestamp": t} for x, t in (("a", 10), ("b", 20), ("a", 30))],
                             task_history=[step(1, "cũ"), step(15, "Bỏ qua: chờ"), step(22, "Task disabled by effective configuration"),
                                           step(23, "mới"), step(24, "xong", "COMPLETED"), step(31, "đang")])
    got = {k: [x["reason"] for x in v] for k, v in aoz_bridge.skipped_steps(runner).items()}
    assert got == {"a": ["mới"], "b": ["chờ"], "c": ["đang"]}
    assert aoz_bridge.skipped_steps(None) == {}
