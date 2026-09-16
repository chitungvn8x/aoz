"""
Capture NO_TROOPS_AVAILABLE Recruit button template.

Run this script while the Formation screen with Recruit button is visible.
The human must prepare the screen manually before running.

Usage:
    python capture_no_troops_template.py
"""
import os
import sys
import cv2
import numpy as np
import pickle

sys.path.insert(0, os.path.dirname(__file__))
from ldplayer_adapter import LDPlayerAdapter


def main():
    print("=" * 60)
    print("NO_TROOPS_AVAILABLE Recruit Button Capture")
    print("=" * 60)
    print()
    print("Prerequisites:")
    print("  1. LDPlayer running with Farm_1")
    print("  2. Formation screen visible with Recruit button")
    print("  3. Do NOT click anything on the formation screen")
    print()

    adapter = LDPlayerAdapter()
    adapter.connect()

    print("Capturing screen...")
    screenshot = adapter.capture_game_area()
    h, w = screenshot.shape[:2]
    print(f"  Captured: {w}x{h}")

    # Save full screenshot for reference
    debug_dir = os.path.join(os.path.dirname(__file__), "debug")
    os.makedirs(debug_dir, exist_ok=True)
    full_path = os.path.join(debug_dir, "no_troops_full_capture.png")
    cv2.imwrite(full_path, screenshot)
    print(f"  Full screenshot saved: {full_path}")

    # Recruit button is approximately in the center of the Formation screen
    # For 400x652, center is (200, 326)
    # Recruit button is typically a small button ~80x30 pixels
    # Estimated region: center-x=200, center-y=320, half-w=45, half-h=18
    cx, cy = 200, 320
    half_w, half_h = 45, 18
    x1 = max(0, cx - half_w)
    y1 = max(0, cy - half_h)
    x2 = min(w, cx + half_w)
    y2 = min(h, cy + half_h)

    print(f"  Estimated Recruit region: ({x1},{y1})-({x2},{y2})")
    print()

    # Ask user to confirm or adjust
    print("Please verify the Recruit button is visible in the full screenshot.")
    print("The estimated region is shown above.")
    print()
    adjust = input("Do you want to adjust the region? (y/N): ").strip().lower()

    if adjust == 'y':
        print(f"Enter new region as: x1 y1 x2 y2")
        print(f"Current: {x1} {y1} {x2} {y2}")
        coords = input("New coords: ").strip().split()
        if len(coords) == 4:
            x1, y1, x2, y2 = [int(c) for c in coords]
            print(f"  Using: ({x1},{y1})-({x2},{y2})")
        else:
            print("  Invalid input, using defaults")

    # Crop the Recruit button
    crop = screenshot[y1:y2, x1:x2]
    crop_path = os.path.join(debug_dir, "no_troops_recruit_crop.png")
    cv2.imwrite(crop_path, crop)
    print(f"  Crop saved: {crop_path}")

    # Create normalized ref_box (0-1 range)
    ref_box = (
        (x1 / w, y1 / h),
        (x2 / w, y2 / h)
    )

    # Save as pattern in patterns/Gather/
    pattern_dir = os.path.join(os.path.dirname(__file__), "patterns", "Gather")
    os.makedirs(pattern_dir, exist_ok=True)

    pattern_path = os.path.join(pattern_dir, "frame_no_troops_available.png")
    pickle_path = os.path.join(pattern_dir, "frame_no_troops_available.pickle")

    cv2.imwrite(pattern_path, crop)

    data = {
        'ref_box': ref_box,
        'recruit': ref_box,
    }
    with open(pickle_path, 'wb') as f:
        pickle.dump(data, f)

    print()
    print(f"Template saved: {pattern_path}")
    print(f"Pickle saved: {pickle_path}")
    print(f"  ref_box: {ref_box}")
    print()
    print("Done! The template is ready for use.")
    print()

    # Verify by loading the template
    print("Verifying template...")
    template = GatherFrame("no_troops_available")
    detected, score = template.detect(screenshot)
    print(f"  Detection result: detected={detected}, score={score:.4f}")
    if detected:
        print("  SUCCESS: Recruit button detected in current screenshot!")
    else:
        print("  WARNING: Recruit button NOT detected. You may need to re-capture.")


class GatherFrame:
    """Minimal GatherFrame for verification."""
    def __init__(self, name, pattern_dir="patterns/Gather"):
        pattern_path = os.path.join(pattern_dir, f"frame_{name}.png")
        pickle_path = os.path.join(pattern_dir, f"frame_{name}.pickle")
        self.pattern = cv2.imread(pattern_path)
        with open(pickle_path, 'rb') as f:
            data = pickle.load(f)
        self.ref_box = data['ref_box']
        self.boxes = data

    def detect(self, screenshot, threshold=0.15):
        h, w = screenshot.shape[:2]
        ref_x1 = int(self.ref_box[0][0] * w)
        ref_y1 = int(self.ref_box[0][1] * h)
        ref_x2 = int(self.ref_box[1][0] * w)
        ref_y2 = int(self.ref_box[1][1] * h)
        ref_x1 = max(0, min(ref_x1, w - 1))
        ref_y1 = max(0, min(ref_y1, h - 1))
        ref_x2 = max(ref_x1 + 1, min(ref_x2, w))
        ref_y2 = max(ref_y1 + 1, min(ref_y2, h))
        ref_region = screenshot[ref_y1:ref_y2, ref_x1:ref_x2]
        if ref_region.size == 0:
            return False, 1.0
        ref_resized = cv2.resize(ref_region, (self.pattern.shape[1], self.pattern.shape[0]))
        result = cv2.matchTemplate(ref_resized, self.pattern, cv2.TM_SQDIFF_NORMED)
        _, score, _, _ = cv2.minMaxLoc(result)
        return score < threshold, score


if __name__ == "__main__":
    main()
