"""
Phase 1 Test: Connect → focus → capture → save screenshot.

Muc dich:
  - Xac minh co ket noi LDPlayer duoc khong
  - Xac minh kich thuoc screenshot
  - Xac minh screenshot co include title bar khong

Cach chay:
  1. Mo LDPlayer 9, vao game
  2. Chay: python phase1_test.py
  3. Theo doi ket qua

Luu y: Khong click game, khong OCR, khong navigation.
"""

import sys
import time


def test_adapter(adapter_class, adapter_kwargs=None):
    """Test mot adapter cu the."""
    print(f"\n=== Test {adapter_class.__name__} ===")

    # 1. Tao adapter
    print("\n[1] Tao adapter...")
    try:
        adapter = adapter_class(**(adapter_kwargs or {}))
        print(f"    OK: {adapter_class.__name__} created")
    except Exception as e:
        print(f"    FAIL: {e}")
        return False

    # 2. Connect
    print("\n[2] Connecting...")
    try:
        adapter.connect()
        print("    OK: Connected")
    except Exception as e:
        print(f"    FAIL: {e}")
        return False

    # 3. Focus
    print("\n[3] Focusing window...")
    try:
        adapter.focus()
        time.sleep(0.5)
        print("    OK: Focused")
    except Exception as e:
        print(f"    FAIL: {e}")
        return False

    # 4. Window rect
    print("\n[4] Window rectangle:")
    try:
        rect = adapter.get_window_rect()
        print(f"    left={rect[0]}, top={rect[1]}, width={rect[2]}, height={rect[3]}")
    except Exception as e:
        print(f"    FAIL: {e}")

    # 5. Screenshot size
    print("\n[5] Screenshot size:")
    try:
        size = adapter.get_screenshot_size()
        print(f"    width={size[0]}, height={size[1]}")
    except Exception as e:
        print(f"    FAIL: {e}")

    # 6. Capture
    print("\n[6] Capturing screenshot...")
    try:
        img = adapter.capture()
        print(f"    OK: shape={img.shape}, dtype={img.dtype}")
    except Exception as e:
        print(f"    FAIL: {e}")
        return False

    # 7. Save
    filename = f"test_screenshot_{int(time.time())}.png"
    print(f"\n[7] Saving to {filename}...")
    try:
        import cv2

        img_bgr = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
        cv2.imwrite(filename, img_bgr)
        print(f"    OK: Saved")
    except Exception as e:
        print(f"    FAIL: {e}")
        return False

    # 8. Phan tich
    print("\n[8] Phan tich:")
    print(f"    Window size: {rect[2]}x{rect[3]}")
    print(f"    Screenshot size: {size[0]}x{size[1]}")

    # Kiem tra co include title bar khong
    if size[1] > rect[3]:
        print("    >>> Screenshot CAO hon window -> co the include title bar")
        print(f"    >>> Title bar height: {size[1] - rect[3]} px")
    elif size[1] == rect[3]:
        print("    >>> Screenshot CUNG chieu cao window -> OK, khong co title bar")
    else:
        print("    >>> Screenshot NGAN hon window -> co the da crop")

    print(f"\n=== {adapter_class.__name__} Test Complete ===")
    return True


def main():
    print("=== Phase 1: Emulator Connection Test ===")
    print()
    print("Yeu cau: LDPlayer 9 dang mo, game dang chay")
    print()

    # Chon emulator
    print("Chon emulator:")
    print("  1. BlueStacks (hien tai)")
    print("  2. LDPlayer 9")
    print()

    choice = input("Lua chon (1/2): ").strip()

    if choice == "1":
        from emulator_adapter import BlueStacksAdapter
        success = test_adapter(BlueStacksAdapter)

    elif choice == "2":
        from ldplayer_adapter import LDPlayerAdapter

        print("\nLDPlayer connection options:")
        print("  1. De trong (tim window theo title 'LDPlayer')")
        print("  2. Nhap process name (e.g. dnplayer.exe)")
        print()

        ld_choice = input("Lua chon (1/2): ").strip()

        if ld_choice == "2":
            proc = input("Process name (e.g. dnplayer.exe): ").strip()
            success = test_adapter(LDPlayerAdapter, {"process_name": proc})
        else:
            success = test_adapter(LDPlayerAdapter)

    else:
        print("Lua chon khong hop le")
        return

    # Huong dan sau test
    if success:
        print("\n>>> NEXT STEPS:")
        print("  1. Kiem tra file test_screenshot_*.png da tao")
        print("  2. Xac nhan kich thuoc screenshot")
        print("  3. Neu screenshot co title bar → can crop trong adapter")
        print("  4. Neu screenshot OK → tien hanh Phase 2")
    else:
        print("\n>>> TROUBLE:")
        print("  1. Kiem tra LDPlayer dang mo")
        print("  2. Kiem tra process name (Task Manager → Details)")
        print("  3. Thu chon option khac")


if __name__ == "__main__":
    main()
