"""
Formation Ratio Module - Shared utility for troop ratio adjustment on Formation screen.

Provides:
- calculate_fleet_ratio(fleet_count): Compute percentage ratio for N fleets.
- apply_formation_ratio(adapter, ratio_percent): Enter the ratio in the Formation screen input box.

Designed to be reusable by MonsterTask and GatherTask.
"""

import time
from typing import Optional


def calculate_fleet_ratio(
    fleet_count: Optional[int] = None,
    current_fleet_index: int = 1,
    remaining_fleets: Optional[int] = None,
) -> Optional[int]:
    """
    Calculate the troop ratio percentage to enter on Formation screen.

    Accounts for the game's troop pool:
    The percentage on screen applies to the CURRENT TROOPS REMAINING IN THE CITY.
    Therefore, to divide total troops evenly among N fleets:
    - Fleet 1 of N: remaining = N fleets   -> ratio = round(100 / N)%
    - Fleet 2 of N: remaining = N-1 fleets -> ratio = round(100 / (N-1))%
    ...
    - Final fleet (remaining = 1): takes 100% of remaining troops -> return None (no adjustment needed).

    Examples:
    - 3 fleets total:
      - Fleet 1 (3 remaining): round(100 / 3) = 33%
      - Fleet 2 (2 remaining): round(100 / 2) = 50%
      - Fleet 3 (1 remaining): None (full remaining troops, clicks Set Out directly)

    - 4 fleets total:
      - Fleet 1 (4 remaining): 25%
      - Fleet 2 (3 remaining): 33%
      - Fleet 3 (2 remaining): 50%
      - Fleet 4 (1 remaining): None (100%)

    Args:
        fleet_count: Total configured fleets to split troops across (e.g. 2 to 10).
        current_fleet_index: 1-based index of current fleet being dispatched (1, 2, ...).
        remaining_fleets: Directly specify remaining fleets (overrides fleet_count / fleet_index).

    Returns:
        Integer percentage [1..100] to enter, or None if no adjustment is needed (100% full troops).

    Raises:
        ValueError: If fleet_count <= 0 or > 10, or remaining_fleets <= 0 or > 10.
    """
    if remaining_fleets is not None:
        rem = remaining_fleets
    elif fleet_count is not None:
        if fleet_count <= 0 or fleet_count > 10:
            raise ValueError(f"fleet_count must be in [1, 10], got {fleet_count}")
        if current_fleet_index < 1:
            raise ValueError(f"current_fleet_index must be >= 1, got {current_fleet_index}")
        rem = fleet_count - current_fleet_index + 1
    else:
        return None

    if rem <= 0 or rem > 10:
        raise ValueError(f"remaining_fleets must be in [1, 10], got {rem}")

    if rem <= 1:
        return None

    ratio = int(round(100.0 / rem))
    return max(1, min(100, ratio))


DIGIT_KEYCODES = {
    '0': 7, '1': 8, '2': 9, '3': 10, '4': 11,
    '5': 12, '6': 13, '7': 14, '8': 15, '9': 16,
}


def apply_formation_ratio(
    adapter,
    ratio_percent: int,
    input_center: tuple = (131, 600),
    sleep_fn=time.sleep,
) -> bool:
    """
    Enter a troop ratio percentage into the Formation screen ratio input box.

    Mechanism (verified on LDPlayer live emulation):
    1. Tap input box to open text input bar.
    2. Clear existing digits using backspaces (KEYCODE_DEL = 67).
    3. Input target percentage digits using Android keycodes.
    4. Confirm with ENTER (KEYCODE_ENTER = 66).

    Args:
        adapter:       Emulator adapter with click/android_keyevent methods.
        ratio_percent: Integer percentage value to enter (e.g. 33 for 33%).
        input_center:  (cx, cy) pixel coordinates of the ratio input box center.
                       Default: (131, 600) per Formation screen layout.
        sleep_fn:      Callable used for sleep (injectable for tests).

    Returns:
        True on success, False if an exception occurs.
    """
    cx, cy = input_center
    try:
        # 1. Tap input box to open text input bar
        adapter.click(cx, cy)
        sleep_fn(0.4)

        # 2. Clear existing digits with backspaces (KEYCODE_DEL = 67)
        for _ in range(4):
            adapter.android_keyevent(67)
            sleep_fn(0.1)

        # 3. Type digits using Android keycodes (immune to IME candidate filtering)
        digits = str(int(ratio_percent))
        for d in digits:
            code = DIGIT_KEYCODES.get(d)
            if code is not None:
                adapter.android_keyevent(code)
                sleep_fn(0.1)

        # 4. Confirm with ENTER
        adapter.android_keyevent(66)
        sleep_fn(0.5)

        return True
    except Exception as e:  # pylint: disable=broad-except
        print(f"[formation_ratio] apply_formation_ratio failed: {e}")
        return False

