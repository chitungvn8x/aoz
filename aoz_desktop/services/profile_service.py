"""
Profile Service: Manages Profiles and Farm Accounts business boundary.
Acts as intermediary between Desktop UI and EncryptedLocalStorage.
"""

import time
from typing import List, Optional, Dict, Any
from aoz_desktop.core.models import Profile, FarmAccount, ProfileScriptOverride, Device
from aoz_desktop.core.storage import EncryptedLocalStorage


class ProfileService:
    """Service layer for Profile and Farm Account management."""

    def __init__(self, storage: EncryptedLocalStorage):
        self.storage = storage
        self._level_doubts: Dict[str, Dict[str, Any]] = {}   # account -> odd city level waiting to be seen again
        self._place_doubts: Dict[tuple, Any] = {}            # (account, what) -> new coordinates or alliance, same rule
        self._stages = None

    def list_profiles(self) -> List[Profile]:
        """Return all saved profiles."""
        return self.storage.list_profiles()

    def get_profile(self, profile_id: str) -> Optional[Profile]:
        """Get profile by ID."""
        return self.storage.get_profile(profile_id)

    def create_profile(
        self,
        name: str,
        device_type: str = "LDPLAYER",
        device_id: str = "",
        resolution: str = "540x960",
        dpi: int = 240,
        profile_id: Optional[str] = None
    ) -> Profile:
        """Create and persist a new profile.

        Args:
            name: Human-readable profile name.
            device_type: "LDPLAYER" or "PHONE".
            device_id: Instance name (LDPlayer) or serial (Phone). Must be provided explicitly.
            resolution: Screen resolution in "WIDTHxHEIGHT" format. Default "540x960".
            dpi: Screen DPI. Default 240.
            profile_id: Optional explicit ID. Auto-generated if None.
        """
        if not device_id:
            raise ValueError(
                "create_profile: device_id must be provided explicitly. "
                "Use DeviceDiscoveryService to enumerate real devices."
            )

        # 1. Enforce Hard Rule 1 Device : 1 Profile
        existing_device = self.storage.get_device(device_id)
        if existing_device and isinstance(getattr(existing_device, "profile_id", None), str) and existing_device.profile_id:
            bound_prof = self.storage.get_profile(existing_device.profile_id)
            if bound_prof:
                raise ValueError(
                    f"DEVICE_ALREADY_HAS_PROFILE: Thiết bị '{device_id}' đã được gán cho Profile "
                    f"'{existing_device.profile_id}'. Mỗi thiết bị chỉ được gắn tối đa 1 Profile."
                )
            else:
                existing_device.profile_id = None

        base_id = profile_id or f"profile_{name.lower().replace(' ', '_')}"
        target_id = base_id
        counter = 1
        while counter < 1000:
            existing_prof = self.storage.get_profile(target_id)
            if not existing_prof or not isinstance(existing_prof, Profile) or existing_prof.device_id == device_id:
                break
            target_id = f"{base_id}_{counter}"
            counter += 1

        profile = Profile(
            id=target_id,
            name=name,
            device_type=device_type,
            device_id=device_id,
            resolution=resolution,
            dpi=dpi,
            status="IDLE"
        )
        saved_profile = self.storage.save_profile(profile)

        # 2. Update Device in Inventory
        if existing_device and isinstance(existing_device, Device):
            existing_device.profile_id = saved_profile.id
            self.storage.save_device(existing_device)
        elif not existing_device or not isinstance(existing_device, Device):
            new_device = Device(
                device_id=device_id,
                device_type=device_type,
                display_name=name,
                serial=device_id if device_id.startswith("emulator-") or device_type == "PHONE" else None,
                resolution=resolution,
                dpi=dpi,
                status="ONLINE",
                profile_id=saved_profile.id,
            )
            self.storage.save_device(new_device)

        return saved_profile

    def update_profile(self, profile: Profile) -> Profile:
        """Update existing profile."""
        return self.storage.save_profile(profile)

    def rename_profile(self, profile_id: str, new_name: str) -> Profile:
        """
        Rename an existing Profile safely.
        Only updates profile.name; preserves device_id, model, serial, resolution, and dpi.
        """
        clean_name = new_name.strip()
        if not clean_name:
            raise ValueError("rename_profile: Tên Profile không được để trống.")

        profile = self.storage.get_profile(profile_id)
        if not profile:
            raise ValueError(f"rename_profile: Không tìm thấy Profile với ID '{profile_id}'.")

        profile.name = clean_name
        return self.storage.save_profile(profile)

    def delete_profile(self, profile_id: str) -> bool:
        """Delete profile, unassign its bound device (keeping Device in inventory), and cascade its accounts."""
        assigned_device = self.storage.get_device_by_profile_id(profile_id)
        if assigned_device:
            assigned_device.profile_id = None
            self.storage.save_device(assigned_device)

        return self.storage.delete_profile(profile_id)

    def batch_create_profiles(
        self,
        items: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        Batch creation of profiles from a list of devices.
        Each item is expected to contain:
          - "device_id": str (required)
          - "profile_name": str (required)
          - "device_type": Optional[str]
          - "resolution": Optional[str]
          - "dpi": Optional[int]

        Returns a detailed report dictionary:
          {
            "total": int,
            "created": int,
            "already_assigned": int,
            "failed": int,
            "results": [
              {
                "device_id": str,
                "profile_name": str,
                "status": "CREATED" | "ALREADY_ASSIGNED" | "FAILED",
                "profile_id": Optional[str],
                "message": Optional[str]
              },
              ...
            ]
          }
        """
        results: List[Dict[str, Any]] = []
        created_count = 0
        assigned_count = 0
        failed_count = 0

        for item in items:
            dev_id = str(item.get("device_id", "")).strip()
            p_name = str(item.get("profile_name") or item.get("name") or "").strip()

            if not dev_id or not p_name:
                failed_count += 1
                results.append({
                    "device_id": dev_id,
                    "profile_name": p_name,
                    "status": "FAILED",
                    "profile_id": None,
                    "message": "Thiếu device_id hoặc profile_name."
                })
                continue

            device = self.storage.get_device(dev_id)
            if device and device.is_assigned:
                bound_profile = self.storage.get_profile(device.profile_id)
                if bound_profile:
                    assigned_count += 1
                    results.append({
                        "device_id": dev_id,
                        "profile_name": p_name,
                        "status": "ALREADY_ASSIGNED",
                        "profile_id": device.profile_id,
                        "message": f"Thiết bị '{dev_id}' đã được gán cho Profile '{device.profile_id}'."
                    })
                    continue
                else:
                    device.profile_id = None

            dev_type = item.get("device_type") or (device.device_type if device else "LDPLAYER")
            res = item.get("resolution") or (device.resolution if device and device.resolution else "540x960")
            dpi = item.get("dpi") or (device.dpi if device and device.dpi else 240)

            try:
                new_profile = self.create_profile(
                    name=p_name,
                    device_type=dev_type,
                    device_id=dev_id,
                    resolution=res,
                    dpi=dpi
                )
                created_count += 1
                results.append({
                    "device_id": dev_id,
                    "profile_name": p_name,
                    "status": "CREATED",
                    "profile_id": new_profile.id,
                    "message": "Tạo Profile thành công."
                })
            except Exception as e:
                failed_count += 1
                results.append({
                    "device_id": dev_id,
                    "profile_name": p_name,
                    "status": "FAILED",
                    "profile_id": None,
                    "message": str(e)
                })

        return {
            "total": len(items),
            "created": created_count,
            "already_assigned": assigned_count,
            "failed": failed_count,
            "results": results
        }

    def list_accounts_for_profile(self, profile_id: str) -> List[FarmAccount]:
        """Return all farm accounts bound to the given profile."""
        return self.storage.list_accounts(profile_id=profile_id)

    @staticmethod
    def _login_key(username: Optional[str]) -> str:
        """What makes a login the same. The bot logs in with the user name alone (no server, no login type).
        Mail addresses ignore upper case; for plain names the game's rule is not known, so they must be equal."""
        name = str(username or "").strip()
        return name.casefold() if "@" in name else name

    def _refuse_used_login(self, username: Optional[str], account_id: Optional[str] = None) -> None:
        """Two accounts with one login would play the same city. Every phone counts, not only this profile."""
        key = self._login_key(username)
        if key and any(a.id != account_id and self._login_key(a.username) == key for a in self.storage.list_accounts()):
            raise ValueError("Tên đăng nhập này đã được dùng cho một tài khoản khác trong app. "
                             "Mỗi tài khoản cần một tên đăng nhập riêng.")

    def add_farm_account(
        self,
        profile_id: str,
        account_name: str,
        username: str,
        password_plain: str,
        server: Optional[str] = None,
        coord_x: Optional[str] = None,
        coord_y: Optional[str] = None,
    ) -> FarmAccount:
        """Add an encrypted farm account to a profile. ValueError when the login is already used."""
        self._refuse_used_login(username)
        return self.storage.create_account(
            profile_id=profile_id,
            account_name=account_name,
            username=username,
            plain_password=password_plain,
            server=server,
            coord_x=coord_x,
            coord_y=coord_y,
        )

    def update_farm_account(
        self,
        account_id: str,
        account_name: Optional[str] = None,
        username: Optional[str] = None,
        new_password_plain: Optional[str] = None,
        is_active: Optional[bool] = None,
        server: Optional[str] = None,
        coord_x: Optional[str] = None,
        coord_y: Optional[str] = None,
    ) -> Optional[FarmAccount]:
        """Update account metadata and/or password. ValueError when the login is changed to a used one."""
        acc = self.storage.get_account(account_id)
        if not acc:
            return None

        # Duplicates saved by older versions can still be edited as long as their login stays the same.
        if username is not None and self._login_key(username) != self._login_key(acc.username):
            self._refuse_used_login(username, account_id)
            acc.city_level, acc.city_level_at = None, 0.0        # another login is another city
            if (coord_x, coord_y) in ((None, None), (acc.coord_x or "", acc.coord_y or "")):
                coord_x = coord_y = ""
            acc.alliance, acc.alliance_at, acc.alliance_join = None, 0.0, None
            self._place_doubts.pop((account_id, "coords"), None)
            self._place_doubts.pop((account_id, "alliance"), None)
            acc.troop_check = None
            acc.city_stage = acc.city_progress = None
            self._level_doubts.pop(account_id, None)
            from aoz_desktop.runtime.run_conditions import RunLedger
            RunLedger(self.storage, account_id).clear()
            from monster_auto import MonsterLedger
            MonsterLedger(self.storage, account_id).clear()
        if account_name is not None:
            acc.account_name = account_name
        if username is not None:
            acc.username = username
        if is_active is not None:
            acc.is_active = is_active
        if new_password_plain is not None:
            acc.encrypted_password = self.storage.encrypt_password(new_password_plain)
        if server is not None:
            acc.server = server.strip() if isinstance(server, str) else server
        typed = [new.strip() for new in (coord_x, coord_y) if isinstance(new, str)]
        if any(new != (old or "") for new, old in zip(typed, (acc.coord_x, acc.coord_y))):
            acc.coords_at = 0.0
        if coord_x is not None:
            acc.coord_x = coord_x.strip() if isinstance(coord_x, str) else coord_x
        if coord_y is not None:
            acc.coord_y = coord_y.strip() if isinstance(coord_y, str) else coord_y
        
        return self.storage.save_account(acc)

    def set_account_creation_pending(self, account_id: str, pending: bool) -> FarmAccount:
        """Tick/untick "Chua tao". Locked once the game account exists, so it can never be created twice."""
        acc = self.storage.get_account(account_id)
        if not acc:
            raise ValueError("Không tìm thấy tài khoản.")
        if acc.creation_state in ("OPENING", "CREATED"):
            raise ValueError("Tài khoản này đã được tạo trong game, không thể đánh dấu 'Chưa tạo' lại.")
        if pending and acc.resource_snapshot:
            raise ValueError("Tài khoản này đã từng chạy trong game nên không thể đánh dấu 'Chưa tạo'.")
        acc.creation_state = "PENDING" if pending else ""
        return self.storage.save_account(acc)

    def advance_account_creation(self, account_id: str, state: str) -> Optional[FarmAccount]:
        """Runtime-only transition PENDING -> OPENING -> CREATED; never goes backwards."""
        order = ("", "PENDING", "OPENING", "CREATED")
        acc = self.storage.get_account(account_id)
        if not acc or order.index(state) <= order.index(acc.creation_state):
            return acc
        acc.creation_state = state
        return self.storage.save_account(acc)

    MAX_CITY_LEVEL = 40
    LEVEL_JUMP = 3                   # a rise bigger than this must be seen twice, a fall three times ...
    LEVEL_AGAIN_S = 600.0            # ... at least this long apart (one bad picture must not decide)

    def record_city_level(self, account_id: str, level: Any, now: Optional[float] = None) -> bool:
        """Save the Main Hall level of an account whose city name was confirmed. True when it was accepted.

        A level never falls in game, so a lower reading means that this one or the saved one was misread:
        the saved one stays until the same lower level was read three times.
        """
        acc = self.storage.get_account(account_id)
        if (not acc or not isinstance(level, int) or isinstance(level, bool)
                or not 1 <= level <= self.MAX_CITY_LEVEL):
            return False
        now = time.time() if now is None else now
        old = acc.city_level
        if old is not None and not 0 <= level - old <= self.LEVEL_JUMP:
            doubt = self._level_doubts.get(account_id)
            if not doubt or doubt["level"] != level:
                doubt = self._level_doubts[account_id] = {"level": level, "times": 1, "at": now}
            elif now - doubt["at"] >= self.LEVEL_AGAIN_S:
                doubt["times"], doubt["at"] = doubt["times"] + 1, now
            if doubt["times"] < (2 if level > old else 3):
                return False
        self._level_doubts.pop(account_id, None)
        acc.city_level, acc.city_level_at = level, now
        self.storage.save_account(acc)
        return True

    def record_city_place(self, account_id: str, coords: Optional[tuple] = None, alliance: Optional[str] = None,
                          now: Optional[float] = None) -> bool:
        """Save where the city stands and its alliance, read in game. True when the saved value is this one now.

        The first reading is taken at once. A reading that differs from the saved value (typed in by the user or
        read before) replaces it when the next reading says the same.
        """
        from own_city import same_alliance
        acc = self.storage.get_account(account_id)
        if not acc:
            return False
        now = time.time() if now is None else now

        def accepted(what, new, old, same) -> bool:
            key = (account_id, what)
            if old is None or same or self._place_doubts.get(key) == new:
                self._place_doubts.pop(key, None)
                return True
            self._place_doubts[key] = new
            return False

        done = True
        if coords is not None:
            new = (str(coords[0]), str(coords[1]))
            old = (acc.coord_x, acc.coord_y) if acc.coord_x and acc.coord_y else None
            if accepted("coords", new, old, new == old):
                (acc.coord_x, acc.coord_y), acc.coords_at = new, now
            else:
                done = False
        if alliance is not None:
            same = acc.alliance is not None and same_alliance(alliance, acc.alliance)
            # The approval the user is waiting for needs no second reading.
            join = acc.alliance_join or {}
            expected = bool(alliance) and join.get("state") == "REQUESTED" and same_alliance(alliance, join.get("tag") or "")
            if accepted("alliance", alliance, acc.alliance, same or expected):
                acc.alliance, acc.alliance_at = acc.alliance if same else alliance, now
                if acc.alliance:
                    acc.alliance_join = None             # in an alliance: nothing left to join
            else:
                done = False
        self.storage.save_account(acc)
        return done

    # -- joining an alliance, asked for on the dashboard (alliance_join.py) ----------------------------------

    ALLIANCE_JOIN_LEVEL = 8                  # user rule 2027-01-02: smaller cities stay out of an alliance
    ALLIANCE_JOIN_TRIES = 3

    def request_alliance_join(self, account_id: str, tag: str = "", now: Optional[float] = None) -> str:
        """Join at the next login; tag '' = quick join. Returns the reason when it is refused, else ''."""
        from alliance_join import valid_tag
        acc = self.storage.get_account(account_id)
        if not acc:
            return "Không tìm thấy tài khoản."
        if acc.alliance:
            return f"Tài khoản đã ở trong liên minh {acc.alliance}."
        tag = (tag or "").strip()
        if tag and not valid_tag(tag):
            return "Tên viết tắt của liên minh gồm đúng 3 ký tự, chỉ chữ không dấu và số."
        acc.alliance_join = {"tag": tag, "state": "PENDING", "message": "", "tries": 0,
                             "at": time.time() if now is None else now}
        self.storage.save_account(acc)
        return ""

    def cancel_alliance_join(self, account_id: str) -> bool:
        acc = self.storage.get_account(account_id)
        if not acc:
            return False
        acc.alliance_join = None
        self.storage.save_account(acc)
        return True

    def alliance_join_due(self, account_id: str) -> Optional[Dict[str, Any]]:
        """The wish of the user when it is to be carried out now; None when there is none or the city is too small."""
        acc = self.storage.get_account(account_id)
        join = acc.alliance_join if acc else None
        if not join or join.get("state") != "PENDING" or acc.alliance:
            return None
        return join if (acc.city_level or 0) >= self.ALLIANCE_JOIN_LEVEL else None

    def note_alliance_join(self, account_id: str, wish: Dict[str, Any], state: str, message: str,
                           now: Optional[float] = None) -> str:
        """Save what came of it and return the saved state. A wish changed or cancelled meanwhile is left alone."""
        acc = self.storage.get_account(account_id)
        now = time.time() if now is None else now
        if not acc:
            return state
        if state in ("JOINED", "MEMBER"):                # true whatever the user typed meanwhile
            tag = (wish.get("tag") or "") if state == "JOINED" else ""
            acc.alliance, acc.alliance_at = tag or None, now if tag else 0.0
            self._place_doubts.pop((account_id, "alliance"), None)
            # After a quick join the name is not known before the next look at the player page.
            acc.alliance_join = None if acc.alliance else {"tag": "", "state": "JOINED", "message": message, "tries": 0, "at": now}
            self.storage.save_account(acc)
            return "JOINED"
        join = acc.alliance_join
        if not join or join.get("at") != wish.get("at"):
            return state
        tries = int(join.get("tries") or 0) + 1
        if state == "FAILED" and tries < self.ALLIANCE_JOIN_TRIES:
            state = "PENDING"                            # tried again at the next login
        acc.alliance_join = {**join, "state": state, "message": message, "tries": tries, "done_at": now}
        self.storage.save_account(acc)
        return state

    # -- two script templates, one for the first levels and one for later (services/stages.py) ----------------

    @property
    def stages(self):
        if self._stages is None:
            from aoz_desktop.services.script_service import ScriptService
            from aoz_desktop.services.stages import StageBook
            self._stages = StageBook(self.storage, ScriptService(self.storage))
        return self._stages

    def stage_view(self, account_id: str) -> Dict[str, Any]:
        """{"stage": "EARLY"|"STEADY"|None, "level": int|None, "text": str}; None = no script with a level range."""
        return self.stages.view(account_id)

    def script_wait_reason(self, profile_id: str, account_id: str, script_id: str) -> Optional[str]:
        """Why a script with a level range does not run for this account now, e.g. "Chờ cấp 13, hiện cấp 9"."""
        return self.stages.wait_reason(profile_id, account_id, script_id)

    # City Development is over after this many runs in a row without any icon, spread over this long.
    EMPTY_RUNS_NEEDED = 3
    EMPTY_RUNS_SPAN_S = 6 * 3600.0
    EMPTY_RUN_GAP_S = EMPTY_RUNS_SPAN_S / (EMPTY_RUNS_NEEDED - 1)
    MIN_VIEWS = 10                   # a scan of fewer views did not see the whole city (a full one has about 23)
    STALLED_AFTER_S = 3 * 86400.0    # icons left but nothing could be done: tell the user

    def city_progress(self, account_id: str) -> Dict[str, Any]:
        return dict(getattr(self.storage.get_account(account_id), "city_progress", None) or {})

    @staticmethod
    def expansion_over(state: Dict[str, Any]) -> bool:
        """Main Hall at the target AND the plot it opened is taken. Before 2027-01-01 only the first half was
        remembered (expansion_done without last_plot): those cities are looked at once more."""
        return bool(state.get("expansion_done") and state.get("last_plot"))

    def city_development_due(self, account_id: str) -> bool:
        """False when City Development finished and nothing new was opened since.

        After the last Main Hall upgrade nothing announces new work, so it runs until enough empty runs
        prove the city is done; they are spaced out instead of repeated every cycle.
        """
        state = self.city_progress(account_id)
        now = time.time()
        if self.expansion_over(state) and now >= float(state.get("hall_done_at") or 0):
            last = state.get("empty_last_at")
            return last is None or not 0 <= now - last < self.EMPTY_RUN_GAP_S
        return bool(state.get("development_due", True))

    def city_task_done(self, account_id: str, task_key: str) -> bool:
        state = self.city_progress(account_id)
        if task_key == "city_expansion_task":
            return self.expansion_over(state)
        return task_key == "city_development_task" and bool(state.get("development_done"))

    def restart_city_task(self, account_id: str, task_key: str) -> bool:
        """The user wants a finished task to work again on this account."""
        acc = self.storage.get_account(account_id)
        if not acc or task_key not in ("city_expansion_task", "city_development_task"):
            return False
        state = dict(acc.city_progress or {})
        drop = ["development_done", "empty_runs", "empty_since", "empty_last_at", "stalled_since", "stalled_told",
                "retired_scripts"]
        if task_key == "city_expansion_task":
            drop += ["expansion_done", "last_plot", "hall_done_at", "target_pressed", "no_plan_told",
                     "side_job_until", "side_wait_until", "side_memory"]
        for key in drop:
            state.pop(key, None)
        state["development_due"] = True
        acc.city_progress = state
        self.storage.save_account(acc)
        return True

    def mark_script_retired(self, account_id: str, script_id: str) -> None:
        acc = self.storage.get_account(account_id)
        if acc:
            state = dict(acc.city_progress or {})
            state["retired_scripts"] = sorted({*state.get("retired_scripts", []), script_id})
            acc.city_progress = state
            self.storage.save_account(acc)

    def _record_development(self, state: Dict[str, Any], completed: bool, payload: Dict[str, Any], now: float) -> List[str]:
        """Life cycle of City Development once the expansion and its last Main Hall upgrade are over."""
        if not self.expansion_over(state) or state.get("development_done") or now < float(state.get("hall_done_at") or 0):
            return []
        worked = sum(int(payload.get(k) or 0) for k in ("repaired", "cleared", "built", "free_upgrades")) > 0
        empty = completed and not worked and payload.get("icons") == 0 and int(payload.get("views") or 0) >= self.MIN_VIEWS
        if worked or empty:
            state.pop("stalled_since", None)
            state.pop("stalled_told", None)
        if empty:
            state["empty_runs"] = int(state.get("empty_runs") or 0) + 1
            state.setdefault("empty_since", now)
            state["empty_last_at"] = now
            if state["empty_runs"] >= self.EMPTY_RUNS_NEEDED and now - state["empty_since"] >= self.EMPTY_RUNS_SPAN_S:
                state["development_done"] = True
                return ["development_done"]
            return []
        if completed:                # a run that broke off saw only a part: it proves nothing either way
            for key in ("empty_runs", "empty_since", "empty_last_at"):
                state.pop(key, None)
        if not worked:
            state.setdefault("stalled_since", now)
            if now - state["stalled_since"] >= self.STALLED_AFTER_S and not state.get("stalled_told"):
                state["stalled_told"] = True
                return ["development_stalled"]
        return []

    @staticmethod
    def _keep_side_job(state: Dict[str, Any], payload: Dict[str, Any], now: float) -> None:
        """The build team's filler job (side_upgrade): when it ends, when to look again, what the last search saw."""
        for key in ("side_job_until", "side_wait_until"):
            if float(payload.get(key) or 0) > now:
                state[key] = float(payload[key])
            else:
                state.pop(key, None)
        if payload.get("side_memory"):
            state["side_memory"] = payload["side_memory"]

    def note_copy_floors(self, account_id: str, floors: Dict[str, int]) -> None:
        """Level of the lowest copy of each building type, for the next Building Upgrade of this account."""
        acc = self.storage.get_account(account_id)
        state = dict(getattr(acc, "city_progress", None) or {})
        if acc and floors and floors != state.get("copy_floors"):
            state["copy_floors"] = dict(floors)
            acc.city_progress = state
            self.storage.save_account(acc)

    def record_city_progress(self, account_id: str, task_key: str, success: bool, result_type: str,
                             payload: Dict[str, Any], next_wake_at: Optional[float] = None) -> List[str]:
        """Remember what City Expansion / City Development reached. Returns the milestones to tell the user:
        expansion_done, no_plan, development_done, development_stalled (each reported once)."""
        acc = self.storage.get_account(account_id)
        if not acc:
            return []
        now = time.time()
        if payload.get("side_only"):         # only looked for work for an idle build team: says nothing about the expansion
            state = dict(acc.city_progress or {})
            self._keep_side_job(state, payload, now)
            if state != (acc.city_progress or {}):
                acc.city_progress = state
                self.storage.save_account(acc)
            return []
        events: List[str] = []
        state = {"development_due": True, "hall_building": False, **(acc.city_progress or {})}
        if task_key == "city_development_task":
            if success and result_type == "COMPLETED":
                state["development_due"] = False
            events = self._record_development(state, bool(success and result_type == "COMPLETED"), payload, now)
        else:
            if payload.get("target_pressed"):
                state["target_pressed"] = True
            elif "target_pressed" in payload:
                state.pop("target_pressed", None)
            self._keep_side_job(state, payload, now)
            if "tap_points" in payload:          # which tap opened the right building after 'Chuyen tiep'
                if payload["tap_points"]:
                    state["tap_points"] = dict(payload["tap_points"])
                else:
                    state.pop("tap_points", None)
            if payload.get("target_reached") and not self.expansion_over(state):
                state["expansion_done"] = state["last_plot"] = True
                state["hall_done_at"] = float(next_wake_at or 0) if payload.get("hall_building") else 0.0
                events.append("expansion_done")
            if success and result_type == "NO_RESCUE_PLAN" and not self.expansion_over(state):
                if not state.get("no_plan_told"):
                    state["no_plan_told"] = True
                    events.append("no_plan")
            elif success:
                state.pop("no_plan_told", None)
            count = lambda *keys: sum(int(payload.get(k) or 0) for k in keys)
            plots = count("battles_won", "battles_skipped")
            hall_done = count("hall_upgraded") > 0
            # There is one build queue: anything new started, or an idle queue, means the earlier upgrade is over.
            queue_moved = count("upgrades", "free_finishes") + plots > 0 or (success and result_type != "OUT_OF_SPEEDUPS")
            if state["hall_building"] and queue_moved:
                hall_done, state["hall_building"] = True, False
            state["hall_building"] = state["hall_building"] or bool(payload.get("hall_building"))
            state["development_due"] = state["development_due"] or plots > 0 or hall_done
            if plots > 0:                    # new land: what an earlier look at the whole city found no longer holds
                for key in ("development_done", "empty_runs", "empty_since", "empty_last_at"):
                    state.pop(key, None)
            if hall_done and state.get("side_memory"):       # buildings that waited for the Main Hall may go on
                state["side_memory"] = {**state["side_memory"], "skip": {}}
        if state != acc.city_progress:
            acc.city_progress = state
            self.storage.save_account(acc)
        return events

    def delete_farm_account(self, account_id: str) -> bool:
        """Delete a farm account."""
        return self.storage.delete_account(account_id)

    def update_account_resources(self, account_id: str, resources: Dict[str, Any]) -> Optional[FarmAccount]:
        """Persist structured resource snapshot for farm account."""
        return self.storage.update_account_resources(account_id, resources)

    def get_account_resources(self, account_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve structured resource snapshot for farm account."""
        return self.storage.get_account_resources(account_id)

    def select_dashboard_account(self, profile_id: str, account_id: str) -> Optional[Profile]:
        """Select target account for Dashboard display and manual run without triggering in-game switch."""
        profile = self.storage.get_profile(profile_id)
        if not profile:
            return None
        accounts = self.list_accounts_for_profile(profile_id)
        acc_ids = {a.id for a in accounts}
        if account_id not in acc_ids:
            raise ValueError(f"Account '{account_id}' does not belong to profile '{profile_id}'.")
        profile.selected_account_id = account_id
        return self.storage.save_profile(profile)

    def get_selected_dashboard_account(self, profile_id: str) -> Optional[FarmAccount]:
        """Return currently selected Dashboard account for profile, defaulting to first active account."""
        profile = self.storage.get_profile(profile_id)
        accounts = self.list_accounts_for_profile(profile_id)
        if not accounts:
            return None
        acc_dict = {a.id: a for a in accounts}
        sel_id = getattr(profile, "selected_account_id", None) if profile else None
        if sel_id and sel_id in acc_dict:
            return acc_dict[sel_id]
        return next((a for a in accounts if getattr(a, "is_active", False)), accounts[0])

    # --- Profile Override Management ---

    def get_profile_override(
        self, profile_id: str, script_id: str
    ) -> Optional[ProfileScriptOverride]:
        """Retrieve override for a profile on a specific script."""
        return self.storage.get_profile_override(profile_id, script_id)

    def set_profile_script_toggle(
        self,
        profile_id: str,
        script_id: str,
        enabled: bool,
        priority_index: int = 0
    ) -> ProfileScriptOverride:
        """Enable or disable a script specifically for a profile."""
        override = self.storage.get_profile_override(profile_id, script_id)
        if not override:
            override = ProfileScriptOverride(
                profile_id=profile_id,
                script_id=script_id,
                enabled=enabled,
                priority_index=priority_index,
                task_overrides={}
            )
        else:
            override.enabled = enabled
            override.priority_index = priority_index
        return self.storage.save_profile_override(override)

    def set_profile_schedule_override(
        self,
        profile_id: str,
        script_id: str,
        schedule_mode: str,
        schedule_config: Optional[Dict[str, Any]] = None
    ) -> ProfileScriptOverride:
        """Set custom schedule override for a profile on a specific script."""
        from aoz_desktop.services.script_service import normalize_schedule
        norm_mode, norm_cfg = normalize_schedule(schedule_mode, schedule_config)
        override = self.storage.get_profile_override(profile_id, script_id)
        if not override:
            override = ProfileScriptOverride(
                profile_id=profile_id,
                script_id=script_id,
                enabled=True,
                priority_index=0,
                schedule_mode=norm_mode,
                schedule_config=norm_cfg,
                task_overrides={}
            )
        else:
            override.schedule_mode = norm_mode
            override.schedule_config = norm_cfg
        return self.storage.save_profile_override(override)

    def reset_profile_schedule_override(
        self,
        profile_id: str,
        script_id: str
    ) -> Optional[ProfileScriptOverride]:
        """Reset profile schedule override so it falls back to script default."""
        override = self.storage.get_profile_override(profile_id, script_id)
        if not override:
            return None
        override.schedule_mode = None
        override.schedule_config = None
        return self.storage.save_profile_override(override)

    def delete_profile_override(self, profile_id: str, script_id: str) -> bool:
        """Delete profile override entirely."""
        return self.storage.delete_profile_override(profile_id, script_id)

    def list_profile_overrides(
        self, profile_id: Optional[str] = None, script_id: Optional[str] = None
    ) -> List[ProfileScriptOverride]:
        """List profile overrides, optionally filtered by profile or script."""
        return self.storage.list_profile_overrides(profile_id=profile_id, script_id=script_id)

    def get_profile_default_scripts(self, profile_id: str) -> List[ProfileScriptOverride]:
        """Return list of default script overrides for the given profile."""
        if not hasattr(self, "storage") or not self.storage:
            return []
        overrides = self.storage.list_profile_overrides(profile_id=profile_id)
        res = [o for o in overrides if o.profile_id == profile_id]
        res.sort(key=lambda o: getattr(o, "priority_index", 0))
        return res

    # --- Effective Schedule Resolution (Section 22) ---

    def resolve_effective_schedule(
        self, account_id: Optional[str], script_id: str
    ) -> Dict[str, Any]:
        """
        Canonical Effective Schedule Resolution (Section 22).
        Delegates to ScriptService canonical resolution logic.
        """
        from aoz_desktop.services.script_service import ScriptService
        return ScriptService(self.storage).resolve_effective_schedule(account_id, script_id)

    def get_script_usage(self, script_id: str) -> Dict[str, Any]:
        """
        Calculate all profiles and accounts currently using the script.
        Delegates to ScriptService.
        """
        from aoz_desktop.services.script_service import ScriptService
        return ScriptService(self.storage).get_script_usage(script_id)

