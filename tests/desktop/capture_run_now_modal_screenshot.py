import os
import sys

base = os.path.expanduser(r'~\AppData\Roaming\Python\Python313\site-packages\PyQt6\Qt6')
if os.path.isdir(base):
    bin_dir = os.path.join(base, 'bin')
    if os.path.isdir(bin_dir) and hasattr(os, 'add_dll_directory'):
        os.add_dll_directory(bin_dir)
    proc_path = os.path.join(bin_dir, 'QtWebEngineProcess.exe')
    if os.path.isfile(proc_path):
        os.environ['QTWEBENGINEPROCESS_PATH'] = proc_path
    res_path = os.path.join(base, 'resources')
    if os.path.isdir(res_path):
        os.environ['QTWEBENGINE_RESOURCES_PATH'] = res_path
    loc_path = os.path.join(base, 'translations', 'qtwebengine_locales')
    if os.path.isdir(loc_path):
        os.environ['QTWEBENGINE_LOCALES_PATH'] = loc_path

os.environ['QT_ENABLE_HIGHDPI_SCALING'] = '0'
os.environ['QT_SCALE_FACTOR'] = '1'
os.environ['QT_AUTO_SCREEN_SCALE_FACTOR'] = '0'
os.environ['QTWEBENGINE_CHROMIUM_FLAGS'] = '--no-sandbox --disable-gpu --disable-software-rasterizer'

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

import tempfile
import subprocess
from unittest.mock import MagicMock

orig_run = subprocess.run
orig_popen = subprocess.Popen

def mock_run(args, *a, **kw):
    arg_str = ' '.join(str(x).lower() for x in (args if isinstance(args, (list, tuple)) else [args]))
    if 'adb' in arg_str:
        res = MagicMock()
        res.returncode = 0
        res.stdout = 'List of devices attached\nphone_serial_001\tdevice\nemulator-5554\tdevice\n'
        res.stderr = ''
        return res
    return orig_run(args, *a, **kw)

def mock_popen(args, *a, **kw):
    arg_str = ' '.join(str(x).lower() for x in (args if isinstance(args, (list, tuple)) else [args]))
    if 'adb' in arg_str:
        p = MagicMock()
        p.returncode = 0
        p.communicate.return_value = (b'List of devices attached\nphone_serial_001\tdevice\nemulator-5554\tdevice\n', b'')
        p.poll.return_value = 0
        return p
    return orig_popen(args, *a, **kw)

subprocess.run = mock_run
subprocess.Popen = mock_popen

from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QEventLoop, QTimer

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.core.models import ProfileScriptOverride
from aoz_desktop.shell.webview import AOZWebEngineView

out_dir = os.path.abspath('reports/screenshots/execution_control_fixes')
os.makedirs(out_dir, exist_ok=True)

with tempfile.TemporaryDirectory() as tmpdir:
    storage = EncryptedLocalStorage(storage_path=os.path.join(tmpdir, 'screenshot_contrast.enc'))
    p_service = ProfileService(storage=storage)
    s_service = ScriptService(storage=storage)

    # 1. Profile 1: Farm_Phone_01 (READY, DISARMED) -> prominent blue Chay ngay
    p1 = p_service.create_profile(name='Farm_Phone_01', device_type='PHONE', device_id='phone_serial_001')
    p1.is_connected = True
    p1.status = 'READY'
    p_service.update_profile(p1)

    acc1 = p_service.add_farm_account(p1.id, 'Aphrodite', 'aphrodite@farm.local', 'secret_pwd', server='#1042', coord_x='540', coord_y='680')
    p_service.update_account_resources(acc1.id, {
        'city_resources': {'food': 4500000, 'oil': 2800000, 'steel': 1500000, 'mineral': 320000, 'gold': 45000},
        'timestamp': '10:30:00'
    })

    s1 = s_service.create_script(name='Thu gom tài nguyên thế giới', schedule_mode='USER')
    s_service.append_task_to_script(s1.id, 'gather_task', {})
    storage.save_profile_override(ProfileScriptOverride(profile_id=p1.id, script_id=s1.id, enabled=True, priority_index=0))

    # 2. Profile 2: Farm_LDPlayer_01 (READY, DISARMED)
    p2 = p_service.create_profile(name='Farm_LDPlayer_01', device_type='LDPLAYER', device_id='emulator-5554')
    p2.is_connected = True
    p2.status = 'READY'
    p_service.update_profile(p2)

    acc2 = p_service.add_farm_account(p2.id, 'Artemis', 'artemis@farm.local', 'secret_pwd', server='#1042', coord_x='620', coord_y='750')
    p_service.update_account_resources(acc2.id, {
        'city_resources': {'food': 3200000, 'oil': 1900000, 'steel': 950000, 'mineral': 180000, 'gold': 20000},
        'timestamp': '10:32:00'
    })

    s2 = s_service.create_script(name='Nhiệm vụ hàng ngày & Gom mỏ', schedule_mode='USER')
    s_service.append_task_to_script(s2.id, 'city_harvest_task', {})
    storage.save_profile_override(ProfileScriptOverride(profile_id=p2.id, script_id=s2.id, enabled=True, priority_index=0))

    # 3. Profile 3: Farm_LDPlayer_02 (OFFLINE)
    p3 = p_service.create_profile(name='Farm_LDPlayer_02', device_type='LDPLAYER', device_id='emulator-5556')
    p3.is_connected = False
    p3.status = 'OFFLINE'
    p_service.update_profile(p3)
    p_service.add_farm_account(p3.id, 'Ares', 'ares@farm.local', 'secret_pwd', server='#1042', coord_x='710', coord_y='830')

    app = QApplication.instance() or QApplication(sys.argv)
    view = AOZWebEngineView(storage=storage)

    if hasattr(view, 'profile_bridge'):
        view.profile_bridge.syncDiscoveredClones = lambda cb=None: cb() if callable(cb) else None
        view.profile_bridge.refreshDeviceStatus = lambda cb=None: cb() if callable(cb) else None

    view.resize(1366, 768)
    view.show()

    loop = QEventLoop()
    view.loadFinished.connect(lambda ok: loop.quit())
    QTimer.singleShot(8000, loop.quit)
    loop.exec()

    def run_js(js):
        loop_js = QEventLoop()
        view.page().runJavaScript(js, lambda r: loop_js.quit())
        QTimer.singleShot(2500, loop_js.quit)
        loop_js.exec()

    run_js("if (window.AOZApp) { window.AOZApp.loadProfiles(); window.AOZApp.refreshDashboard(true); window.AOZApp.switchView('dashboard'); }")
    loop_w = QEventLoop()
    QTimer.singleShot(2000, loop_w.quit)
    loop_w.exec()

    # Trigger Run-Now modal for Profile 1
    run_js(f"if (window.AOZApp) {{ window.AOZApp.goRunNow('{p1.id}'); }}")
    loop_m = QEventLoop()
    QTimer.singleShot(1500, loop_m.quit)
    loop_m.exec()

    out_file = os.path.join(out_dir, '04_run_now_compact_modal.png')
    view.grab().save(out_file, 'PNG')
    print('CAPTURED_RUN_NOW_COMPACT_MODAL:', out_file, 'Bytes:', os.path.getsize(out_file))

    view.close()
