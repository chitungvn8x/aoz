"""The "wall of phones" look: order, state, card content, search, saved look, small screens, light theme."""
import importlib.util
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "aoz_desktop" / "web"
ROWS = [
    {"id": "a", "profile_name": "Farm_Phone_01", "online": True, "state": "waiting", "armed": True, "next": 9e15},
    {"id": "b", "profile_name": "Farm_Phone_02", "online": True, "state": "idle", "has_script": True, "queue_count": 1},
    {"id": "c", "profile_name": "Farm_Phone_03", "online": False, "state": "offline", "is_blocked": True,
     "blocked_reason": "[ERR_X] Mất kết nối <b>"},
    {"id": "d", "profile_name": "Farm_Phone_10", "online": True, "state": "waiting", "armed": False,
     "has_script": True, "queue_count": 1},
    {"id": "e", "profile_name": "Farm_05", "type": "LDPLAYER", "online": True, "state": "stopping"},
    {"id": "f", "profile_name": "Farm_Phone_06", "online": False, "state": "offline",
     "accounts": [{"id": "1", "name": "Chanh Dây", "city_level": 12}, {"id": "2", "name": "Đào"}]},
    {"id": "g", "profile_name": "Farm_Phone_07", "online": True, "state": "idle", "enabled": False,
     "has_script": True, "queue_count": 1},
]


def run_js(script):
    if not shutil.which("node"):
        pytest.skip("node missing")
    source = ("global.window=global;global.document={getElementById:()=>null,querySelectorAll:()=>[],"
              "addEventListener(){},readyState:'loading'};window.addEventListener=()=>{};\n"
              + (WEB / "scripts" / "app.js").read_text(encoding="utf-8")
              + "\nwindow.AOZApp=window.AOZApp||AOZApp;\n"
              + (WEB / "scripts" / "wall_ui.js").read_text(encoding="utf-8")
              + "\nconst app=window.AOZApp;const rows=" + json.dumps(ROWS) + ";\n"
              + "const say=(x)=>process.stdout.write('@@'+JSON.stringify(x));\n" + script)
    out = subprocess.run(["node", "-"], input=source, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr[-1500:]
    return json.loads(out.stdout.split("@@")[1])


def test_blocked_first_in_the_short_layouts_only():
    got = run_js("say(['goc','gon','dong'].map(l=>app.sortedForCards(rows,l).map(r=>r.id).join('')))")
    assert got == ["abcfgde", "cabfgde", "cabfgde"]


def test_order_is_held_while_the_user_is_on_the_cards():
    assert run_js("""
      const ids=()=>app.sortedForCards(rows,'gon').map(r=>r.id).join('');
      const first=ids(); rows[1].state='blocked'; app._touchedAt=Date.now(); const held=ids();
      app._touchedAt=0; say([first,held,ids()])""") == ["cabfgde", "cabfgde", "bcafgde"]


def test_main_action_of_each_state():
    got = run_js("say(Object.fromEntries(rows.map(r=>[r.id,app.cardMainAction(r)])))")
    assert {k: (v[0], v[4]) for k, v in got.items()} == {
        "a": ("stop", False), "b": ("run", False), "c": ("unlock", False), "d": ("run", False),
        "e": ("stop", True), "f": ("run", True), "g": ("run", True)}


@pytest.mark.parametrize("render", ["laneHtml", "getCompactCardHtml", "lineHtml"])
def test_every_layout_shows_the_reason_and_escapes_it(render):
    html = run_js(f"say(app.{render}(rows[2]))")
    assert "Mất kết nối &lt;b&gt;" in html and "<b>&quot;" not in html
    assert "ERR_X" not in html and 'data-act="unlock"' in html


def test_names_and_levels():
    names, pick = run_js("say([rows.map(r=>app.shortName(r)),app.accountPick(rows[5])])")
    assert names == ["Phone 1", "Phone 2", "Phone 3", "Phone 10", "LDPlayer 5", "Phone 6", "Phone 7"]
    assert ">12<" in pick and ">Chanh Dây<" in pick and "1/2" in pick
    assert "Đào" not in pick                    # the other accounts are behind the drop-down


@pytest.mark.parametrize("render", ["laneHtml", "getCompactCardHtml", "lineHtml"])
def test_every_layout_has_the_account_list_and_the_resources(render):
    html = run_js(f"say(app.{render}(rows[5]))")
    assert html.count('data-act="pick"') == 1 and html.count("images/res_") == 4


def test_a_line_starts_with_the_phone_then_the_account_and_has_the_resources_after_the_script():
    html = run_js("say(app.lineHtml(rows[5]))")
    order = [html.index(x) for x in (">Phone 6<", 'data-act="pick"', 'class="wst', "Chưa gán kịch bản", "images/res_food")]
    assert order == sorted(order)


def test_big_clock_of_each_state():
    got = run_js("""
      const H=Date.now(); const run={...rows[1],state:'running',start:H-3725000};
      say([app.clockOf({...rows[0],next:H+4000000,next_account_id:'1',accounts:[{id:'1',name:'Lime'}]}),app.clockOf(run),app.clockOf(rows[2]),app.clockOf(rows[1])])""")
    waiting, running, blocked, idle = got
    assert waiting[1][:2] == ["01", "06"] and waiting[2].startswith("Lime lúc ")
    assert running[1][:2] == ["01", "02"] and running[2].startswith("Bắt đầu lúc ")
    assert blocked[1] is None and "xử lý" in blocked[2]
    assert idle[1] is None and "Chạy ngay" in idle[2]


def test_a_card_never_shows_start_and_stop_together():
    """A waiting phone is started already: "Dừng" is its button, starting a city at once is in the menu."""
    lane, off, others = run_js("""
      const p={...rows[0],accounts:[{id:'1',name:'Lime',has_script:true},{id:'2',name:'Pear',is_active:false}]};
      const cards=[...rows,p].flatMap(r=>[app.laneHtml(r),app.getCompactCardHtml(r),app.lineHtml(r)]);
      const now=app.startNow(p); app.viewedAccounts.a={id:'2',key:'rest'};
      say([cards, [now,app.startNow(p)], rows.slice(1).map(r=>app.startNow(r))])""")
    assert not [c for c in lane if 'data-act="run"' in c and 'data-act="stop"' in c]
    assert 'data-act="stop"' in lane[-1]
    assert "Lime" in off[0][0] and off[0][1] == ""
    assert off[1][1] == "Tài khoản đang tắt"
    assert others == [None] * 6


def test_start_button_waits_for_the_answer():
    got = run_js("""app._starting={b:Date.now()}; const asked=app.cardMainAction(rows[1]);
      app._starting={b:Date.now()-20000}; say([asked,app.cardMainAction(rows[1])])""")
    assert got[0][3:] == ["Đang mở…", True] and got[1][3:] == ["Chạy ngay", False]


def test_farms_sorted_by_one_resource_unknown_last_both_ways():
    got = run_js("""
      const acc=(n,steel,more={})=>({id:n,name:n,resources:{steel,...more}});
      app.dashboardData={rows:[{...rows[0],accounts:[acc('A',5),acc('B',null)]},{...rows[1],accounts:[acc('C',90),acc('D',7,{field_status:{steel:'NOT_UNLOCKED'}})]}]};
      const names=()=>app.sortedFarms().map(([,a])=>a.name).join('');
      app._farmSort={by:'steel',down:true}; const down=names(); app._farmSort.down=false;
      say([down,names(),app.farmRowHtml(rows[0],acc('A',5))])""")
    assert got[:2] == ["CABD", "ACBD"]
    assert "disabled" in got[2] and "Di tản binh sĩ" in got[2]


def test_every_farm_in_view_has_its_own_picture():
    got = run_js("""
      app.dashboardData={rows:[0,1,2,3,4,5].map(i=>({id:'p'+i,accounts:['a','b','c'].map(k=>({id:k+i,name:k}))}))};
      say(app.dashboardData.rows.flatMap(p=>p.accounts.map(a=>app.sceneOf(p,a))))""")
    assert len(set(got)) == 18
    assert all((WEB / "images" / "scenes" / f"{n}.jpg").exists() for n in got)


def test_coordinates_are_shown_or_asked_for():
    typed, scanned, none = run_js("""const c=(a)=>app.coordsHtml(rows[0],{id:'1',name:'Lime',...a});
      say([c({coord_x:'512',coord_y:'748'}),c({coord_x:'1',coord_y:'2',coord_seen_at:1798529102}),c({})])""")
    assert "512 : 748" in typed and "bản đồ" not in typed
    assert "bản đồ đã quét" in scanned
    assert "Chưa có tọa độ" in none


def test_old_resource_numbers_get_a_warning():
    fresh, old, never = run_js("""
      const note=(at)=>app.noteHtml(rows[0],{id:'1',resources:{metadata:{scanned_at:at}}});
      say([note(Date.now()/1000-3600), note(Date.now()/1000-7*3600), note(null)])""")
    assert "wold" not in fresh and "Đọc " in fresh
    assert "wold" in old and "7 giờ trước" in old
    assert "Chưa đọc" in never


def test_error_count_is_what_needs_the_user():
    assert run_js("say(rows.filter(r=>app.hasError(r)).map(r=>r.id))") == ["c", "f"]


def test_account_row_is_about_the_set_up_only():
    html = run_js("""
      const a={id:'x',name:'<Lime>',username:'lime@x',city_level:17,is_active:true,script_names:['Hằng ngày','Mẫu 3'],
        resources:{food:5000000},next_run_at:9e9,credentialConfigured:false};
      say(app.accountRowHtml(rows[1],a))""")
    for part in ("&lt;Lime&gt;", ">17<", "lime@x", "Hằng ngày", "+1", "Thiếu mật khẩu", 'role="switch"',
                 'data-act="acc-edit"', 'data-act="acc-script"', 'data-act="acc-delete"', 'data-act="acc-pick"'):
        assert part in html
    for part in ("images/res_", ">5M", "Lượt", 'data-act="acc-run"'):      # those belong to the dashboard
        assert part not in html


def test_search_ignores_accents_and_sees_every_account_and_error():
    def hit(text):
        return run_js(f"say(rows.filter(r=>app.rowSearchText(r).includes(app.foldText({json.dumps(text)}))).map(r=>r.id))")
    assert hit("dao") == ["f"]
    assert hit("mat ket noi") == ["c"]
    assert hit("PHONE 10") == ["d"]


@pytest.fixture
def service(tmp_path):
    from aoz_desktop.core.storage import EncryptedLocalStorage
    from aoz_desktop.services.profile_service import ProfileService
    return ProfileService(EncryptedLocalStorage(storage_path=str(tmp_path / "s.enc")))


class Scheduler:
    def __init__(self):
        self.items = []

    def has_queued_item(self, *key):
        return key in self.items

    def remove_queued_item(self, *key):
        self.items = [k for k in self.items if k != key]

    def schedule_script(self, profile, account, script, *_):
        self.items.append((profile, account, script))


@pytest.fixture
def phone(service):
    from aoz_desktop.bridge.aoz_bridge import ProfileBridge
    from aoz_desktop.core.models import ScriptTaskItem
    from aoz_desktop.services.script_service import ScriptService
    scripts = ScriptService(service.storage)
    profile = service.create_profile(name="P1", device_type="PHONE", device_id="d1")
    made = [scripts.create_script(name, tasks=[ScriptTaskItem(task_key="gather_task")]) for name in ("Một", "Hai")]
    accounts = [service.add_farm_account(profile.id, n, n + "@x", "pw") for n in ("A", "B", "C")]
    engine = SimpleNamespace(scheduler=Scheduler(), armed=True)
    engine.is_armed = lambda _: engine.armed
    bridge = ProfileBridge(service, scripts, engine=engine)
    for s in made:
        assert json.loads(bridge.assignProfileScript(profile.id, s.id))["success"]
        scripts.set_profile_script_toggle(profile.id, s.id, True)
    return SimpleNamespace(bridge=bridge, service=service, scripts=scripts, engine=engine, id=profile.id,
                           one=made[0].id, two=made[1].id, a=accounts[0].id, b=accounts[1].id, c=accounts[2].id)


def test_switching_accounts_off_empties_their_queue_and_on_fills_it(phone):
    phone.engine.scheduler.items = [(phone.id, x, phone.one) for x in (phone.a, phone.b, phone.c)]
    got = json.loads(phone.bridge.setAccountsActive(json.dumps([phone.a, phone.b]), False))
    assert got == {"success": True, "result": 2}
    assert [a.is_active for a in phone.service.list_accounts_for_profile(phone.id)] == [False, False, True]
    assert phone.engine.scheduler.items == [(phone.id, phone.c, phone.one)]
    assert json.loads(phone.bridge.setAccountsActive(json.dumps([phone.a]), True))["success"]
    assert [k for k in phone.engine.scheduler.items if k[1] == phone.a] == []       # no automatic schedule yet
    phone.bridge.setProfileAutoScheduleToggle(phone.id, phone.two, True)
    phone.bridge.setAccountsActive(json.dumps([phone.a]), True)
    assert [k[2] for k in phone.engine.scheduler.items if k[1] == phone.a] == [phone.two]


def test_a_phone_at_rest_is_not_woken_by_the_switch(phone):
    phone.engine.armed = False
    phone.bridge.setAccountsActive(json.dumps([phone.a]), True)
    assert phone.engine.scheduler.items == []


def test_one_script_for_several_accounts(phone):
    from aoz_desktop.bridge.account_bulk import configured_scripts
    names = lambda x: [s.name for s in configured_scripts(phone.service, phone.scripts, phone.service.storage.get_account(x))]
    assert json.loads(phone.bridge.assignScriptToAccounts(json.dumps([phone.a, phone.b]), phone.two, True))["success"]
    assert (names(phone.a), names(phone.b), names(phone.c)) == (["Hai"], ["Hai"], ["Một", "Hai"])
    assert json.loads(phone.bridge.assignScriptToAccounts(json.dumps([phone.a]), phone.one, False))["success"]
    assert names(phone.a) == ["Một", "Hai"]
    assert not json.loads(phone.bridge.assignScriptToAccounts(json.dumps([phone.a]), "nothing", False))["success"]
    assert not json.loads(phone.bridge.setAccountsActive('["gone"]', False))["success"]


def state_of(phone, account, script):
    plan = phone.scripts.resolve_effective_schedule(profile_id=phone.id, account_id=account, script_id=script)
    return phone.scripts.is_script_assigned_enabled(phone.id, account, script), plan["auto_schedule_enabled"]


@pytest.fixture
def new_script(phone):
    from aoz_desktop.core.models import ScriptTaskItem
    made = phone.scripts.create_script("Mới", tasks=[ScriptTaskItem(task_key="gather_task")])
    assert json.loads(phone.bridge.assignProfileScript(phone.id, made.id))["success"]
    return made.id


def test_a_script_added_to_a_phone_is_off_with_its_schedule(phone, new_script):
    assert [state_of(phone, x, new_script) for x in (phone.a, phone.b)] == [(False, False)] * 2
    shown = json.loads(phone.bridge.getProfile(phone.id))["profile_scripts"][-1]
    assert (shown["enabled"], shown["auto_schedule_enabled"], shown["on_accounts"]) == (False, False, 0)


def test_one_press_on_an_account_opens_script_and_schedule_there_only(phone, new_script):
    assert json.loads(phone.bridge.setAccountScriptToggle(phone.a, new_script, True))["success"]
    assert [state_of(phone, x, new_script)[0] for x in (phone.a, phone.b, phone.c)] == [True, False, False]
    assert state_of(phone, phone.a, new_script) == (True, True)
    assert (phone.id, phone.a, new_script) in phone.engine.scheduler.items             # the phone is working: from now on
    assert json.loads(phone.bridge.getProfile(phone.id))["profile_scripts"][-1]["on_accounts"] == 1
    assert json.loads(phone.bridge.setAccountScriptToggle(phone.b, new_script, True))["success"]
    assert [state_of(phone, x, new_script)[0] for x in (phone.a, phone.b, phone.c)] == [True, True, False]
    phone.bridge.setAccountScriptToggle(phone.a, new_script, False)
    assert state_of(phone, phone.a, new_script) == (False, False)
    assert (phone.id, phone.a, new_script) not in phone.engine.scheduler.items


def test_opening_the_schedule_of_one_account_does_not_open_it_for_the_others(phone):
    phone.bridge.setProfileAutoScheduleToggle(phone.id, phone.one, False)              # script on, schedule off for the phone
    phone.bridge.setAccountScriptToggle(phone.a, phone.one, False)
    phone.bridge.setAccountScriptToggle(phone.a, phone.one, True)
    assert [state_of(phone, x, phone.one) for x in (phone.a, phone.b, phone.c)] == [(True, True), (True, False), (True, False)]


def test_the_switch_of_the_phone_carries_the_schedule(phone, new_script):
    phone.bridge.setProfileScriptToggle(phone.id, new_script, True)
    assert [state_of(phone, x, new_script) for x in (phone.a, phone.b, phone.c)] == [(True, True)] * 3
    assert len([k for k in phone.engine.scheduler.items if k[2] == new_script]) == 3
    phone.bridge.setProfileScriptToggle(phone.id, new_script, False)
    assert [state_of(phone, x, new_script) for x in (phone.a, phone.b, phone.c)] == [(False, False)] * 3
    assert not [k for k in phone.engine.scheduler.items if k[2] == new_script]


def test_a_new_script_can_be_given_to_several_accounts_at_once(phone, new_script):
    assert json.loads(phone.bridge.assignScriptToAccounts(json.dumps([phone.a, phone.b]), new_script, False))["success"]
    assert [state_of(phone, x, new_script)[0] for x in (phone.a, phone.b, phone.c)] == [True, True, False]
    assert state_of(phone, phone.b, new_script) == (True, True)


def test_row_carries_the_reason_only_while_blocked(service):
    from aoz_desktop.bridge.aoz_bridge import build_dashboard_data
    from aoz_desktop.runtime.engine import clear_profile_blocked_reason, set_profile_blocked_reason
    profile = service.create_profile(name="P1", device_type="PHONE", device_id="d1")
    set_profile_blocked_reason(profile.id, "Game tắt 2 lần")
    try:
        row = build_dashboard_data(service, None, None)["rows"][0]
        assert (row["is_blocked"], row["blocked_reason"], row["enabled"]) == (False, None, True)
        service.get_profile(profile.id).status = "BLOCKED"
        row = build_dashboard_data(service, None, None)["rows"][0]
        assert (row["is_blocked"], row["blocked_reason"]) == (True, "Game tắt 2 lần")
    finally:
        clear_profile_blocked_reason(profile.id)


def test_look_is_remembered_and_checked(service, tmp_path):
    from aoz_desktop.bridge.aoz_bridge import DashboardBridge
    from aoz_desktop.bridge.wall_data import LookSettings
    from aoz_desktop.core.storage import EncryptedLocalStorage
    bridge = DashboardBridge(service)
    first = json.loads(bridge.getWallSettings())
    assert (first["theme"], first["layout"], first["looks"]) == ("dark", "goc", {})
    assert first["version"]["news"]
    for key, value in [("theme", "light"), ("layout", "gon"), ("layout", "nonsense"), ("other", "light")]:
        bridge.chooseWallSetting(key, value)
    bridge.setDeviceLook("p1", '{"dv": "s8", "co": "red", "evil": "x"}')
    bridge.setDeviceLook("p2", "not json")
    again = LookSettings(EncryptedLocalStorage(storage_path=str(tmp_path / "s.enc"))).read()
    assert again == {"theme": "light", "layout": "gon", "looks": {"p1": {"dv": "s8", "co": "red"}}}


def test_small_screens_only_send_what_is_new_and_never_ask_the_phone():
    from aoz_desktop.bridge.wall_data import THUMB_WIDTH, ScreenThumbs

    class Adapter:                      # any call that is not the kept picture fails the test
        _last_raw_screenshot = np.tile(np.arange(1080, dtype=np.uint16)[None, :, None] % 256, (2280, 1, 3)).astype(np.uint8)

    class Stopping:
        @property
        def _last_raw_screenshot(self):
            raise RuntimeError("stopping")

    runners = {"a": SimpleNamespace(_device_adapter=Adapter()), "b": SimpleNamespace(_device_adapter=None),
               "c": SimpleNamespace(_device_adapter=Stopping())}
    thumbs = ScreenThumbs(lambda: runners)
    got = thumbs.newer_than(0)
    assert list(got["screens"]) == ["a"] and got["screens"]["a"].startswith("data:image/jpeg;base64,")
    assert THUMB_WIDTH < 1080
    assert thumbs.newer_than(got["number"])["screens"] == {}
    assert list(thumbs.newer_than(0)["screens"]) == ["a"]


def test_each_farm_keeps_its_picture_after_a_restart(tmp_path):
    from aoz_desktop.bridge.wall_data import ScreenThumbs
    picture = np.tile(np.arange(540, dtype=np.uint16)[None, :, None] % 256, (1110, 1, 3)).astype(np.uint8)
    runner = SimpleNamespace(_device_adapter=SimpleNamespace(_last_raw_screenshot=picture), _current_account_id="acc-1")
    assert list(ScreenThumbs(lambda: {"p_1": runner}, tmp_path / "screens").newer_than(0)["screens"]) == ["p_1/acc-1"]
    again = ScreenThumbs(lambda: {}, tmp_path / "screens").newer_than(0)["screens"]
    assert list(again) == ["p_1/acc-1"] and again["p_1/acc-1"].startswith("data:image/jpeg;base64,")
    black = SimpleNamespace(_device_adapter=SimpleNamespace(_last_raw_screenshot=picture * 0), _current_account_id="acc-2")
    assert ScreenThumbs(lambda: {"p_1": black}).newer_than(0)["screens"] == {}


def test_coordinates_from_the_scanned_map(tmp_path):
    import sqlite3
    from aoz_desktop.bridge.wall_data import CityMap
    db = sqlite3.connect(tmp_path / "city_map.db")
    db.execute("CREATE TABLE cities(name TEXT, x REAL, y REAL, last_seen REAL)")
    db.executemany("INSERT INTO cities VALUES(?,?,?,?)", [("Lime", 512.2, 748, 5), ("Pear", 1, 1, 5), ("pear", 2, 2, 5), (None, 3, 3, 5)])
    db.commit()
    db.close()
    accounts = [{"name": "lime"}, {"name": "Pear"}, {"name": "Lime", "coord_x": "9", "coord_y": "8"}]
    CityMap(tmp_path / "city_map.db").fill({"rows": [{"accounts": accounts, "account": None}]})
    assert (accounts[0]["coord_x"], accounts[0]["coord_y"], accounts[0]["coord_seen_at"]) == ("512", "748", 5)
    assert "coord_x" not in accounts[1]                 # two cities of this name
    assert accounts[2]["coord_x"] == "9"                # typed in by the user
    assert CityMap(tmp_path / "none.db").fill({"rows": []}) == {"rows": []}


def test_only_two_numbers_are_coordinates(tmp_path):
    from aoz_desktop.bridge.aoz_bridge import DashboardBridge
    from aoz_desktop.core.storage import EncryptedLocalStorage
    from aoz_desktop.services.profile_service import ProfileService
    service = ProfileService(EncryptedLocalStorage(storage_path=str(tmp_path / "s.enc")))
    profile = service.create_profile("Farm_Phone_01", "PHONE", "abc123")
    account = service.add_farm_account(profile.id, "Lime", "lime@example.com", "x")
    bridge = DashboardBridge(service)
    save = lambda x, y: json.loads(bridge.setCityCoords(account.id, x, y))["success"]
    assert not save("12", "") and not save("a", "5") and save(" 512 ", "748")
    assert service.storage.get_account(account.id).coord_x == "512"
    assert save("", "") and not service.storage.get_account(account.id).coord_x


def test_address_and_proxy_of_a_phone():
    from aoz_desktop.services.phone_network import PhoneNetwork, parse
    wifi = "1: lo    inet 127.0.0.1/8 scope host lo\n9: rmnet0    inet 10.1.1.1/8 x\n16: wlan0    inet 192.168.1.8/24 brd x\n#proxy\n"
    assert parse(wifi + "null\n") == ("192.168.1.8", "")
    assert parse(wifi + ":0\n") == ("192.168.1.8", "")
    assert parse(wifi + "10.0.0.5:8080\n")[1] == "10.0.0.5:8080"
    assert parse(wifi + "null\nHttpProxy: [10.0.0.6] 3128\n")[1] == "10.0.0.6:3128"

    class Broken(PhoneNetwork):
        def read(self, serial):
            raise OSError("adb")
    network = Broken(None)
    network.get("s")
    for _ in range(200):
        if "s" not in network._busy:
            break
        __import__("time").sleep(.01)
    assert network.get("s") == {"reading": False}       # asked again only after a minute


def test_light_css_is_up_to_date():
    spec = importlib.util.spec_from_file_location("make_light_css", WEB / "make_light_css.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert (WEB / "styles" / "light.css").read_text(encoding="utf-8") == module.build(), \
        "run: python aoz_desktop/web/make_light_css.py"


def test_news_has_no_empty_entry():
    news = json.loads((WEB / "co_gi_moi.json").read_text(encoding="utf-8"))
    assert news and all(entry["date"] and entry["items"] for entry in news)


def test_signals_that_come_together_share_one_refresh():
    assert run_js("""
      let asked=0; app.bridges={dashboard_bridge:{getDashboardData:()=>{asked++;}}}; app.loadScreens=()=>{};
      app.refreshDashboard(false); app.refreshDashboard(false); app.refreshDashboard(false);
      const now=asked; app.refreshDashboard(true); const byHand=asked;
      app.refreshDashboard(false);
      setTimeout(()=>say([now,byHand,asked]),700)""") == [1, 2, 3]


def test_task_state_is_worked_out_once_while_the_dashboard_is_built():
    from aoz_desktop.services.script_service import ScriptService
    service, asked = ScriptService.__new__(ScriptService), []
    service._work_out_task_state = lambda *key: asked.append(key) or {"enabled": True}
    with service.reading_once():
        for _ in range(3):
            service.resolve_effective_task_state("a", "s", "gather_task", profile_id="p")
    assert len(asked) == 1
    service.resolve_effective_task_state("a", "s", "gather_task", "p")      # outside always fresh
    assert len(asked) == 2
