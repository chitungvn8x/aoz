"""
Test Suite for AOZ Dashboard V6 Implementation.

Verifies:
1. Top Metrics (5 cards): 4 device cards + 1 Total Resources card
   - Centered title "Tổng tài nguyên"
   - "Tổng Farm" displayed above the count
   - 4 aggregated resources: Food, Steel, Oil, Mineral (Gold strictly excluded from totals)
   - Real aggregation logic via build_dashboard_data
2. Profile Operations Lanes:
   - Data structure in build_dashboard_data (state, online, step, progress, start, next, account, queue_count)
   - Real account coordinates (x, y) and server in row metadata
   - No hardcoded mocks; empty resources when no snapshot
3. Persistence & Service Contracts:
   - FarmAccount model fields (server, coord_x, coord_y)
   - EncryptedLocalStorage persistence & roundtrip
   - ProfileService add/update methods
4. Bridge Operations Contracts:
   - ProfileBridge & DeviceBridge restartGame, restartDevice
   - ExecutionBridge runProfile
   - ProfileBridge addFarmAccount/updateFarmAccount overloads
5. UI & Styling Contracts:
   - index.html V6 elements (#lanes, #dash-totalres-card, #dash-total-farms, #dash-res-*, #dialog, modal inputs)
   - app.css V6 styling classes (.totalres, .totalsplit, .farmcount, .lanes, .lane, etc.)
   - app.js V6 controller methods (renderV6Lanes, openV6Dialog, startRecoveryWizard, etc.)
"""
import json
import os
import tempfile
import pytest
from unittest.mock import MagicMock

from aoz_desktop.core.models import FarmAccount, Profile
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.bridge.aoz_bridge import (
    ProfileBridge,
    DeviceBridge,
    DashboardBridge,
    ExecutionBridge,
    build_dashboard_data
)


@pytest.fixture
def storage():
    with tempfile.TemporaryDirectory() as tmpdir:
        storage_path = os.path.join(tmpdir, "v6_test.enc")
        store = EncryptedLocalStorage(storage_path, machine_id="test-v6-machine")
        yield store


@pytest.fixture
def profile_service(storage):
    return ProfileService(storage)


@pytest.fixture
def script_service(storage):
    return ScriptService(storage)


# ===========================================================================
# 1. DATA MODEL AND PERSISTENCE TESTS (Server & Coordinates)
# ===========================================================================

class TestFarmAccountPersistenceV6:
    def test_farm_account_model_fields(self):
        acc = FarmAccount(
            profile_id="prof_1",
            account_name="Farm 1",
            username="user1@farm.local",
            encrypted_password="enc_pw",
            server="#1042",
            coord_x="642",
            coord_y="810"
        )
        assert acc.server == "#1042"
        assert acc.coord_x == "642"
        assert acc.coord_y == "810"
        d = acc.to_dict()
        assert d["server"] == "#1042"
        assert d["coord_x"] == "642"
        assert d["coord_y"] == "810"

        restored = FarmAccount.from_dict(d)
        assert restored.server == "#1042"
        assert restored.coord_x == "642"
        assert restored.coord_y == "810"

    def test_storage_create_and_update_with_coordinates(self, storage, profile_service):
        prof = profile_service.create_profile("P1", "LDPLAYER", "127.0.0.1:5555")
        acc = storage.create_account(
            profile_id=prof.id,
            account_name="Farm Prime",
            username="prime@farm.local",
            plain_password="secret",
            server="#555",
            coord_x="123",
            coord_y="456"
        )
        assert acc.server == "#555"
        assert acc.coord_x == "123"
        assert acc.coord_y == "456"

        # Update
        acc.server = "#999"
        acc.coord_x = "789"
        acc.coord_y = "321"
        updated = storage.save_account(acc)
        assert updated.server == "#999"
        assert updated.coord_x == "789"
        assert updated.coord_y == "321"

    def test_profile_service_add_and_update_account(self, profile_service):
        prof = profile_service.create_profile("P2", "PHONE", "DEVICE_002")
        acc = profile_service.add_farm_account(
            profile_id=prof.id,
            account_name="Phone Farm",
            username="phone@farm.local",
            password_plain="pass",
            server="#888",
            coord_x="100",
            coord_y="200"
        )
        assert acc.server == "#888"
        assert acc.coord_x == "100"
        assert acc.coord_y == "200"

        upd = profile_service.update_farm_account(
            acc.id,
            account_name="Phone Farm Updated",
            server="#777",
            coord_x="300",
            coord_y="400"
        )
        assert upd.account_name == "Phone Farm Updated"
        assert upd.server == "#777"
        assert upd.coord_x == "300"
        assert upd.coord_y == "400"


# ===========================================================================
# 2. REAL AGGREGATION & TOP METRICS TESTS
# ===========================================================================

class TestDashboardV6Aggregation:
    def test_top_metrics_total_resources_includes_gold(self, profile_service, script_service):
        prof1 = profile_service.create_profile("Dev1", "LDPLAYER", "emulator-5554")
        acc1 = profile_service.add_farm_account(
            prof1.id, "F1", "f1@farm.local", "pw", server="#100", coord_x="10", coord_y="20"
        )
        profile_service.update_account_resources(acc1.id, {
            "city_resources": {
                "food": 1000000,
                "steel": 500000,
                "oil": 300000,
                "mineral": 200000,
                "gold": 999999
            }
        })

        prof2 = profile_service.create_profile("Dev2", "PHONE", "phone-01")
        acc2 = profile_service.add_farm_account(
            prof2.id, "F2", "f2@farm.local", "pw", server="#200", coord_x="30", coord_y="40"
        )
        profile_service.update_account_resources(acc2.id, {
            "city_resources": {
                "food": 2000000,
                "steel": 1500000,
                "oil": 700000,
                "mineral": 100000,
                "gold": 111111
            }
        })

        data = build_dashboard_data(profile_service, script_service)
        metrics = data["metrics"]

        assert metrics["total_devices"] == 2
        assert metrics["total_farms"] == 2

        # Five total resources, including gold from valid snapshots.
        tot_res = metrics["total_resources"]
        assert tot_res["food"] == 3000000
        assert tot_res["steel"] == 2000000
        assert tot_res["oil"] == 1000000
        assert tot_res["mineral"] == 300000

        assert tot_res["gold"] == 1111110

    def test_account_without_snapshot_shows_null_resources(self, profile_service, script_service):
        prof = profile_service.create_profile("EmptyDev", "LDPLAYER", "127.0.0.1:5555")
        acc = profile_service.add_farm_account(prof.id, "NoSnapshotFarm", "ns@farm.local", "pw")

        data = build_dashboard_data(profile_service, script_service)
        assert len(data["rows"]) == 1
        row = data["rows"][0]
        acc_data = row["account"]

        assert acc_data["name"] == "NoSnapshotFarm"
        assert acc_data["resources"]["food"] is None
        assert acc_data["resources"]["oil"] is None
        assert acc_data["resources"]["steel"] is None
        assert acc_data["resources"]["mineral"] is None
        assert acc_data["resources"]["gold"] is None

    def test_v6_row_facets(self, profile_service, script_service):
        prof = profile_service.create_profile("TestDev", "PHONE", "phone_123")
        acc = profile_service.add_farm_account(
            prof.id, "FarmAlpha", "alpha@farm.local", "pw",
            server="#1042", coord_x="550", coord_y="660"
        )
        profile_service.update_account_resources(acc.id, {
            "city_resources": {
                "food": 50000,
                "steel": 20000,
                "oil": 10000,
                "mineral": 5000,
                "gold": 100
            },
            "timestamp": "10:30:00"
        })

        data = build_dashboard_data(profile_service, script_service)
        row = data["rows"][0]

        assert "state" in row
        assert "online" in row
        assert "step" in row
        assert "progress" in row
        assert "start" in row
        assert "next" in row
        assert "account" in row
        assert "queue_count" in row

        acc_field = row["account"]
        assert acc_field["name"] == "FarmAlpha"
        assert acc_field["server"] == "#1042"
        assert acc_field["x"] == "550"
        assert acc_field["y"] == "660"
        assert acc_field["resources"]["food"] == 50000
        assert acc_field["resources"]["gold"] == 100
        assert acc_field["resources"]["timestamp"] == "10:30:00"


# ===========================================================================
# 3. BRIDGE SLOTS & RECOVERY CONTRACTS
# ===========================================================================

class TestBridgeV6Operations:
    def test_profile_bridge_restart_slots(self, profile_service, monkeypatch):
        prof = profile_service.create_profile("P_Restart", "LDPLAYER", "127.0.0.1:5555")
        bridge = ProfileBridge(profile_service)

        mock_adapter = MagicMock()
        mock_adapter.restart_game.return_value = True
        mock_adapter.restart_device.return_value = True
        monkeypatch.setattr("aoz_desktop.bridge.aoz_bridge.DeviceAdapterFactory.create_for_profile", lambda p: mock_adapter)

        r1 = json.loads(bridge.restartGame(prof.id))
        assert r1["success"] is True
        assert r1["stage"] == "RESTART_GAME"

        r2 = json.loads(bridge.restartDevice(prof.id))
        assert r2["success"] is True
        assert r2["stage"] == "RESTART_DEVICE"

    def test_device_bridge_restart_slots(self, profile_service, monkeypatch):
        prof = profile_service.create_profile("P_DevRestart", "LDPLAYER", "127.0.0.1:5555")
        bridge = DeviceBridge(profile_service)

        mock_adapter = MagicMock()
        mock_adapter.restart_game.return_value = True
        mock_adapter.restart_device.return_value = True
        monkeypatch.setattr("aoz_desktop.bridge.aoz_bridge.DeviceAdapterFactory.create_for_profile", lambda p: mock_adapter)

        r1 = json.loads(bridge.restartGame(prof.id))
        assert r1["success"] is True
        r2 = json.loads(bridge.restartDevice(prof.id))
        assert r2["success"] is True

    def test_execution_bridge_run_profile(self):
        mock_engine = MagicMock()
        mock_engine.start_profile = MagicMock(return_value=True)
        bridge = ExecutionBridge(mock_engine)

        res = json.loads(bridge.runProfile("prof_xyz"))
        assert res["success"] is True
        assert res["status"] == "STARTED"
        mock_engine.start_profile.assert_called_once_with("prof_xyz", force_run=True)

    def test_profile_bridge_add_and_update_with_coords(self, profile_service):
        prof = profile_service.create_profile("P_Bridge", "PHONE", "SN12345")
        bridge = ProfileBridge(profile_service)

        add_res = json.loads(bridge.addFarmAccount(
            prof.id, "BridgeFarm", "bf@farm.local", "pw", "#888", "12", "34"
        ))
        assert add_res["success"] is True
        acc_id = add_res["id"]

        acc_obj = profile_service.storage.get_account(acc_id)
        assert acc_obj.server == "#888"
        assert acc_obj.coord_x == "12"
        assert acc_obj.coord_y == "34"

        upd_res = json.loads(bridge.updateFarmAccount(
            acc_id, "BridgeFarm2", "bf@farm.local", "", "#999", "56", "78"
        ))
        assert upd_res["success"] is True
        assert upd_res["account"]["account_name"] == "BridgeFarm2"
        assert upd_res["account"]["server"] == "#999"
        assert upd_res["account"]["coord_x"] == "56"
        assert upd_res["account"]["coord_y"] == "78"


# ===========================================================================
# 4. UI STRUCTURE & LAYOUT CONTRACTS (HTML, CSS, JS)
# ===========================================================================

class TestDashboardV6UIIntegrity:
    @pytest.fixture(scope="class")
    def html_content(self):
        path = os.path.join("aoz_desktop", "web", "index.html")
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    @pytest.fixture(scope="class")
    def css_content(self):
        path = os.path.join("aoz_desktop", "web", "styles", "app.css")
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    @pytest.fixture(scope="class")
    def js_content(self):
        path = os.path.join("aoz_desktop", "web", "scripts", "app.js")
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    def test_html_v6_top_metrics_structure(self, html_content):
        # 5 metrics cards: 4 devices cards + 1 totalres card
        assert 'id="dash-stat-total-devices"' in html_content
        assert 'id="dash-stat-online-devices"' in html_content
        assert 'id="dash-stat-running-devices"' in html_content
        assert 'id="dash-stat-error-devices"' in html_content

        # One short row, every number with its name in words
        assert 'id="dash-totalres-card"' in html_content
        for label in ('Tổng máy', 'Online', 'Đang chạy', 'Lỗi', 'Tổng Farm', 'Tổng tài nguyên'):
            assert f'<span class="wk-l">{label}</span>' in html_content
        assert 'id="dash-total-farms"' in html_content

        # Four basic resource types in the summary; backend retains Gold.
        assert 'id="dash-res-food"' in html_content
        assert 'id="dash-res-steel"' in html_content
        assert 'id="dash-res-oil"' in html_content
        assert 'id="dash-res-mineral"' in html_content

        assert 'id="dash-res-gold"' not in html_content
        from bs4 import BeautifulSoup
        card = BeautifulSoup(html_content, 'html.parser').select_one('#dash-totalres-card')
        assert [item['data-tip'].split(':')[0] for item in card.select('.wr1')] == ['Lương thực', 'Dầu', 'Thép', 'Khoáng sản']
        assert [item['data-by'] for item in card.select('.wr1')] == ['food', 'oil', 'steel', 'mineral']
        assert 'Vàng' not in card.get_text()

    def test_html_v6_lanes_and_dialog_backdrop(self, html_content):
        # #lanes container
        assert 'class="wlist goc" id="lanes"' in html_content

        # Dialog backdrop for modals
        assert 'id="dialog"' in html_content
        assert 'class="backdrop"' in html_content

        # Modal account input fields for server and coordinates
        assert 'id="modal-add-account-server"' in html_content
        assert 'id="modal-add-account-coord-x"' in html_content
        assert 'id="modal-add-account-coord-y"' in html_content
        assert 'id="modal-edit-account-server"' in html_content
        assert 'id="modal-edit-account-coord-x"' in html_content
        assert 'id="modal-edit-account-coord-y"' in html_content

    def test_css_v6_classes(self, css_content):
        v6_classes = [
            '.totalres',
            '.totalsplit',
            '.farmcount',
            '.totalgroup',
            '.totalitem',
            '.lanes',
            '.lane',
            '.lanehead',
            '.lanebody',
            '.cell',
            '.timer-cell',
            '.rescell',
            '.clock',
            '.resgrid',
            '.resbox',
            '.backdrop',
            '.modal'
        ]
        for cls in v6_classes:
            assert cls in css_content, f"Missing CSS class {cls}"

    def test_js_v6_controller_methods(self, js_content):
        v6_methods = [
            'renderV6Lanes',
            'getV6LaneHtml',
            'getV6TimerData',
            'openV6Dialog',
            'closeV6Dialog',
            'goRunNow',
            'executeRunNow',
            'openDeviceMirror',
            'startRecoveryWizard',
            'executeRecoveryStep1',
            'executeRecoveryStep2',
            'toggleLaneMenu',
            'updateDashboardMetrics'
        ]
        for method in v6_methods:
            assert method in js_content, f"Missing JS method {method}"

    def test_resource_render_and_refresh_lifecycle(self, js_content):
        """Execute the real controller: queued snapshots, isolation, offline and locked fields."""
        import shutil
        import subprocess
        node = shutil.which('node')
        if not node:
            pytest.skip('Node.js required to execute frontend controller')
        script = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
const context = {window: {addEventListener() {}, alert() {}}, console, document: {
  getElementById() { return null; }
}};
vm.createContext(context);
vm.runInContext(SOURCE, context);
const app = context.window.AOZApp;
app.refreshDashboard = () => {};
const snap = {city_resources: {food: 100, oil: 200, steel: null, mineral: 400, gold: 999},
  field_status: {steel: 'NOT_UNLOCKED'}, metadata: {scanned_at: new Date().toISOString(), status: 'FRESH'}};
const account = {id: 'a', resources: snap};
const row = {id: 'p', online: true, state: 'idle', account, accounts: [account]};
app.dashboardData = {rows: [row]};
app.updateDashboardMetrics({total_resources: {gold: 123}}); // Missing summary nodes are safe.
let html = app.getV6LaneHtml(row);
assert.equal((html.match(/class="resbox /g) || []).length, 4);
assert(!html.includes('Vàng'));
assert(html.includes('class="resbox not-unlocked" title="Thép (Chưa mở khóa)"'));
assert.equal(app.resourceFieldText(snap, 'steel'), '—');
const before = JSON.stringify(snap);
app.bridges = {dashboard_bridge: {refresh_account_resources(p, a, callback) { callback({status: 'QUEUED'}); }}};
app.refreshAccountResources('p', 'a');
assert(app._resourceQueued.has('p:a'));
assert(app.getV6LaneHtml(row).includes('resbadge queued'));
app.getV6LaneHtml(row); // Polling the same snapshot must preserve QUEUED.
assert(app._resourceQueued.has('p:a'));
app.getV6LaneHtml({id: 'other', online: true, account: {id: 'b', resources: snap}});
assert(app._resourceQueued.has('p:a'));
assert.equal(JSON.stringify(snap), before);
snap.metadata.scanned_at = new Date(Date.now() + 1000).toISOString();
assert(!app.getV6LaneHtml(row).includes('resbadge queued'));
assert(!app._resourceQueued.has('p:a'));
assert(app.getV6LaneHtml({...row, online: false}).includes('resbadge stale'));
app.bridges.dashboard_bridge.refresh_account_resources = (p, a, callback) => callback({status: 'OFFLINE'});
app.refreshAccountResources('p', 'a');
assert(app.getV6LaneHtml(row).includes('resbadge stale'));
assert.equal(snap.city_resources.gold, 999);
assert.equal(snap.field_status.steel, 'NOT_UNLOCKED');
"""
        result = subprocess.run([node, '-'], input='const SOURCE = ' + json.dumps(js_content) + ';\n' + script,
                                capture_output=True, text=True, encoding='utf-8')
        assert result.returncode == 0, result.stderr

    def test_qwebchannel_dispatches_numeric_signal_indexes(self):
        import shutil
        import subprocess
        from pathlib import Path
        node = shutil.which('node')
        if not node:
            pytest.skip('Node.js required to execute QWebChannel client')
        source = Path('aoz_desktop/web/scripts/qwebchannel.js').read_text(encoding='utf-8')
        script = r"""
const assert = require('node:assert/strict');
const sent = [];
const bridge = new QObject('dashboard_bridge', {methods: [], properties: [],
  signals: [['dashboardUpdated', 9], ['dashboardUpdated()', 9], ['changed', 17]]}, {objects: {}, exec: msg => sent.push(msg)});
let updates = 0, changed = 0;
bridge.dashboardUpdated.connect(() => updates++);
assert.equal(bridge['dashboardUpdated()'], bridge.dashboardUpdated);
bridge.changed.connect(() => changed++);
assert.equal(sent[0].signal, 9);
bridge.signalEmitted(9, []);
assert.equal(updates, 1);
assert.equal(changed, 0);
bridge.propertyUpdate({'17': []}, {});
assert.equal(changed, 1);
bridge.signalEmitted('dashboardUpdated', []);
assert.equal(updates, 2);
"""
        result = subprocess.run([node, '-'], input=source + '\n' + script,
                                capture_output=True, text=True, encoding='utf-8')
        assert result.returncode == 0, result.stderr

    def test_v6_lane_deduplication_and_single_row_filters(self, js_content, css_content, html_content):
        # UI-01: Filter bar is nowrap flex container with no overflow-x and no manual refresh button
        assert 'flex-wrap: nowrap;' in css_content
        assert '.filters {' in css_content
        assert 'overflow-x: auto;' not in css_content.split('.filters {')[1].split('}')[0]
        assert 'id="btn-refresh-dashboard"' not in html_content

        # UI-02: renderV6Lanes enforces seenProfiles deduplication (1 lane per Profile ID)
        assert 'seenProfiles = new Set()' in js_content
        assert 'uniqueFiltered' in js_content

        # UI-03: menutrigger styling and clean SVG 3-dots dots icon
        assert '.btn.icononly' in css_content
        assert '.menutrigger' in css_content
        assert '<circle cx="5" cy="12" r="2.2"' in js_content

    def test_v6_filter_aoz_select_upgrade(self, html_content, css_content, js_content):
        # Dropdown rendering defect fix: filters must use AozSelect without data-native="true"
        assert 'id="dash-filter-device-type"' in html_content
        assert 'id="dash-filter-bot-status"' in html_content

        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html_content, 'html.parser')
        dev_sel = soup.find('select', {'id': 'dash-filter-device-type'})
        assert dev_sel is not None
        assert 'select-field' in dev_sel.get('class', [])
        assert dev_sel.get('data-native') != 'true', "dash-filter-device-type must not use data-native"

        bot_sel = soup.find('select', {'id': 'dash-filter-bot-status'})
        assert bot_sel is not None
        assert 'select-field' in bot_sel.get('class', [])
        assert bot_sel.get('data-native') != 'true', "dash-filter-bot-status must not use data-native"

        # CSS scoped container and trigger for filters bar
        assert '.filters .aoz-select-container' in css_content
        assert '.filters .aoz-select-trigger' in css_content

        # JS explicit AozSelect.replace bindings with applyDashboardFilters callback
        assert "document.getElementById('dash-filter-device-type')" in js_content
        assert "document.getElementById('dash-filter-bot-status')" in js_content
        assert "AozSelect.replace(dashDevTypeSel" in js_content
        assert "AozSelect.replace(dashBotStatusSel" in js_content

    def test_v6_run_now_confirmation_modal_and_profile_scripts_list_clean(self, js_content, css_content):
        # 1. Absence of 'Chạy ngay' button in Profile Default Scripts list
        start_idx = js_content.find("renderProfileDefaultScripts: function")
        assert start_idx != -1
        end_idx = js_content.find("initProfileScriptsDragDrop: function", start_idx)
        assert end_idx != -1
        prof_scripts_code = js_content[start_idx:end_idx]
        assert "⚡ Chạy ngay" not in prof_scripts_code
        assert "AOZApp.runScriptNow" not in prof_scripts_code

        # 2. goRunNow triggers confirmation dialog with contextual troop warning and compact summary card
        assert "goRunNow: function(profileId)" in js_content
        assert "Xác nhận chạy ngay" in js_content
        assert "modal-summary" in js_content
        assert "đoàn quân chưa trở về thành" in js_content
        assert "AOZApp.executeRunNow('${this.escapeHtml(profileId)}', '${this.escapeHtml(targetAccountId)}')" in js_content
        assert "executeRunNow: function(profileId, accountId = '')" in js_content
        assert "this.refreshDashboard(false)" in js_content

        # 3. Compact Modal Dimensions & Styling
        assert "width: min(460px, 100%);" in css_content
        assert ".modal-summary" in css_content
        assert ".modalfooter .btn {" in css_content
        assert ".modalfooter .btn.primary {" in css_content

    def test_v6_lane_action_buttons_contrast_and_states(self, css_content, js_content):
        """Verify CSS styling and JS state machine for Dashboard V6 execution buttons."""
        # 1. CSS styling verifies prominent blue for .runnow and solid red for danger
        assert ".runnow {" in css_content
        assert "background: #2563eb !important;" in css_content
        assert "color: #ffffff !important;" in css_content
        assert "border: 1px solid #3b82f6 !important;" in css_content
        assert ".runnow:hover:not(:disabled)" in css_content
        assert "background: #1d4ed8 !important;" in css_content
        assert ".runnow:disabled" in css_content
        assert "background: #1e293b !important;" in css_content
        assert "color: #94a3b8 !important;" in css_content
        assert "opacity: 0.7 !important;" in css_content

        # Stop button styling in lanebody
        assert ".lanebody .btn.danger, .lanebody .btn-danger" in css_content
        assert "background: #dc2626 !important;" in css_content
        assert ".lanebody .btn.danger:hover:not(:disabled)" in css_content
        assert "background: #b91c1c !important;" in css_content

        # 2. JS Button states in getV6LaneHtml
        # DISARMED + READY -> blue .runnow enabled
        assert 'laneBtnHtml = `<button class="btn primary runnow"' in js_content
        assert 'title="Nhấn để xác nhận và chạy ngay"' in js_content

        # RUNNING -> red stop button
        assert "if (state === 'running') {" in js_content
        assert 'laneBtnHtml = `<button class="btn danger btn-danger"' in js_content

        # ARMED + WAITING -> red stop button
        assert "else if (p.armed && state === 'waiting') {" in js_content

        # STOPPING -> disabled stopping
        assert "else if (state === 'stopping') {" in js_content
        assert 'laneBtnHtml = `<button class="btn btn-secondary runnow" disabled title="Đang dừng tác vụ an toàn">Đang dừng...</button>`' in js_content

        # OFFLINE / unready -> disabled runnow with reason
        assert "if (!isOnline) reason = 'Thiết bị đang offline';" in js_content
        assert 'laneBtnHtml = `<button class="btn runnow" disabled title="${this.escapeHtml(reason)}">▶ Chạy ngay</button>`;' in js_content




