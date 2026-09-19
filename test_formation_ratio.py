"""
Test Formation Ratio Module - Automated tests for formation_ratio.py.

Tests cover:
- calculate_fleet_ratio: boundary cases, valid ranges, error cases
- apply_formation_ratio: adapter call ordering, exception handling, sleep calls
- Integration: fleet_count -> ratio -> apply pathway

Usage:
    python test_formation_ratio.py
"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from formation_ratio import calculate_fleet_ratio, apply_formation_ratio


# ============================================================
# MOCK ADAPTER
# ============================================================

class MockAdapter:
    """Minimal mock adapter that tracks calls in ordered lists."""

    def __init__(self):
        self.click_log = []
        self.android_long_press_log = []
        self.android_input_text_log = []
        self.android_keyevent_log = []
        # Ordered call record so we can verify sequence
        self.call_order = []

    def click(self, x, y):
        self.click_log.append((x, y))
        self.call_order.append(("click", x, y))

    def android_long_press(self, x, y, duration_ms=1800):
        self.android_long_press_log.append((x, y, duration_ms))
        self.call_order.append(("long_press", x, y, duration_ms))

    def android_input_text(self, text):
        self.android_input_text_log.append(text)
        self.call_order.append(("input_text", text))

    def android_keyevent(self, keycode):
        self.android_keyevent_log.append(keycode)
        self.call_order.append(("keyevent", keycode))


class ExplodingAdapter:
    """Adapter that raises an exception on every call."""

    def click(self, x, y):
        raise RuntimeError("Simulated adapter failure")

    def android_long_press(self, x, y, duration_ms=1800):
        raise RuntimeError("Simulated adapter failure")

    def android_input_text(self, text):
        raise RuntimeError("Simulated adapter failure")

    def android_keyevent(self, keycode):
        raise RuntimeError("Simulated adapter failure")


# ============================================================
# HELPERS
# ============================================================

def no_sleep(seconds):
    """No-op sleep for tests - fast and trackable."""
    pass


class TrackingSleep:
    """Sleep callable that counts invocations."""

    def __init__(self):
        self.call_count = 0
        self.durations = []

    def __call__(self, seconds):
        self.call_count += 1
        self.durations.append(seconds)


# ============================================================
# TESTS: calculate_fleet_ratio
# ============================================================

def test_calc_none_returns_none():
    """fleet_count=None -> None (full troops, no adjustment)."""
    print("Test calc_none_returns_none")
    result = calculate_fleet_ratio(None)
    ok = result is None
    print(f"  calculate_fleet_ratio(None) = {result!r}  expected None: {ok}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_calc_1_returns_none():
    """fleet_count=1 -> None (single fleet = full troops)."""
    print("Test calc_1_returns_none")
    result = calculate_fleet_ratio(1)
    ok = result is None
    print(f"  calculate_fleet_ratio(1) = {result!r}  expected None: {ok}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_calc_0_raises():
    """fleet_count=0 -> ValueError."""
    print("Test calc_0_raises")
    try:
        calculate_fleet_ratio(0)
        print("  ERROR: Expected ValueError, got nothing")
        return False
    except ValueError as e:
        print(f"  ValueError: {e}")
        print("  Status: PASS")
        return True


def test_calc_minus1_raises():
    """fleet_count=-1 -> ValueError."""
    print("Test calc_minus1_raises")
    try:
        calculate_fleet_ratio(-1)
        print("  ERROR: Expected ValueError, got nothing")
        return False
    except ValueError as e:
        print(f"  ValueError: {e}")
        print("  Status: PASS")
        return True


def test_calc_11_raises():
    """fleet_count=11 -> ValueError."""
    print("Test calc_11_raises")
    try:
        calculate_fleet_ratio(11)
        print("  ERROR: Expected ValueError, got nothing")
        return False
    except ValueError as e:
        print(f"  ValueError: {e}")
        print("  Status: PASS")
        return True


def test_calc_2_returns_50():
    """fleet_count=2 -> 50."""
    print("Test calc_2_returns_50")
    result = calculate_fleet_ratio(2)
    ok = result == 50
    print(f"  calculate_fleet_ratio(2) = {result}  expected 50: {ok}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_calc_3_returns_33():
    """fleet_count=3 -> 33."""
    print("Test calc_3_returns_33")
    result = calculate_fleet_ratio(3)
    ok = result == 33
    print(f"  calculate_fleet_ratio(3) = {result}  expected 33: {ok}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_calc_4_returns_25():
    """fleet_count=4 -> 25."""
    print("Test calc_4_returns_25")
    result = calculate_fleet_ratio(4)
    ok = result == 25
    print(f"  calculate_fleet_ratio(4) = {result}  expected 25: {ok}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_calc_5_returns_20():
    """fleet_count=5 -> 20."""
    print("Test calc_5_returns_20")
    result = calculate_fleet_ratio(5)
    ok = result == 20
    print(f"  calculate_fleet_ratio(5) = {result}  expected 20: {ok}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_calc_6_returns_17():
    """fleet_count=6 -> 17 (round(100/6)=round(16.67)=17)."""
    print("Test calc_6_returns_17")
    result = calculate_fleet_ratio(6)
    ok = result == 17
    print(f"  calculate_fleet_ratio(6) = {result}  expected 17: {ok}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_calc_10_returns_10():
    """fleet_count=10 -> 10."""
    print("Test calc_10_returns_10")
    result = calculate_fleet_ratio(10)
    ok = result == 10
    print(f"  calculate_fleet_ratio(10) = {result}  expected 10: {ok}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


# ============================================================
# TESTS: apply_formation_ratio
# ============================================================

def test_apply_ratio_25_click_sequence():
    """ratio=25: verify click(131,600), 4x DEL(67), digits '2'(9), '5'(12), ENTER(66)."""
    print("Test test_apply_ratio_25_click_sequence")
    adapter = MockAdapter()
    result = apply_formation_ratio(adapter, 25, sleep_fn=no_sleep)

    ok_result = result is True
    ok_click = len(adapter.click_log) >= 1 and adapter.click_log[0] == (131, 600)
    
    # Verify keyevents: 4 DEL (67) + '2' (9) + '5' (12) + ENTER (66)
    expected_keys = [67, 67, 67, 67, 9, 12, 66]
    ok_keys = (adapter.android_keyevent_log == expected_keys)

    ok = ok_result and ok_click and ok_keys
    print(f"  return True: {ok_result}")
    print(f"  click(131,600): {ok_click}")
    print(f"  keyevents == {expected_keys}: {ok_keys} (got {adapter.android_keyevent_log})")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_apply_ratio_33_input_text():
    """ratio=33: verify 4x DEL(67), '3'(10), '3'(10), ENTER(66)."""
    print("Test test_apply_ratio_33_input_text")
    adapter = MockAdapter()
    apply_formation_ratio(adapter, 33, sleep_fn=no_sleep)
    expected_keys = [67, 67, 67, 67, 10, 10, 66]
    ok = (adapter.android_keyevent_log == expected_keys)
    print(f"  keyevents == {expected_keys}: {ok} (got {adapter.android_keyevent_log})")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_apply_exploding_adapter_returns_false():
    """Adapter raises exception -> apply_formation_ratio returns False."""
    print("Test apply_exploding_adapter_returns_false")
    adapter = ExplodingAdapter()
    result = apply_formation_ratio(adapter, 25, sleep_fn=no_sleep)
    ok = result is False
    print(f"  result is False: {ok}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_apply_sleep_called_multiple_times():
    """sleep_fn must be called multiple times during apply."""
    print("Test apply_sleep_called_multiple_times")
    adapter = MockAdapter()
    tracker = TrackingSleep()
    apply_formation_ratio(adapter, 25, sleep_fn=tracker)
    ok = tracker.call_count >= 4  # click sleep, lp sleep, text sleep, keyevent sleep
    print(f"  sleep_fn call count: {tracker.call_count}  (>= 4): {ok}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


# ============================================================
# INTEGRATION TESTS
# ============================================================

def test_integration_fleet4_ratio25_apply_called():
    """fleet_count=4 -> ratio=25 -> apply_formation_ratio called."""
    print("Test integration_fleet4_ratio25_apply_called")
    adapter = MockAdapter()
    ratio = calculate_fleet_ratio(4)
    ok_ratio = ratio == 25

    applied = False
    if ratio is not None:
        applied = apply_formation_ratio(adapter, ratio, sleep_fn=no_sleep)

    ok_applied = applied is True
    # 25 digits: '2' (9), '5' (12)
    ok_keys = (9 in adapter.android_keyevent_log and 12 in adapter.android_keyevent_log)

    ok = ok_ratio and ok_applied and ok_keys
    print(f"  ratio==25: {ok_ratio}")
    print(f"  applied True: {ok_applied}")
    print(f"  keyevents contains 9 and 12: {ok_keys}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_integration_fleet_none_no_apply():
    """fleet_count=None -> ratio=None -> apply NOT called."""
    print("Test integration_fleet_none_no_apply")
    adapter = MockAdapter()
    ratio = calculate_fleet_ratio(None)
    ok_ratio = ratio is None

    if ratio is not None:
        apply_formation_ratio(adapter, ratio, sleep_fn=no_sleep)

    ok_no_calls = len(adapter.call_order) == 0
    ok = ok_ratio and ok_no_calls
    print(f"  ratio is None: {ok_ratio}")
    print(f"  no adapter calls: {ok_no_calls}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_integration_fleet1_no_apply():
    """fleet_count=1 -> ratio=None -> apply NOT called."""
    print("Test integration_fleet1_no_apply")
    adapter = MockAdapter()
    ratio = calculate_fleet_ratio(1)
    ok_ratio = ratio is None

    if ratio is not None:
        apply_formation_ratio(adapter, ratio, sleep_fn=no_sleep)

    ok_no_calls = len(adapter.call_order) == 0
    ok = ok_ratio and ok_no_calls
    print(f"  ratio is None: {ok_ratio}")
    print(f"  no adapter calls: {ok_no_calls}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_dynamic_fleet_ratio_3_fleets():
    """3 fleets: Fleet 1 -> 33%, Fleet 2 -> 50%, Fleet 3 -> None (100% remaining)."""
    print("Test test_dynamic_fleet_ratio_3_fleets")
    r1 = calculate_fleet_ratio(fleet_count=3, current_fleet_index=1)
    r2 = calculate_fleet_ratio(fleet_count=3, current_fleet_index=2)
    r3 = calculate_fleet_ratio(fleet_count=3, current_fleet_index=3)

    ok1 = (r1 == 33)
    ok2 = (r2 == 50)
    ok3 = (r3 is None)

    print(f"  Fleet 1/3 (3 remaining): ratio={r1} expected 33: {ok1}")
    print(f"  Fleet 2/3 (2 remaining): ratio={r2} expected 50: {ok2}")
    print(f"  Fleet 3/3 (1 remaining): ratio={r3} expected None: {ok3}")

    ok = ok1 and ok2 and ok3
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_dynamic_fleet_ratio_4_fleets():
    """4 fleets: Fleet 1 -> 25%, Fleet 2 -> 33%, Fleet 3 -> 50%, Fleet 4 -> None."""
    print("Test test_dynamic_fleet_ratio_4_fleets")
    r1 = calculate_fleet_ratio(fleet_count=4, current_fleet_index=1)
    r2 = calculate_fleet_ratio(fleet_count=4, current_fleet_index=2)
    r3 = calculate_fleet_ratio(fleet_count=4, current_fleet_index=3)
    r4 = calculate_fleet_ratio(fleet_count=4, current_fleet_index=4)

    ok = (r1 == 25 and r2 == 33 and r3 == 50 and r4 is None)
    print(f"  r1={r1}, r2={r2}, r3={r3}, r4={r4} -> ok={ok}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_remaining_fleets_direct():
    """Direct remaining_fleets argument."""
    print("Test test_remaining_fleets_direct")
    r_3 = calculate_fleet_ratio(remaining_fleets=3)
    r_2 = calculate_fleet_ratio(remaining_fleets=2)
    r_1 = calculate_fleet_ratio(remaining_fleets=1)

    ok = (r_3 == 33 and r_2 == 50 and r_1 is None)
    print(f"  remaining 3: {r_3}, 2: {r_2}, 1: {r_1} -> ok={ok}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


def test_gather_sequential_dispatches_simulation():
    """Simulate GatherTask 3 dispatches tracking successful_dispatches."""
    print("Test test_gather_sequential_dispatches_simulation")
    fleet_count = 3
    adapter = MockAdapter()

    # Dispatch 1 (successful_dispatches = 0)
    current_index_1 = 0 + 1
    ratio_1 = calculate_fleet_ratio(fleet_count=fleet_count, current_fleet_index=current_index_1)
    apply_formation_ratio(adapter, ratio_1, sleep_fn=no_sleep)

    # Dispatch 2 (successful_dispatches = 1)
    current_index_2 = 1 + 1
    ratio_2 = calculate_fleet_ratio(fleet_count=fleet_count, current_fleet_index=current_index_2)
    apply_formation_ratio(adapter, ratio_2, sleep_fn=no_sleep)

    # Dispatch 3 (successful_dispatches = 2)
    current_index_3 = 2 + 1
    ratio_3 = calculate_fleet_ratio(fleet_count=fleet_count, current_fleet_index=current_index_3)
    if ratio_3 is not None:
        apply_formation_ratio(adapter, ratio_3, sleep_fn=no_sleep)

    ok = (
        ratio_1 == 33 and
        ratio_2 == 50 and
        ratio_3 is None and
        10 in adapter.android_keyevent_log and  # '3'
        12 in adapter.android_keyevent_log and  # '5'
        7 in adapter.android_keyevent_log       # '0'
    )
    print(f"  Sequence keyevents verified -> ok={ok}")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


# ============================================================
# TEST REGISTRY AND RUNNER
# ============================================================

TESTS = [
    # calculate_fleet_ratio tests
    ("calc_none_returns_none",          test_calc_none_returns_none),
    ("calc_1_returns_none",             test_calc_1_returns_none),
    ("calc_0_raises",                   test_calc_0_raises),
    ("calc_minus1_raises",              test_calc_minus1_raises),
    ("calc_11_raises",                  test_calc_11_raises),
    ("calc_2_returns_50",               test_calc_2_returns_50),
    ("calc_3_returns_33",               test_calc_3_returns_33),
    ("calc_4_returns_25",               test_calc_4_returns_25),
    ("calc_5_returns_20",               test_calc_5_returns_20),
    ("calc_6_returns_17",               test_calc_6_returns_17),
    ("calc_10_returns_10",              test_calc_10_returns_10),
    # dynamic fleet ratio tests (User requirement)
    ("dynamic_fleet_ratio_3_fleets",     test_dynamic_fleet_ratio_3_fleets),
    ("dynamic_fleet_ratio_4_fleets",     test_dynamic_fleet_ratio_4_fleets),
    ("remaining_fleets_direct",         test_remaining_fleets_direct),
    ("gather_sequential_dispatches_simulation", test_gather_sequential_dispatches_simulation),
    # apply_formation_ratio tests
    ("apply_ratio_25_click_sequence",   test_apply_ratio_25_click_sequence),
    ("apply_ratio_33_input_text",       test_apply_ratio_33_input_text),
    ("apply_exploding_adapter_returns_false", test_apply_exploding_adapter_returns_false),
    ("apply_sleep_called_multiple_times", test_apply_sleep_called_multiple_times),
    # Integration tests
    ("integration_fleet4_ratio25_apply_called", test_integration_fleet4_ratio25_apply_called),
    ("integration_fleet_none_no_apply",         test_integration_fleet_none_no_apply),
    ("integration_fleet1_no_apply",             test_integration_fleet1_no_apply),
]


def run_all_tests():
    """Run all registered tests and print summary."""
    results = []

    print("=" * 60)
    print("FORMATION RATIO TESTS")
    print("=" * 60)
    print()

    for name, func in TESTS:
        print("-" * 60)
        try:
            passed = func()
        except Exception as e:
            print(f"  EXCEPTION: {e}")
            passed = False
        results.append((name, passed))
        print()

    # Summary
    print("=" * 60)
    print("TEST SUMMARY")
    print("=" * 60)

    total_count = len(results)
    passed_count = sum(1 for _, p in results if p)

    for name, passed in results:
        status = "PASS" if passed else "FAIL"
        print(f"  {name}: {status}")

    print()
    print(f"Result: {passed_count}/{total_count} tests passed")
    print(f"Overall: {'ALL PASSED' if passed_count == total_count else 'SOME FAILED'}")

    sys.exit(0 if passed_count == total_count else 1)


if __name__ == "__main__":
    run_all_tests()
