from utils import *
import time

action_sleep_time = 2
MAX_BACK_CLICKS = 10


class Frame:
    def __init__(self, name, ref_box):
        self.name = name
        image_file = r"patterns/Navigator/frame_" + name + ".png"
        pfile = r"patterns/Navigator/frame_" + name + ".pickle"
        with open(pfile, 'rb') as f:
            data = pickle.load(f)
        self.boxes = data['rectangles']
        self.ref_screenshot = cv2.imread(image_file)
        self.ref_box = self.boxes[ref_box]
        self.ref_pattern = get_box(self.ref_screenshot, self.ref_box)

    def am_i_here(self, screenshot):
        center = find_max_pattern(screenshot, self.ref_pattern)
        if center is None:
            return False
        if not is_in_box(screenshot, center, self.ref_box):
            return False
        return True

    def __str__(self):
        return self.name

    def __repr__(self):
        return self.name


frame_main_city = Frame("main_city", "event_menu")
frame_my_info = Frame("my_info", "ranking")
frame_ranking_globe = Frame("ranking_globe", "globe_ranking")
frame_ranking_nation = Frame("ranking_nation", "nation_ranking")
frame_event_menu = Frame("event_menu", "event_menu")

ALL_FRAMES = [frame_main_city, frame_my_info, frame_ranking_globe, frame_ranking_nation, frame_event_menu]


class Navigator:
    def __init__(self, adapter):
        self.adapter = adapter
        self.frames = {f.name: f for f in ALL_FRAMES}
        self.current_frame = None

        # Load back_arrow pattern
        self.back_arrow_pattern = cv2.imread(r"patterns/Navigator/back_arrow_pattern.png")
        self.back_arrow_pos = (24, 17)  # Center of back_arrow box in game coords

    def has_back_arrow(self, screenshot_bgr):
        """Check if screen has back arrow (not main_city)."""
        result = cv2.matchTemplate(screenshot_bgr, self.back_arrow_pattern, cv2.TM_SQDIFF_NORMED)
        min_val, _, _, _ = cv2.minMaxLoc(result)
        return min_val < 0.15, min_val

    def detect_current_screen(self, screenshot_bgr):
        """Detect which screen we're on."""
        for frame in self.frames.values():
            if frame.am_i_here(screenshot_bgr):
                return frame
        return None

    def go_to_main_city(self):
        """Click back arrow until Main City is detected (no back arrow)."""
        time.sleep(action_sleep_time)
        for i in range(MAX_BACK_CLICKS):
            screenshot = self.adapter.capture_game_area()
            screenshot_bgr = cv2.cvtColor(screenshot, cv2.COLOR_RGB2BGR)

            has_arrow, score = self.has_back_arrow(screenshot_bgr)

            if not has_arrow:
                # No back arrow = Main City
                self.current_frame = self.detect_current_screen(screenshot_bgr)
                if self.current_frame and self.current_frame.name == 'main_city':
                    print(f"  [Back {i}] At Main City!")
                    return True
                else:
                    print(f"  [Back {i}] No back arrow, but not detected as main_city (score={score:.4f})")
                    # Still click back in case we're on some other screen without arrow
                    self.adapter.click(*self.back_arrow_pos)
                    time.sleep(action_sleep_time)
                    continue

            print(f"  [Back {i}] Has back arrow (score={score:.4f}), clicking back")
            self.adapter.click(*self.back_arrow_pos)
            time.sleep(action_sleep_time)

        print("  FAILED: Too many back clicks")
        return False

    def navigate_to(self, target_name):
        """Navigate to target screen from current position."""
        print(f"Navigating to {target_name}...")
        if not self.go_to_main_city():
            return False
        return self._navigate_from_main_city(target_name)

    def _click_box(self, frame_name, box_name):
        frame = self.frames[frame_name]
        box = frame.boxes[box_name]
        screenshot = self.adapter.capture_game_area()
        h, w = screenshot.shape[:2]
        cx = int((box[0][0] + box[1][0]) / 2 * w)
        cy = int((box[0][1] + box[1][1]) / 2 * h)
        self.adapter.click(cx, cy)

    def _navigate_from_main_city(self, target_name):
        time.sleep(action_sleep_time)
        if target_name == 'main_city':
            return True
        elif target_name == 'my_info':
            self._click_box('main_city', 'my_info')
            time.sleep(action_sleep_time)
            self.current_frame = frame_my_info
            return True
        elif target_name == 'event_menu':
            self._click_box('main_city', 'event_menu')
            time.sleep(action_sleep_time)
            self.current_frame = frame_event_menu
            return True
        elif target_name == 'ranking_globe':
            self._navigate_from_main_city('my_info')
            time.sleep(action_sleep_time)
            self._click_box('my_info', 'ranking')
            time.sleep(action_sleep_time)
            self.current_frame = frame_ranking_globe
            return True
        elif target_name == 'ranking_nation':
            self._navigate_from_main_city('ranking_globe')
            time.sleep(action_sleep_time)
            self._click_box('ranking_globe', 'nation_ranking')
            time.sleep(action_sleep_time)
            self.current_frame = frame_ranking_nation
            return True
        return False


if __name__ == "__main__":
    pass
