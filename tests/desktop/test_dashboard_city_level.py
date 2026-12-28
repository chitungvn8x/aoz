"""City level next to the account name on the dashboard."""
import json
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from aoz_desktop.bridge.aoz_bridge import build_dashboard_data

APP_JS = Path(__file__).resolve().parents[2] / "aoz_desktop" / "web" / "scripts" / "app.js"


def test_rows_carry_the_level_and_when_it_was_read(tmp_path):
    from aoz_desktop.core.storage import EncryptedLocalStorage
    from aoz_desktop.services.profile_service import ProfileService
    service = ProfileService(EncryptedLocalStorage(storage_path=str(tmp_path / "s.enc")))
    profile = service.create_profile(name="P1", device_type="PHONE", device_id="d1")
    known = service.add_farm_account(profile.id, "Mot", "mot@example.test", "x")
    service.add_farm_account(profile.id, "Hai", "hai@example.test", "x")
    listing = service.list_accounts_for_profile

    def with_level(profile_id):
        out = []
        for acc in listing(profile_id):
            fields = {k: getattr(acc, k) for k in type(acc).model_fields}
            fields.update(city_level=12 if acc.id == known.id else None,
                          city_level_at=1766900000.0 if acc.id == known.id else 0.0)
            out.append(SimpleNamespace(**fields))
        return out

    service.list_accounts_for_profile = with_level
    row = build_dashboard_data(service, None, None)["rows"][0]
    by_name = {a["name"]: a for a in row["accounts"]}
    assert (by_name["Mot"]["city_level"], by_name["Mot"]["city_level_at"]) == (12, 1766900000.0)
    assert (by_name["Hai"]["city_level"], by_name["Hai"]["city_level_at"]) == (None, None)
    assert "city_level" in row["account"]


@pytest.mark.skipif(not shutil.which("node"), reason="node missing")
def test_badge_text_and_tooltip():
    js = APP_JS.read_text(encoding="utf-8")
    body = re.search(r"  cityLevelText: function.*?(?=  revalidateBlockedProfile:)", js, re.S).group(0)
    code = ("const a={escapeHtml:x=>String(x),\n" + body + "};\nconsole.log(JSON.stringify(["
            "{city_level:12,city_level_at:1766900000},{city_level:null},{},null,{city_level:5}]"
            ".map(x=>a.cityLevelBadge(x))))")
    out = subprocess.run(["node", "-e", code], capture_output=True, encoding="utf-8", timeout=30)
    known, none, missing, no_acc, no_time = json.loads(out.stdout)
    assert ">Lv.12<" in known and "đọc lúc" in known
    for unknown in (none, missing, no_acc):
        assert ">—<" in unknown and "Chưa đọc được" in unknown
    assert ">Lv.5<" in no_time and "chưa rõ" in no_time
