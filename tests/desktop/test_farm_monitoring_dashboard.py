"""
Regression and Feature Test Suite: Real-Time Farm Monitoring Dashboard.

Verifies:
1. Data Model and Storage:
   - FarmAccount.resource_snapshot model and persistence.
   - ProfileService and EncryptedLocalStorage update_account_resources / get_account_resources.
   - Strict Account Isolation (Account A resources never leak into Account B).
2. Bridge Contracts and Data Aggregation:
   - build_dashboard_data aggregation function (metrics + rows).
   - 4 summary metrics (total, online, running, attention/error).
   - 9 dense columns data mapping.
   - Active account resolution and sub-account hierarchy for accordion.
   - DashboardBridge, ProfileBridge, ExecutionBridge slot contracts.
3. UI Structure and Contract Integrity:
   - index.html elements: #view-dashboard, 4 metric cards, filters, 9 table headers, #modal-resource-viewer.
   - 5 official resource types for city resources and gather yield.
   - 'Chưa có dữ liệu' empty notice for missing snapshots.
   - app.css dashboard styling rules.
   - app.js dashboard controller and countdown ticker logic.
   - Backward compatibility: #view-overview preserved with legacy IDs.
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
    DashboardBridge,
    ExecutionBridge,
    build_dashboard_data,
    TASK_TITLE_MAP
)


@pytest.fixture
def storage():
    with tempfile.TemporaryDirectory() as tmpdir:
        storage_path = os.path.join(tmpdir, "dash_test.enc")
        store = EncryptedLocalStorage(storage_path, machine_id="test-dash-machine")
        yield store


@pytest.fixture
def profile_service(storage):
    return ProfileService(storage)


@pytest.fixture
def script_service(storage):
    return ScriptService(storage)


# ===========================================================================
# 1. DATA MODEL AND RESOURCE ISOLATION TESTS
# ===========================================================================

class TestDashboardDataModelAndResourceIsolation:
    """Verifies FarmAccount model, resource storage, and strict account isolation."""

    def test_farm_account_resource_snapshot_default_none(self):
        acc = FarmAccount(
            profile_id="prof_123",
            account_name="Farm Alpha",
            username="alpha@aoz.local",
            encrypted_password="enc_pw"
        )
        assert acc.resource_snapshot is None
        data = acc.to_dict()
        assert data.get("resource_snapshot") is None

        # Deserialization test
        restored = FarmAccount.from_dict(data)
        assert restored.resource_snapshot is None

    def test_storage_update_and_get_account_resources(self, storage, profile_service):
        prof = profile_service.create_profile("P1", "LDPLAYER", "127.0.0.1:5555")
        acc = profile_service.add_farm_account(prof.id, "Acc 1", "acc1@aoz.local", "Pass123")

        snapshot = {
            "city_resources": {"food": 1250000, "oil": 850000, "steel": 320000, "mineral": 110000, "gold": 5000},
            "last_gather_yield": {"food": 250000, "oil": 150000, "steel": 50000, "mineral": 12000, "gold": 0}
        }
        res = storage.update_account_resources(acc.id, snapshot)
        assert res is not None
        assert res.resource_snapshot["city_resources"]["food"] == 1250000

        # Retrieve
        fetched = storage.get_account_resources(acc.id)
        assert fetched is not None
        assert fetched["city_resources"]["oil"] == 850000
        assert fetched["last_gather_yield"]["steel"] == 50000

    def test_profile_service_resource_methods(self, profile_service):
        prof = profile_service.create_profile("P2", "PHONE", "DEVICE_SERIAL_99")
        acc = profile_service.add_farm_account(prof.id, "Phone Farm", "phone@aoz.local", "Secret456")

        snap = {"city_resources": {"food": 500000, "oil": 200000}}
        update_result = profile_service.update_account_resources(acc.id, snap)
        assert update_result is not None
        assert update_result.resource_snapshot["city_resources"]["food"] == 500000

        get_result = profile_service.get_account_resources(acc.id)
        assert get_result is not None
        assert get_result["city_resources"]["food"] == 500000

        # Non-existent account ID test
        fail_res = profile_service.get_account_resources("non_existent_id")
        assert fail_res is None

    def test_strict_account_isolation(self, profile_service):
        """Account A resources must NEVER appear under Account B."""
        prof = profile_service.create_profile("Isolation Device", "LDPLAYER", "127.0.0.1:5557")
        acc_a = profile_service.add_farm_account(prof.id, "Account A", "a@aoz.local", "PassA")
        acc_b = profile_service.add_farm_account(prof.id, "Account B", "b@aoz.local", "PassB")

        snap_a = {
            "city_resources": {"food": 9999999, "oil": 8888888, "steel": 0, "mineral": 0, "gold": 0},
            "last_gather_yield": {"food": 100000}
        }
        snap_b = {
            "city_resources": {"food": 111, "oil": 222, "steel": 333, "mineral": 444, "gold": 555},
            "last_gather_yield": {"food": 10}
        }

        profile_service.update_account_resources(acc_a.id, snap_a)
        profile_service.update_account_resources(acc_b.id, snap_b)

        res_a = profile_service.get_account_resources(acc_a.id)
        res_b = profile_service.get_account_resources(acc_b.id)

        assert res_a["city_resources"]["food"] == 9999999
        assert res_b["city_resources"]["food"] == 111
        assert res_a["city_resources"]["food"] != res_b["city_resources"]["food"]
        assert res_a["last_gather_yield"]["food"] == 100000
        assert res_b["last_gather_yield"]["food"] == 10


# ===========================================================================
# 2. DASHBOARD DATA AGGREGATION AND BRIDGE CONTRACTS
# ===========================================================================

class TestDashboardAggregationAndBridges:
    """Verifies build_dashboard_data and bridge programmatic interfaces."""

    def test_build_dashboard_data_empty(self, profile_service, script_service):
        data = build_dashboard_data(profile_service, script_service, engine=None)
        assert "metrics" in data
        assert "rows" in data
        assert data["metrics"]["total_devices"] == 0
        assert data["metrics"]["online_devices"] == 0
        assert data["metrics"]["running_devices"] == 0
        assert data["metrics"]["attention_devices"] == 0
        assert len(data["rows"]) == 0

    def test_build_dashboard_data_metrics_calculation(self, profile_service, script_service):
        p1 = profile_service.create_profile("P_Online_Idle", "PHONE", "SER_01")
        p1.status = "IDLE"

        p2 = profile_service.create_profile("P_Online_Running", "LDPLAYER", "SER_02")
        p2.status = "RUNNING"

        p3 = profile_service.create_profile("P_Offline", "LDPLAYER", "SER_03")
        p3.status = "OFFLINE"

        p4 = profile_service.create_profile("P_Error", "PHONE", "SER_04")
        p4.status = "ERROR"

        # Save statuses
        profile_service.storage.save_profile(p1)
        profile_service.storage.save_profile(p2)
        profile_service.storage.save_profile(p3)
        profile_service.storage.save_profile(p4)

        data = build_dashboard_data(profile_service, script_service, engine=None)
        m = data["metrics"]
        assert m["total_devices"] == 4
        assert m["online_devices"] == 3   # p1, p2, p4 are not OFFLINE
        assert m["running_devices"] == 1  # p2 is RUNNING
        assert m["attention_devices"] == 2  # p3 (OFFLINE) + p4 (ERROR)

    def test_build_dashboard_data_dense_row_facets(self, profile_service, script_service):
        prof = profile_service.create_profile("Main Farm Bot", "LDPLAYER", "127.0.0.1:5555")
        acc = profile_service.add_farm_account(prof.id, "Top Farmer", "top@aoz.local", "pw")
        acc.is_active = True
        profile_service.storage.save_profile(prof)

        data = build_dashboard_data(profile_service, script_service, engine=None)
        assert len(data["rows"]) == 1
        r = data["rows"][0]

        # 9 Core facets assertions
        assert r["device_name"] == "Main Farm Bot"
        assert r["device_type"] == "LDPLAYER"
        assert r["connection_status"] == "ONLINE"
        assert r["active_account_name"] == "Top Farmer"
        assert r["active_account_id"] == acc.id
        assert r["bot_status"] in ["IDLE", "RUNNING", "WAITING", "ERROR"]
        assert "current_script_name" in r
        assert "current_task_name" in r
        assert "next_script_name" in r
        assert "next_run_at" in r
        assert "is_auto_scheduled" in r
        assert isinstance(r["accounts"], list)
        assert len(r["accounts"]) == 1
        assert r["accounts"][0]["account_name"] == "Top Farmer"

    def test_dashboard_bridge_slots(self, profile_service, script_service):
        dash_bridge = DashboardBridge(profile_service, script_service, engine=None)

        signal_mock = MagicMock()
        dash_bridge.dashboardUpdated.connect(signal_mock)

        raw_json = dash_bridge.getDashboardData()
        assert isinstance(raw_json, str)
        parsed = json.loads(raw_json)
        assert "metrics" in parsed
        assert "rows" in parsed

        dash_bridge.notifyDashboardUpdated()
        assert signal_mock.called

    def test_profile_bridge_dashboard_slots(self, profile_service, script_service):
        prof_bridge = ProfileBridge(profile_service, script_service=script_service, engine=None)
        prof = profile_service.create_profile("PBridge Dev", "PHONE", "SER_PB")
        acc = profile_service.add_farm_account(prof.id, "PB Acc", "pb@aoz.local", "Pass")

        # getDashboardData slot
        raw_dash = prof_bridge.getDashboardData()
        dash_data = json.loads(raw_dash)
        assert dash_data["metrics"]["total_devices"] == 1

        # updateAccountResources slot
        res_payload = json.dumps({"city_resources": {"food": 1000000, "oil": 500000}})
        up_res = json.loads(prof_bridge.updateAccountResources(acc.id, res_payload))
        assert up_res["success"] is True

        # getAccountResources slot
        get_res = json.loads(prof_bridge.getAccountResources(acc.id))
        assert get_res["success"] is True
        assert get_res["resources"]["city_resources"]["food"] == 1000000

    def test_task_title_map_coverage(self):
        assert TASK_TITLE_MAP.get("gather_task") == "Thu gom tài nguyên"
        assert TASK_TITLE_MAP.get("monster_task") == "Tiêu diệt quái vật"
        assert TASK_TITLE_MAP.get("alliance_help_task") == "Trợ giúp liên minh"
        assert TASK_TITLE_MAP.get("daily_login_task") == "Nhận thưởng hàng ngày"
        assert TASK_TITLE_MAP.get("bio_exploration_task") == "Thám hiểm mỏ sinh hóa"


# ===========================================================================
# 3. UI STRUCTURE AND INTEGRITY QUALITY GATES
# ===========================================================================

class TestDashboardUIIntegrity:
    """Verifies frontend index.html, app.css, app.js adherence to Dashboard contracts."""

    @pytest.fixture
    def base_dir(self):
        return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

    def test_index_html_dashboard_elements(self, base_dir):
        html_path = os.path.join(base_dir, "aoz_desktop", "web", "index.html")
        assert os.path.exists(html_path)
        with open(html_path, "r", encoding="utf-8") as f:
            content = f.read()

        # Dashboard View Container
        assert 'id="view-dashboard"' in content
        assert 'id="dashboard-table"' in content
        assert 'id="dashboard-tbody"' in content
        assert 'id="dashboard-empty-row"' in content

        # 4 Metric Cards
        assert 'id="dash-stat-total-devices"' in content
        assert 'id="dash-stat-online-devices"' in content
        assert 'id="dash-stat-running-devices"' in content
        assert 'id="dash-stat-error-devices"' in content

        # Filter controls
        assert 'id="dash-filter-device-type"' in content
        assert 'id="dash-filter-connection"' in content
        assert 'id="dash-filter-bot-status"' in content
        assert 'id="dash-search-input"' in content
        assert 'id="btn-refresh-dashboard"' not in content

        # Resource Popover Modal and 5 Resource types
        assert 'id="modal-resource-viewer"' in content
        assert 'id="res-modal-owner"' in content
        assert 'id="res-modal-timestamp"' in content
        assert 'id="res-empty-notice"' in content
        assert 'Chưa có dữ liệu' in content

        # City Resources (5 types)
        assert 'id="res-val-food"' in content
        assert 'id="res-val-oil"' in content
        assert 'id="res-val-steel"' in content
        assert 'id="res-val-mineral"' in content
        assert 'id="res-val-gold"' in content

        # Gather Yield (5 types)
        assert 'id="yield-val-food"' in content
        assert 'id="yield-val-oil"' in content
        assert 'id="yield-val-steel"' in content
        assert 'id="yield-val-mineral"' in content
        assert 'id="yield-val-gold"' in content

        # Backward compatibility: view-overview preserved
        assert 'id="view-overview"' in content
        assert 'id="overview-profiles-tbody"' in content
        assert 'id="overview-scheduler-tbody"' in content

    def test_app_css_dashboard_rules(self, base_dir):
        css_path = os.path.join(base_dir, "aoz_desktop", "web", "styles", "app.css")
        assert os.path.exists(css_path)
        with open(css_path, "r", encoding="utf-8") as f:
            content = f.read()

        assert ".dash-table" in content
        assert ".dash-row" in content
        assert ".dash-accordion-row" in content
        assert ".dash-countdown-badge" in content
        assert ".res-grid" in content
        assert ".res-card" in content

    def test_app_js_dashboard_controller(self, base_dir):
        js_path = os.path.join(base_dir, "aoz_desktop", "web", "scripts", "app.js")
        assert os.path.exists(js_path)
        with open(js_path, "r", encoding="utf-8") as f:
            content = f.read()

        assert "refreshDashboard" in content
        assert "renderDashboardTable" in content
        assert "applyDashboardFilters" in content
        assert "toggleDashboardRow" in content
        assert "startDashboardTicker" in content
        assert "updateDashboardCountdowns" in content
        assert "openResourceModal" in content
        assert "formatResourceNumber" in content
        assert "dashboard_bridge" in content
