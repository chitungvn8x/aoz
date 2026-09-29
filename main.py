bluestack_path = r'C:\Program Files\BlueStacks_nxt\HD-Player.exe'

# Press Maj+F10 to execute it or replace it with your code.
# Press Double Shift to search everywhere for classes, files, tool windows, actions, and settings.
import os
import cv2
import threading
import time
import imageio
import pprint
from datetime import datetime
from pywinauto import Application
from tkinter import *
from tkinter import ttk, filedialog
from enum import Enum
from processRankingPage import RankType
from utils import *


from aooutils.ocr import readerLargeNumbers, readerText

pp = pprint.PrettyPrinter(indent=4)

action_sleep_time = 2

# Emulator adapter (BlueStacks hoac LDPlayer)
_emulator_adapter = None




def check_record_order(records, increasing):

    prev_score = float("inf") if not increasing else -float("inf")
    for record in records:
        if increasing:
            if record.score < prev_score:
                print("Warning: records not in order", record.name, record.score, prev_score)
                return False
        else:
            if record.score > prev_score:
                print("Warning: records not in order", record.name, record.score, prev_score)
                return False
        prev_score = record.score
    return True

def extract_ranking_info(window, max_rank, ranktype, nation_data, key, increasing=False, filter=None):


    from processRankingPage import process_ranking_screenshot
    # assume that a ranking page is open and scroll position is at the top
    data = {}
    screen_number = 0
    max_rank_found = 0
    while len(data) < max_rank:
        image = window.capture_as_image()
        image = np.array(image)

        screen_number += 1

        tries = 0
        max_tries = 7 if ranktype != RankType.ALLIANCE_MEMBERS else 1
        entries = None
        while True:
            try:
                # extract ranking info
                entries = process_ranking_screenshot(image, max_rank, ranktype, nation_data, key, window=window, filter=filter)
                if  isinstance(entries, list) and not check_record_order(entries, increasing):
                    for entry in entries:
                        print(entry.name, entry.rank, entry.score)
                    raise Exception("Records not in order")
                if ranktype != RankType.ALLIANCE_MEMBERS:
                    for e in entries:
                        if e.rank > max_rank_found + 1:
                            raise Exception("Missing record")
                        max_rank_found = max(max_rank_found, e.rank)
                break
            except Exception as e:
                tries += 1
                if tries >= max_tries:
                    raise Exception("Failed to extract ranking info", e)
                else:
                    print("Failed to extract ranking info, trying again")
                    if tries % 3 == 0:
                        print("Scrolling up")
                        window.set_focus()
                        mouse_scroll(window, 10)
                        time.sleep(2)
                    else:
                        time.sleep(0.25)

                    image = window.capture_as_image()
                    image = np.array(image)
        # extract ranking info
        #entries = process_ranking_screenshot(image, max_rank, ranktype, nation_data, key, window=window)

        flag = True
        if ranktype == RankType.ALLIANCE_MEMBERS:
            data.update(entries)
        else:
            # add to data
            prev_rank = -1
            for entry in entries:

                if entry.rank not in data:
                    flag = False
                    data[entry.rank] = entry


        if flag:
            break   # no new entries found
        # scroll down
        window.set_focus()
        mouse_scroll(window, -320)
        time.sleep(1)

    if (filter is None and len(data) < max_rank) or (filter is not None and len(data) < len(filter)):
        print("Warning: not enough data found " + str(len(data)) + "/" + str(max_rank))
        for i in range(1, max_rank+1):
            if i not in data:
                print("Missing rank: " + str(i))

        raise Exception("Not enough data found")

    nation_data.data[key] = data
    nation_data.save()
    return data

from aooutils.Navigator import Navigator

import cv2

#nation_ranking_images = {
#    "commander_power": cv2.imread("screenshots/nation_ranking_commander_power.png"),
#    "commander_kill": cv2.imread("screenshots/nation_ranking_commander_kill.png"),
#    "commander_city": cv2.imread("screenshots/nation_ranking_commander_city.png"),
#    "commander_officer": cv2.imread("screenshots/nation_ranking_commander_officer.png"),
#    "commander_titan": cv2.imread("screenshots/nation_ranking_commander_titan.png"),
#    "commander_warplane": cv2.imread("screenshots/nation_ranking_commander_warplane.png"),
#    "commander_island": cv2.imread("screenshots/nation_ranking_commander_island.png"),
#    "commander_merit": cv2.imread("screenshots/nation_ranking_commander_merit.png"),
#    "commander_level": cv2.imread("screenshots/nation_ranking_commander_level.png"),
#    "alliance_members": cv2.imread("screenshots/nation_ranking_alliance_power.png"),
#    "alliance_power": cv2.imread("screenshots/nation_ranking_alliance_power.png"),
#    "alliance_kill": cv2.imread("screenshots/nation_ranking_alliance_kill.png"),
#    "alliance_territory": cv2.imread("screenshots/nation_ranking_alliance_territory.png"),
#    "alliance_elite": cv2.imread("screenshots/nation_ranking_alliance_elite.png"),
#    #"alliance_mines": cv2.imread("screenshots/nation_ranking_alliance_mines.png"),
#    #"alliance_benefits": cv2.imread("screenshots/nation_ranking_alliance_benefits.png"),
#}

#nation_ranking_images = {
#    "commander_power": cv2.imread("patterns/nation_ranking_commander_power.png"),
#    "commander_kill": cv2.imread("patterns/nation_ranking_commander_kill.png"),
#    "commander_city": cv2.imread("patterns/nation_ranking_commander_city.png"),
#    "commander_officer": cv2.imread("patterns/nation_ranking_commander_officer.png"),
#    "commander_titan": cv2.imread("patterns/nation_ranking_commander_titan.png"),
#    "commander_warplane": cv2.imread("patterns/nation_ranking_commander_warplane.png"),
#    "commander_island": cv2.imread("patterns/nation_ranking_commander_island.png"),
#    "commander_merit": cv2.imread("patterns/nation_ranking_commander_merit.png"),
#    "commander_level": cv2.imread("patterns/nation_ranking_commander_level.png"),
#    "alliance_members": cv2.imread("patterns/nation_ranking_alliance_power.png"),
#    "alliance_power": cv2.imread("patterns/nation_ranking_alliance_power.png"),
#    "alliance_kill": cv2.imread("patterns/nation_ranking_alliance_kill.png"),
#    "alliance_territory": cv2.imread("patterns/nation_ranking_alliance_territory.png"),
#    "alliance_elite": cv2.imread("patterns/nation_ranking_alliance_elite.png"),
#}


# enum for detail level
class ScanLevel(Enum):
    FAST = 0
    NORMAL = 10
    DETAILED = 20

from recordclass import RecordClass
class RankingInfo(RecordClass):
    name: str
    type: RankType
    max_rank: int
    image: np.ndarray
    increasing: bool
    scan_level: ScanLevel
    filter: set = None

ranking_info = {
    "commander_power": RankingInfo("commander_power", RankType.DEFAULT, 100, cv2.imread("patterns/nation_ranking_commander_power.png"), False, ScanLevel.FAST),
    "commander_kill": RankingInfo("commander_kill", RankType.DEFAULT, 100, cv2.imread("patterns/nation_ranking_commander_kill.png"), False, ScanLevel.NORMAL),
    "commander_city": RankingInfo("commander_city", RankType.COMMANDER_CITY, 100, cv2.imread("patterns/nation_ranking_commander_city.png"), False, ScanLevel.FAST),
    "commander_officer": RankingInfo("commander_officer", RankType.DEFAULT, 100, cv2.imread("patterns/nation_ranking_commander_officer.png"), False, ScanLevel.FAST),
    "commander_titan": RankingInfo("commander_titan", RankType.DEFAULT, 100, cv2.imread("patterns/nation_ranking_commander_titan.png"), False, ScanLevel.FAST),
    "commander_warplane": RankingInfo("commander_warplane", RankType.DEFAULT, 100, cv2.imread("patterns/nation_ranking_commander_warplane.png"), False, ScanLevel.FAST),
    "commander_island": RankingInfo("commander_island", RankType.ISLAND, 100, cv2.imread("patterns/nation_ranking_commander_island.png"), False, ScanLevel.NORMAL),
    "commander_merit": RankingInfo("commander_merit", RankType.MERIT, 100, cv2.imread("patterns/nation_ranking_commander_merit.png"), False, ScanLevel.NORMAL),
    "commander_level": RankingInfo("commander_level", RankType.COMMANDER_LEVEL, 100, cv2.imread("patterns/nation_ranking_commander_level.png"), False, ScanLevel.NORMAL),
    "alliance_members": RankingInfo("alliance_members", RankType.ALLIANCE_MEMBERS, 3, cv2.imread("patterns/nation_ranking_alliance_power.png"), False, ScanLevel.DETAILED),
    "alliance_power": RankingInfo("alliance_power", RankType.ALLIANCE_DEFAULT, 10, cv2.imread("patterns/nation_ranking_alliance_power.png"), False, ScanLevel.FAST),
    "alliance_kill": RankingInfo("alliance_kill", RankType.ALLIANCE_DEFAULT, 10, cv2.imread("patterns/nation_ranking_alliance_kill.png"), False, ScanLevel.NORMAL),
    "alliance_territory": RankingInfo("alliance_territory", RankType.ALLIANCE_TERRITORY, 10, cv2.imread("patterns/nation_ranking_alliance_territory.png"), False, ScanLevel.NORMAL),
    "alliance_elite": RankingInfo("alliance_elite", RankType.ALLIANCE_ELITE, 10, cv2.imread("patterns/nation_ranking_alliance_elite.png"), True, ScanLevel.NORMAL),
}




with open("keranking_frame.pickle", 'rb') as f:
    data = pickle.load(f)
strongest_commander_rect = data["rectangles"]

with open("ke_phase_ranking_frame.pickle", 'rb') as f:
    data = pickle.load(f)
ke_ranking_rect = data["rectangles"]


def data_to_json(data, nation):
    rankings = ["commander_power", "commander_city", "commander_officer", "commander_titan", "commander_warplane"]

    all_alliances = set()
    all_data = {}
    for rn in rankings:
        scores = []
        alliances = []
        for r, v in data[rn].items():
            alliance_short = v.alliance_short
            score = v.score
            scores.append(score)
            alliances.append(alliance_short)
            all_alliances.add(alliance_short)

        # create a dataframe
        # df = pd.DataFrame({"alliance": alliances, "score": scores})
        all_data[rn + "_alliances"] = alliances
        all_data[rn + "_score"] = scores

    alliance_power_score = []
    alliance_power_names = []
    for r, v in data["alliance_power"].items():
        alliance_short = v.alliance_short
        score = v.score
        alliance_power_score.append(score)
        alliance_power_names.append(alliance_short)
        all_alliances.add(alliance_short)

    all_data["alliance_power_score"] = alliance_power_score
    all_data["alliance_power_names"] = alliance_power_names

    all_data["alliances"] = list(all_alliances)
    all_data["nation"] = nation

    all_data["date"] = data["date"]
    filename = f"cmp/fast_scan/nation_data_{nation}.json"
    with open(filename, "w") as f:
        import json
        json.dump(all_data, f)
    print("Finished and saved to " + filename)
    return all_data

def proc_cross_nation_global_ranking_page(window, data, image, nation, event_type):
    nation_score_rect = strongest_commander_rect["NationScore"]
    nation_name_rect = strongest_commander_rect["NationName"]
    other_nation_score_rect = strongest_commander_rect["OtherNationScore"]
    other_nation_name_rect = strongest_commander_rect["OtherNationName"]


    def nation_number(image):
        #image_proc = preproc_text_image(image, padsize=0, trim=False)
        #nation_info = extract_text(image_proc)
        nation_info = readerText.read(image, scale=2, duplications=0, threshold=60, tag=["Strongest Commander", "nation number"])
        start = nation_info.find("#")
        end = nation_info.find(")")
        try:
            num = int(nation_info[start + 1:end])
        except:
            print("Failed to extract nation number")
            imshow(image, cmap="gray")
            imageio.imwrite("failed_nation_number.png", image)
            num = int(input("Enter nation number: "))

            window.set_focus()
        return num

    other_nation_name_image = get_box(image, other_nation_name_rect)
    other_nation_name = nation_number(other_nation_name_image)

    #other_nation_score = score_txt_to_int(extract_text(preproc_text_image(get_box(image, other_nation_score_rect), trim=False)))
    other_nation_score = readerLargeNumbers.read(get_box(image, other_nation_score_rect), threshold=60, tag=["Strongest Commander", "nation score"])


    nation_name_image = get_box(image, nation_name_rect)
    nation_name = nation_number(nation_name_image)

    #nation_score = score_txt_to_int(extract_text(preproc_text_image(get_box(image, nation_score_rect), trim=False)))
    nation_score = readerLargeNumbers.read(get_box(image, nation_score_rect), threshold=60, tag=["Strongest Commander", "nation score"])

    if nation_name == nation:
        data["nation_" + event_type + "_score"] = nation_score
        data["other_nation_" + event_type + "_score"] = other_nation_score
        data["other_nation_name"] = other_nation_name
    elif other_nation_name == nation:
        data["nation_" + event_type + "_score"] = other_nation_score
        data["other_nation_" + event_type + "_score"] = nation_score
        data["other_nation_name"] = nation_name
    else:
        print("Nation not found in ranking page")
        print("Nation name: " + str(nation_name))
        print("Other nation name: " + str(other_nation_name))
        print("Given Nation: " + str(nation))
        raise Exception("Nation not found in ranking page")

    print("Nation score: " + str(data["nation_" + event_type + "_score"]))
    print("Other nation score: " + str(data["other_nation_" + event_type + "_score"]))
    print("Other nation name: " + str(data["other_nation_name"]))



def extract_strongest_commander_ranking(window, nation=385):
    global nation_data
    # assume that a ranking page is open and scroll position is at the top
    data = nation_data.data
    #ke_ranking_button_rect = strongest_commander_rect["KERankingButton"]
    total_ranking_button_rect = ke_ranking_rect["total_ranking_button"]
    commander_phase_ranking_button_rect = ke_ranking_rect["commander_phase_ranking_button"]

    alliance_ranking_button_rect = strongest_commander_rect["AllianceRankingButton"]
    commander_ranking_button_rect = strongest_commander_rect["CommanderRankingButton"]

    title_rect = strongest_commander_rect["Title"]

    rankings = [
        "commander_ke_frenzy_score",
        #"alliance_ke_frenzy_score",
        "commander_sc_frenzy_score",
        "alliance_sc_frenzy_score",
        "commander_ke_void_score",
        #"alliance_ke_void_score",
        "commander_sc_void_score",
        "alliance_sc_void_score",
    ]

    image = window.capture_as_image()
    image = np.array(image)

    #image = imageio.imread("screenshots/StrongestCommanderRanking.png")

    #title = extract_text(preproc_text_image(get_box(image, title_rect)))
    title = readerText.read(get_box(image, title_rect), tag=["Strongest Commander", "type"])
    if "void" in title.lower():
        event_type = "void"
    else:
        event_type = "frenzy"
    data["event_type"] = event_type

    def proc_ke_page(event_type):
        mouse.click(coords=get_box_center(image, commander_phase_ranking_button_rect))
        print("Extracting KE commander ranking")
        time.sleep(action_sleep_time)
        if "commander_" + event_type not in data:
            extract_ranking_info(window, 100, RankType.CROSS_NATION_COMMANDER, nation_data, "commander_" + event_type)
            nation_data.save()
        keyboard.send_keys("{ESC}")
        time.sleep(action_sleep_time)

    proc_ke_page("ke_" + event_type)

    mouse.click(coords=get_box_center(image, total_ranking_button_rect))
    time.sleep(action_sleep_time)

    def proc_sc_page(event_type):
        image = window.capture_as_image()
        image = np.array(image)

        proc_cross_nation_global_ranking_page(window, data, image, nation, event_type)

        #data["other_nation_name"] = other_nation_name
        #data["nation_" + event_type + "_score"] = score_txt_to_int(extract_text(preproc_text_image(get_box(image, nation_score_rect))))
        #data["other_nation_" + event_type + "_score"] = score_txt_to_int(extract_text(preproc_text_image(get_box(image, other_nation_score_rect))))

        mouse.click(coords=get_box_center(image, commander_ranking_button_rect))
        time.sleep(action_sleep_time)
        if "commander_" + event_type not in data:
            extract_ranking_info(window, 100, RankType.CROSS_NATION_COMMANDER, nation_data, "commander_" + event_type)
            nation_data.save()
        keyboard.send_keys("{ESC}")
        time.sleep(action_sleep_time)

        mouse.click(coords=get_box_center(image, alliance_ranking_button_rect))
        time.sleep(action_sleep_time)
        if "alliance_" + event_type not in data:
            extract_ranking_info(window, 15, RankType.CROSS_NATION_ALLIANCE, nation_data, "alliance_" + event_type)
            nation_data.save()
        keyboard.send_keys("{ESC}")

    proc_sc_page("sc_" + event_type)

    date_string = datetime.utcnow().strftime("%d-%m-%Y_%Hh-%Mm-%Ss")
    data["date"] = time.time()
    filename = str(nation) + "_cross_nation_ranking_" + date_string + ".pickle"
    with open(filename, "wb") as f:
        pickle.dump(data, f)
    print("Finished and saved to " + filename)
    #pp.pprint(data)

    return data


class TempData:

    def __init__(self, filename="tmp.pickle"):
        self.filename = filename
        self.data = {}
        # if file exists, load it
        try:
            self.load()
        except:
            pass

    def save(self):
        with open(self.filename, "wb") as f:
            pickle.dump(self.data, f)

    def load(self):
        with open(self.filename, "rb") as f:
            self.data = pickle.load(f)

    def clear(self):
        self.data = {}
        # remove file if exists
        try:
            import os
            os.remove(self.filename)
        except:
            pass



nation_data = None

def navigate_nation_rankings(window, scan_level=ScanLevel.NORMAL,nation="385"):
    # assume that a ranking page is open and scroll position is at the top
    global nation_data


    c = 0
    for key, rinfo in ranking_info.items():
        ranking_image = rinfo.image
        ranktype = rinfo.type
        max_rank = rinfo.max_rank
        rscan_level = rinfo.scan_level
        rincreasing = rinfo.increasing
        filter = rinfo.filter

        if rscan_level.value <= scan_level.value:

            print("Extracting " + key)

            if key in nation_data.data:# or key != "alliance_members":
                print("Already extracted " + key)
            else:

                image = window.capture_as_image()
                image = np.array(image)
                image = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
                res = cv2.matchTemplate(image, ranking_image, cv2.TM_CCOEFF)
                #imshow(res)
                loc = np.unravel_index(np.argmax(res), res.shape)
                # left click at location

                mouse.click(coords=(loc[1]+ranking_image.shape[1]//2, loc[0]+ranking_image.shape[0]//2))
                time.sleep(action_sleep_time)


                extract_ranking_info(window, max_rank, ranktype, nation_data, key, rincreasing, filter)
                keyboard.send_keys("{ESC}")

                time.sleep(action_sleep_time)

        if key != "alliance_members":
            c+=1
            if c%2==0:
                window.set_focus()
                mouse_scroll(window, -110)
                time.sleep(0.75)

    date_string = datetime.utcnow().strftime("%d-%m-%Y_%Hh-%Mm-%Ss")
    nation_data.data["date"] = time.time()
    if scan_level == ScanLevel.FAST:

        data_to_json(nation_data.data, nation)
    else:
        filename = str(nation) + "_nation_ranking_" + date_string + ".pickle"
        with open(filename, "wb") as f:
            pickle.dump(nation_data.data, f)
        print("Finished and saved to " + filename)
    return nation_data.data


def op_extract_ranking():
    from processRankingPage import process_ranking_screenshot
    # assume that a ranking page is open and scroll position is at the top
    data = {}
    screen_number = 0

    while len(data) < 100:
        # take screenshot
        image = imageio.imread("power_ranking_" + str(screen_number) + ".png")
        # PIL image to numpy array

        #imshow(image)

        screen_number += 1
        # extract ranking info
        entries = process_ranking_screenshot(image)
        flag = True
        # add to data
        for entry in entries:
            if entry.rank not in data:
                flag = False
                data[entry.rank] = entry

        if flag:
            break  # no new entries found


    return data

def op_pywinauto():
    from tkinter import filedialog
    import json

    global _emulator_adapter

    # Doc config tu file
    config_file = "emulator_config.json"
    try:
        with open(config_file, "r") as f:
            config = json.load(f)
        emulator_type = config.get("emulator", "bluestacks").lower()
        print(f"[Config] Using emulator: {emulator_type}")
    except:
        emulator_type = "bluestacks"
        print("[Config] Config file not found, using BlueStacks")

    # Tao adapter theo config
    try:
        if emulator_type == "ldplayer":
            from ldplayer_adapter import LDPlayerAdapter
            ld_config = config.get("ldplayer", {})
            _emulator_adapter = LDPlayerAdapter(
                process_name=ld_config.get("process_name"),
                window_title=ld_config.get("window_title", ".*LDPlayer.*")
            )
        else:
            from emulator_adapter import BlueStacksAdapter
            bs_config = config.get("bluestacks", {})
            _emulator_adapter = BlueStacksAdapter(
                path=bs_config.get("path", r'C:\Program Files\BlueStacks_nxt\HD-Player.exe')
            )
        _emulator_adapter.connect()
        dlg = _emulator_adapter.window
        navigator = Navigator(dlg)
    except Exception as e:
        print(f"[Init] Emulator adapter connect notice: {e}")
        dlg = None
        navigator = None

    import threading

    from tkinter import ttk

    # Tkinter open window
    root = Tk()
    root.title("AOZ Automation Tool - Binh Đoàn Z")
    root.geometry("520x760")

    # Center window
    root.update_idletasks()
    width = root.winfo_width()
    height = root.winfo_height()
    x = (root.winfo_screenwidth() // 2) - (width // 2)
    y = (root.winfo_screenheight() // 2) - (height // 2)
    root.geometry(f"{width}x{height}+{x}+{y}")

    # Title header
    lbl_title = Label(root, text="AOZ AUTOMATION", font=("Arial", 14, "bold"), fg="#1E88E5")
    lbl_title.pack(pady=(8, 1))
    lbl_sub = Label(root, text="Binh Đoàn Z / Age of Origins (Vietnamese Client)", font=("Arial", 9, "italic"), fg="#666")
    lbl_sub.pack(pady=(0, 4))

    # --- TOP BAR: CHỤP MÀN HÌNH ---
    frame_top = LabelFrame(root, text=" 📷 Chụp Màn Hình Game ", font=("Arial", 9, "bold"), padx=8, pady=4)
    frame_top.pack(fill="x", padx=12, pady=(0, 4))

    # Path row
    default_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "screenshots")
    os.makedirs(default_dir, exist_ok=True)
    var_save_dir = StringVar(value=default_dir)

    frame_path_row = Frame(frame_top)
    frame_path_row.pack(fill="x", pady=(0, 3))

    entry_save_dir = Entry(frame_path_row, textvariable=var_save_dir, font=("Arial", 8))
    entry_save_dir.pack(side="left", fill="x", expand=True, padx=(0, 4))

    def choose_save_dir():
        chosen = filedialog.askdirectory(initialdir=var_save_dir.get(), title="Chọn thư mục lưu ảnh chụp")
        if chosen:
            var_save_dir.set(os.path.normpath(chosen))

    btn_browse = Button(frame_path_row, text="📁 Chọn Thư Mục", command=choose_save_dir, font=("Arial", 8))
    btn_browse.pack(side="right")

    # Filename row (without extension)
    frame_name_row = Frame(frame_top)
    frame_name_row.pack(fill="x", pady=(0, 3))

    lbl_fname = Label(frame_name_row, text="Tên ảnh (tùy chọn):", font=("Arial", 8))
    lbl_fname.pack(side="left", padx=(0, 4))

    var_file_name = StringVar(value="")
    entry_file_name = Entry(frame_name_row, textvariable=var_file_name, font=("Arial", 8))
    entry_file_name.pack(side="left", fill="x", expand=True, padx=(0, 2))

    lbl_ext = Label(frame_name_row, text=".png", font=("Arial", 8, "bold"), fg="#555")
    lbl_ext.pack(side="left")

    # Actions row
    frame_btn_row = Frame(frame_top)
    frame_btn_row.pack(fill="x")

    def do_take_screenshot():
        try:
            from live_run_binhdoanz_monster_loop import DirectAdbAdapter
            adapter = DirectAdbAdapter()
            img_rgb = adapter.capture_game_area()
            if img_rgb is None:
                lbl_status.config(text="Không thể chụp màn hình: thiết bị không phản hồi", fg="red")
                return

            save_folder = var_save_dir.get().strip()
            if not save_folder:
                save_folder = default_dir
            os.makedirs(save_folder, exist_ok=True)

            custom_name = var_file_name.get().strip()
            if custom_name:
                if custom_name.lower().endswith(".png"):
                    custom_name = custom_name[:-4].strip()
                out_name = f"{custom_name}.png"
            else:
                ts_str = datetime.now().strftime("%Y%m%d_%H%M%S")
                out_name = f"screenshot_{ts_str}.png"

            out_path = os.path.join(save_folder, out_name)

            # Contract: img_rgb is RGB. Convert to BGR for cv2.imwrite to prevent blue tint!
            img_bgr = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2BGR) if len(img_rgb.shape) == 3 and img_rgb.shape[2] == 3 else img_rgb
            cv2.imwrite(out_path, img_bgr)

            lbl_status.config(text=f"Đã chụp & lưu: {out_name}", fg="green")
            print(f"[GUI] Saved true-color screenshot to {out_path}")
        except Exception as e:
            lbl_status.config(text=f"Lỗi chụp ảnh: {e}", fg="red")
            print(f"[GUI] Screenshot error: {e}")

    def open_save_dir():
        target = var_save_dir.get().strip()
        if os.path.exists(target):
            os.startfile(target)
        else:
            lbl_status.config(text="Thư mục chưa tồn tại!", fg="red")

    btn_cap = Button(frame_btn_row, text="📸 Bấm Chụp Ảnh (Chuẩn Màu)", command=do_take_screenshot, bg="#2196F3", fg="white", font=("Arial", 9, "bold"))
    btn_cap.pack(side="left", fill="x", expand=True, padx=(0, 4))

    btn_open_folder = Button(frame_btn_row, text="📂 Mở Thư Mục", command=open_save_dir, font=("Arial", 8))
    btn_open_folder.pack(side="right")

    # Global task thread tracker
    active_thread = None

    def is_busy():
        return active_thread is not None and active_thread.is_alive()

    # --- CENTER: TABS (NOTEBOOK) ---
    notebook = ttk.Notebook(root)
    notebook.pack(fill="both", expand=True, padx=12, pady=6)

    # ========================================================
    # TAB 1: SĂN QUÁI (MONSTER HUNT)
    # ========================================================
    tab_monster = Frame(notebook, padx=10, pady=8)
    notebook.add(tab_monster, text="⚔ Săn Quái")

    lbl_m_info = Label(tab_monster, text="Tự động tìm và diệt quái theo Level, chia đội lính S_free.", font=("Arial", 8, "italic"), fg="#555")
    lbl_m_info.pack(anchor="w", pady=(0, 6))

    frame_m_params = Frame(tab_monster)
    frame_m_params.pack(fill="x", pady=4)

    Label(frame_m_params, text="Level Quái (1-35):").grid(row=0, column=0, sticky="w", pady=4)
    entry_level = Entry(frame_m_params, width=12)
    entry_level.insert(0, "2")
    entry_level.grid(row=0, column=1, sticky="e", pady=4)

    Label(frame_m_params, text="Số Đội Quân (Fleets):").grid(row=1, column=0, sticky="w", pady=4)
    entry_fleets = Entry(frame_m_params, width=12)
    entry_fleets.insert(0, "2")
    entry_fleets.grid(row=1, column=1, sticky="e", pady=4)

    Label(frame_m_params, text="Chu kỳ Quét Map (giây):").grid(row=2, column=0, sticky="w", pady=4)
    entry_interval = Entry(frame_m_params, width=12)
    entry_interval.insert(0, "5.0")
    entry_interval.grid(row=2, column=1, sticky="e", pady=4)

    def do_run_monster():
        nonlocal active_thread
        if is_busy():
            lbl_status.config(text="Có task đang chạy, vui lòng chờ...", fg="orange")
            return

        try:
            lvl = int(entry_level.get().strip())
            fleets = int(entry_fleets.get().strip())
            ival = float(entry_interval.get().strip())
        except ValueError as err:
            lbl_status.config(text=f"Lỗi tham số: {err}", fg="red")
            return

        btn_start_monster.config(state="disabled")
        lbl_status.config(text=f"Đang chạy Săn Quái (Lv {lvl}, {fleets} fleets, {ival}s)...", fg="blue")

        def _worker():
            try:
                import importlib
                import entry_recovery
                import monster_task
                import live_run_binhdoanz_monster_loop
                importlib.reload(entry_recovery)
                importlib.reload(monster_task)
                importlib.reload(live_run_binhdoanz_monster_loop)
                from live_run_binhdoanz_monster_loop import run_binhdoanz_monster_loop
                res, _ = run_binhdoanz_monster_loop(configured_level=lvl, fleet_count=fleets, poll_interval=ival)
                reason = res.terminal_reason.value if res else "ABORTED"
                cnt = res.total_dispatches if res else 0
                lbl_status.config(text=f"Săn Quái xong: {cnt} dispatches ({reason})", fg="green")
            except Exception as e:
                lbl_status.config(text=f"Lỗi Săn Quái: {e}", fg="red")
                print(f"[GUI] Error in monster task: {e}")
            finally:
                btn_start_monster.config(state="normal")

        active_thread = threading.Thread(target=_worker, daemon=True)
        active_thread.start()

    btn_start_monster = Button(tab_monster, text="⚔ Bắt Đầu Săn Quái", command=do_run_monster, bg="#4CAF50", fg="white", font=("Arial", 10, "bold"), pady=4)
    btn_start_monster.pack(fill="x", pady=(10, 2))

    # ========================================================
    # TAB 2: GOM TÀI NGUYÊN (GATHER TASK)
    # ========================================================
    tab_gather = Frame(notebook, padx=10, pady=8)
    notebook.add(tab_gather, text="🌾 Gom Tài Nguyên")

    lbl_g_info = Label(tab_gather, text="Tìm mỏ từ Level cao nhất (Vàng lv5, còn lại lv6), tự hạ cấp nếu không thấy.", font=("Arial", 8, "italic"), fg="#555")
    lbl_g_info.pack(anchor="w", pady=(0, 6))

    grp_rss = LabelFrame(tab_gather, text=" Loại Tài Nguyên (Resource) ", font=("Arial", 9, "bold"), padx=10, pady=4)
    grp_rss.pack(fill="x", pady=4)

    var_resource = StringVar(value="oil_field")
    Radiobutton(grp_rss, text="🛢 Mỏ Dầu (Oil Field)", variable=var_resource, value="oil_field").pack(anchor="w", pady=1)
    Radiobutton(grp_rss, text="🌾 Lương Thực (Farmstead)", variable=var_resource, value="farmstead").pack(anchor="w", pady=1)
    Radiobutton(grp_rss, text="⚙ Thép (Steel Mill)", variable=var_resource, value="steel_mill").pack(anchor="w", pady=1)
    Radiobutton(grp_rss, text="⛏ Khoáng Sản (Mineral Mine)", variable=var_resource, value="mineral_mine").pack(anchor="w", pady=1)
    Radiobutton(grp_rss, text="💰 Mỏ Vàng (Gold Mine - Max Lv 5)", variable=var_resource, value="gold_mine").pack(anchor="w", pady=1)

    frame_g_params = Frame(tab_gather)
    frame_g_params.pack(fill="x", pady=6)

    Label(frame_g_params, text="Số Xe Đi Gom (Fleets):").grid(row=0, column=0, sticky="w", pady=3)
    entry_g_fleets = Entry(frame_g_params, width=12)
    entry_g_fleets.insert(0, "2")
    entry_g_fleets.grid(row=0, column=1, sticky="e", pady=3)

    def do_run_gather():
        nonlocal active_thread
        if is_busy():
            lbl_status.config(text="Có task đang chạy, vui lòng chờ...", fg="orange")
            return

        try:
            rss = var_resource.get().strip()
            fleets = int(entry_g_fleets.get().strip())
        except ValueError as err:
            lbl_status.config(text=f"Lỗi tham số: {err}", fg="red")
            return

        btn_start_gather.config(state="disabled")
        lbl_status.config(text=f"Đang gom {rss} ({fleets} fleets)...", fg="blue")

        def _worker():
            try:
                import importlib
                import entry_recovery
                import gather_task
                import live_run_binhdoanz_monster_loop
                import live_run_binhdoanz_gather_loop
                importlib.reload(entry_recovery)
                importlib.reload(gather_task)
                importlib.reload(live_run_binhdoanz_monster_loop)
                importlib.reload(live_run_binhdoanz_gather_loop)
                from live_run_binhdoanz_gather_loop import run_binhdoanz_gather_loop
                res, _ = run_binhdoanz_gather_loop(resource_type=rss, fleet_count=fleets, max_dispatches=fleets, poll_interval=5.0)
                reason = res.value if hasattr(res, 'value') else str(res)
                lbl_status.config(text=f"Gom tài nguyên xong: {reason}", fg="green")
            except Exception as e:
                lbl_status.config(text=f"Lỗi Gom tài nguyên: {e}", fg="red")
                print(f"[GUI] Error in gather task: {e}")
            finally:
                btn_start_gather.config(state="normal")

        active_thread = threading.Thread(target=_worker, daemon=True)
        active_thread.start()

    btn_start_gather = Button(tab_gather, text="🌾 Bắt Đầu Gom Tài Nguyên", command=do_run_gather, bg="#FF9800", fg="white", font=("Arial", 10, "bold"), pady=4)
    btn_start_gather.pack(fill="x", pady=(10, 2))

    # ========================================================
    # TAB 3: ĐỌC THƯ (READ EMAIL)
    # ========================================================
    tab_email = Frame(notebook, padx=10, pady=8)
    notebook.add(tab_email, text="✉ Đọc Thư")

    lbl_e_info = Label(tab_email, text="Tự động kiểm tra Hòm thư thành chính, chọn tất cả & nhận quà đính kèm.", font=("Arial", 8, "italic"), fg="#555")
    lbl_e_info.pack(anchor="w", pady=(0, 6))

    var_delete_email = BooleanVar(value=False)
    chk_delete = Checkbutton(tab_email, text="🗑 Xóa email sau khi đọc & nhận quà hết", variable=var_delete_email, font=("Arial", 9))
    chk_delete.pack(anchor="w", pady=8)

    def do_run_email():
        nonlocal active_thread
        if is_busy():
            lbl_status.config(text="Có task đang chạy, vui lòng chờ...", fg="orange")
            return

        del_opt = var_delete_email.get()
        btn_start_email.config(state="disabled")
        lbl_status.config(text=f"Đang đọc thư (xóa={del_opt})...", fg="blue")

        def _worker():
            try:
                import importlib
                import entry_recovery
                import read_email_task
                import live_run_binhdoanz_read_email
                importlib.reload(entry_recovery)
                importlib.reload(read_email_task)
                importlib.reload(live_run_binhdoanz_read_email)
                from live_run_binhdoanz_read_email import run_binhdoanz_read_email
                res, _ = run_binhdoanz_read_email(delete_after_read=del_opt)
                reason = res.value if hasattr(res, 'value') else str(res)
                lbl_status.config(text=f"Đọc thư xong: {reason}", fg="green")
            except Exception as e:
                lbl_status.config(text=f"Lỗi Đọc thư: {e}", fg="red")
                print(f"[GUI] Error in read email task: {e}")
            finally:
                btn_start_email.config(state="normal")

        active_thread = threading.Thread(target=_worker, daemon=True)
        active_thread.start()

    btn_start_email = Button(tab_email, text="✉ Bắt Đầu Đọc & Nhận Thư", command=do_run_email, bg="#9C27B0", fg="white", font=("Arial", 10, "bold"), pady=4)
    btn_start_email.pack(fill="x", pady=(10, 2))

    # ========================================================
    # TAB 4: NHIỆM VỤ & ĐĂNG NHẬP (QUEST TASK)
    # ========================================================
    tab_quest = Frame(notebook, padx=10, pady=8)
    notebook.add(tab_quest, text="📜 Nhiệm Vụ")

    lbl_q_info = Label(tab_quest, text="Tự động kiểm tra quà đăng nhập ngày, mở Nhiệm vụ và nhận rương năng động.", font=("Arial", 8, "italic"), fg="#555")
    lbl_q_info.pack(anchor="w", pady=(0, 6))

    lbl_q_desc = Label(tab_quest, text="• Nhận quà đăng nhập (nếu có popup)\n• Nhận rương hoàn thành nhiệm vụ ngày\n• Nhận nhiệm vụ phát triển (khi có sẵn)", justify="left", fg="#444")
    lbl_q_desc.pack(anchor="w", pady=6)

    def do_run_quest():
        nonlocal active_thread
        if is_busy():
            lbl_status.config(text="Có task đang chạy, vui lòng chờ...", fg="orange")
            return

        btn_start_quest.config(state="disabled")
        lbl_status.config(text="Đang xử lý Nhiệm Vụ & Điểm Danh...", fg="blue")

        def _worker():
            try:
                import importlib
                import entry_recovery
                import quest_task
                import live_run_binhdoanz_quest
                importlib.reload(entry_recovery)
                importlib.reload(quest_task)
                importlib.reload(live_run_binhdoanz_quest)
                from live_run_binhdoanz_quest import run_binhdoanz_quest
                res, _ = run_binhdoanz_quest()
                reason = res.value if hasattr(res, 'value') else str(res)
                lbl_status.config(text=f"Nhiệm vụ xong: {reason}", fg="green")
            except Exception as e:
                lbl_status.config(text=f"Lỗi Nhiệm vụ: {e}", fg="red")
                print(f"[GUI] Error in quest task: {e}")
            finally:
                btn_start_quest.config(state="normal")

        active_thread = threading.Thread(target=_worker, daemon=True)
        active_thread.start()

    btn_start_quest = Button(tab_quest, text="📜 Bắt Đầu Nhận Thưởng Nhiệm Vụ", command=do_run_quest, bg="#009688", fg="white", font=("Arial", 10, "bold"), pady=4)
    btn_start_quest.pack(fill="x", pady=(10, 2))

    # ========================================================
    # TAB 5: ĐIỂM DANH NGÀY (DAILY LOGIN REWARD)
    # ========================================================
    tab_daily_login = Frame(notebook, padx=10, pady=8)
    notebook.add(tab_daily_login, text="🎁 Điểm Danh")

    lbl_dl_info = Label(tab_daily_login, text="Quét tìm modal Điểm Danh Ngày, bấm nút Nhận thưởng màu xanh và trở về Thành chính.", font=("Arial", 8, "italic"), fg="#555")
    lbl_dl_info.pack(anchor="w", pady=(0, 6))

    lbl_dl_desc = Label(tab_daily_login, text="• Tự nhận quà đăng nhập 7 ngày / điểm danh hàng ngày\n• Tự động đóng popup Chúc Mừng an toàn (không bấm ESC)\n• Tự dọn sạch quảng cáo & xác minh về Thành chính", justify="left", fg="#444")
    lbl_dl_desc.pack(anchor="w", pady=6)

    def do_run_daily_login():
        nonlocal active_thread
        if is_busy():
            lbl_status.config(text="Có task đang chạy, vui lòng chờ...", fg="orange")
            return

        btn_start_daily_login.config(state="disabled")
        lbl_status.config(text="Đang quét & nhận Điểm Danh Ngày...", fg="blue")

        def _worker():
            try:
                import importlib
                import entry_recovery
                import daily_login_task
                import live_run_binhdoanz_monster_loop
                importlib.reload(entry_recovery)
                importlib.reload(daily_login_task)
                from live_run_binhdoanz_monster_loop import DirectAdbAdapter
                from daily_login_task import DailyLoginTask, DailyLoginConfig

                adapter = DirectAdbAdapter()
                def on_progress(step, msg):
                    lbl_status.config(text=f"[{step}] {msg}", fg="blue")
                    print(f"[DailyLogin] {step}: {msg}")

                cfg = DailyLoginConfig(modal_timeout_s=5.0)
                task = DailyLoginTask(adapter=adapter, config=cfg, on_progress=on_progress)
                result = task.run()
                last = task.last_result()
                summary = last.summary if last else result.name
                color = "green" if (last and last.success) else "red"
                lbl_status.config(text=f"Điểm Danh xong: {summary}", fg=color)
            except Exception as e:
                lbl_status.config(text=f"Lỗi Điểm Danh: {e}", fg="red")
                print(f"[GUI] Error in daily login task: {e}")
            finally:
                btn_start_daily_login.config(state="normal")

        active_thread = threading.Thread(target=_worker, daemon=True)
        active_thread.start()

    btn_start_daily_login = Button(tab_daily_login, text="🎁 Bắt Đầu Điểm Danh Ngày", command=do_run_daily_login, bg="#E91E63", fg="white", font=("Arial", 10, "bold"), pady=4)
    btn_start_daily_login.pack(fill="x", pady=(10, 2))

    # ========================================================
    # TAB 6: VIỆN TRỢ LIÊN MINH (ALLIANCE QUICK HELP)
    # ========================================================
    tab_alliance_help = Frame(notebook, padx=10, pady=8)
    notebook.add(tab_alliance_help, text="🤝 Viện Trợ LM")

    lbl_ah_info = Label(tab_alliance_help, text="Quét badge viện trợ Liên Minh tại Thành chính và bấm trợ giúp ngay lập tức.", font=("Arial", 8, "italic"), fg="#555")
    lbl_ah_info.pack(anchor="w", pady=(0, 6))

    lbl_ah_desc = Label(tab_alliance_help, text="• Phát hiện huy hiệu badge trên biểu tượng Liên Minh\n• Bấm 1 chạm trợ giúp tất cả thành viên trong bang hội\n• Xác minh badge biến mất, hoàn thành tức thì", justify="left", fg="#444")
    lbl_ah_desc.pack(anchor="w", pady=6)

    def do_run_alliance_help():
        nonlocal active_thread
        if is_busy():
            lbl_status.config(text="Có task đang chạy, vui lòng chờ...", fg="orange")
            return

        btn_start_alliance_help.config(state="disabled")
        lbl_status.config(text="Đang kiểm tra Viện Trợ Liên Minh...", fg="blue")

        def _worker():
            try:
                import importlib
                import entry_recovery
                import alliance_help_task
                import live_run_binhdoanz_monster_loop
                importlib.reload(entry_recovery)
                importlib.reload(alliance_help_task)
                from live_run_binhdoanz_monster_loop import DirectAdbAdapter
                from alliance_help_task import AllianceHelpTask, AllianceHelpConfig

                adapter = DirectAdbAdapter()
                def on_progress(step, msg):
                    lbl_status.config(text=f"[{step}] {msg}", fg="blue")
                    print(f"[AllianceHelp] {step}: {msg}")

                cfg = AllianceHelpConfig()
                task = AllianceHelpTask(adapter=adapter, config=cfg, on_progress=on_progress)
                result = task.run()
                last = task.last_result()
                summary = last.summary if last else result.name
                color = "green" if (last and last.success) else "red"
                lbl_status.config(text=f"Viện Trợ xong: {summary}", fg=color)
            except Exception as e:
                lbl_status.config(text=f"Lỗi Viện Trợ LM: {e}", fg="red")
                print(f"[GUI] Error in alliance help task: {e}")
            finally:
                btn_start_alliance_help.config(state="normal")

        active_thread = threading.Thread(target=_worker, daemon=True)
        active_thread.start()

    btn_start_alliance_help = Button(tab_alliance_help, text="🤝 Bắt Đầu Viện Trợ Liên Minh", command=do_run_alliance_help, bg="#3F51B5", fg="white", font=("Arial", 10, "bold"), pady=4)
    btn_start_alliance_help.pack(fill="x", pady=(10, 2))

    # ========================================================
    # TAB 7: KỸ NĂNG CHỈ HUY (COMMANDER SKILL - HARVEST)
    # ========================================================
    tab_commander_skill = Frame(notebook, padx=10, pady=8)
    notebook.add(tab_commander_skill, text="⚡ Kỹ Năng")

    lbl_cs_info = Label(tab_commander_skill, text="Tự động kiểm tra chấm đỏ và kích hoạt kỹ năng 'Thu Hoạch Nhanh'.", font=("Arial", 8, "italic"), fg="#555")
    lbl_cs_info.pack(anchor="w", pady=(0, 6))

    lbl_cs_desc = Label(tab_commander_skill, text="• Kiểm tra icon kỹ năng hồi chiêu xong (có chấm đỏ)\n• Mở ngăn kéo kỹ năng & chọn 'Thu Hoạch Nhanh'\n• Kích hoạt nhận tài nguyên & đóng drawer về Thành chính\n• An toàn 100%: Tuyệt đối không tiêu Kim Cương/Vàng", justify="left", fg="#444")
    lbl_cs_desc.pack(anchor="w", pady=6)

    def do_run_commander_skill():
        nonlocal active_thread
        if is_busy():
            lbl_status.config(text="Có task đang chạy, vui lòng chờ...", fg="orange")
            return

        btn_start_commander_skill.config(state="disabled")
        lbl_status.config(text="Đang kiểm tra Kỹ Năng Chỉ Huy...", fg="blue")

        def _worker():
            try:
                import importlib
                import entry_recovery
                import commander_skill_task
                import live_run_binhdoanz_monster_loop
                importlib.reload(entry_recovery)
                importlib.reload(commander_skill_task)
                from live_run_binhdoanz_monster_loop import DirectAdbAdapter
                from commander_skill_task import CommanderSkillTask, CommanderSkillConfig

                adapter = DirectAdbAdapter()
                def on_progress(step, msg):
                    lbl_status.config(text=f"[{step}] {msg}", fg="blue")
                    print(f"[CommanderSkill] {step}: {msg}")

                cfg = CommanderSkillConfig()
                task = CommanderSkillTask(adapter=adapter, config=cfg, on_progress=on_progress)
                result = task.run()
                last = task.last_result()
                summary = last.summary if last else result.name
                color = "green" if (last and last.success) else "red"
                lbl_status.config(text=f"Kỹ Năng xong: {summary}", fg=color)
            except Exception as e:
                lbl_status.config(text=f"Lỗi Kỹ Năng: {e}", fg="red")
                print(f"[GUI] Error in commander skill task: {e}")
            finally:
                btn_start_commander_skill.config(state="normal")

        active_thread = threading.Thread(target=_worker, daemon=True)
        active_thread.start()

    btn_start_commander_skill = Button(tab_commander_skill, text="⚡ Kích Hoạt Kỹ Năng Thu Hoạch", command=do_run_commander_skill, bg="#FF5722", fg="white", font=("Arial", 10, "bold"), pady=4)
    btn_start_commander_skill.pack(fill="x", pady=(10, 2))

    # ========================================================
    # TAB 8: THĂM DÒ SINH HÓA (BIOCHEMICAL EXPLORATION)
    # ========================================================
    tab_bio_explore = Frame(notebook, padx=10, pady=8)
    notebook.add(tab_bio_explore, text="🧬 Sinh Hóa")

    lbl_be_info = Label(tab_bio_explore, text="Mở Viện Sinh Hóa, thăm dò tài nguyên theo phẩm chất Tím > Lam > Lục.", font=("Arial", 8, "italic"), fg="#555")
    lbl_be_info.pack(anchor="w", pady=(0, 6))

    frame_be_params = Frame(tab_bio_explore)
    frame_be_params.pack(fill="x", pady=4)

    Label(frame_be_params, text="Số lượt thăm dò tối đa (1-3):").grid(row=0, column=0, sticky="w", pady=4)
    entry_be_rounds = Entry(frame_be_params, width=8)
    entry_be_rounds.insert(0, "3")
    entry_be_rounds.grid(row=0, column=1, sticky="e", pady=4)

    lbl_be_desc = Label(tab_bio_explore, text="• Tự nhận thưởng cũ nếu có trước đó\n• Làm mới miễn phí khi chưa có phẩm chất Tím\n• Tuyệt đối không tiêu vàng (dừng làm mới khi hết lượt free)\n• Thăm dò, nhận thưởng & trở về Thành chính an toàn", justify="left", fg="#444")
    lbl_be_desc.pack(anchor="w", pady=4)

    def do_run_bio_explore():
        nonlocal active_thread
        if is_busy():
            lbl_status.config(text="Có task đang chạy, vui lòng chờ...", fg="orange")
            return

        try:
            rounds = int(entry_be_rounds.get().strip())
            rounds = max(1, min(3, rounds))
        except ValueError:
            rounds = 3

        btn_start_bio_explore.config(state="disabled")
        lbl_status.config(text=f"Đang chạy Thăm Dò Sinh Hóa ({rounds} lượt)...", fg="blue")

        def _worker():
            try:
                import importlib
                import entry_recovery
                import bio_exploration_task
                import live_run_binhdoanz_monster_loop
                importlib.reload(entry_recovery)
                importlib.reload(bio_exploration_task)
                from live_run_binhdoanz_monster_loop import DirectAdbAdapter
                from bio_exploration_task import BioExplorationTask, BioExplorationConfig

                adapter = DirectAdbAdapter()
                def on_progress(step, msg):
                    lbl_status.config(text=f"[{step}] {msg}", fg="blue")
                    print(f"[BioExplore] {step}: {msg}")

                cfg = BioExplorationConfig(max_exploration_rounds=rounds)
                task = BioExplorationTask(adapter=adapter, config=cfg, on_progress=on_progress)
                result = task.run()
                last = task.last_result()
                summary = last.summary if last else result.name
                color = "green" if (last and last.success) else "red"
                lbl_status.config(text=f"Sinh Hóa xong: {summary}", fg=color)
            except Exception as e:
                lbl_status.config(text=f"Lỗi Sinh Hóa: {e}", fg="red")
                print(f"[GUI] Error in bio exploration task: {e}")
            finally:
                btn_start_bio_explore.config(state="normal")

        active_thread = threading.Thread(target=_worker, daemon=True)
        active_thread.start()

    btn_start_bio_explore = Button(tab_bio_explore, text="🧬 Bắt Đầu Thăm Dò Sinh Hóa", command=do_run_bio_explore, bg="#673AB7", fg="white", font=("Arial", 10, "bold"), pady=4)
    btn_start_bio_explore.pack(fill="x", pady=(10, 2))

    # ========================================================
    # TAB 9: CHIÊU MỘ SĨ QUAN (OFFICER RECRUITMENT)
    # ========================================================
    tab_officer_recruit = Frame(notebook, padx=10, pady=8)
    notebook.add(tab_officer_recruit, text="🎖 Sĩ Quan")

    lbl_or_info = Label(tab_officer_recruit, text="Chiêu mộ Thường x10 (khi >= 9 lệnh) và Chiêu mộ Miễn phí x1.", font=("Arial", 8, "italic"), fg="#555")
    lbl_or_info.pack(anchor="w", pady=(0, 6))

    var_or_normal = BooleanVar(value=True)
    chk_or_normal = Checkbutton(tab_officer_recruit, text="Chiêu mộ Thường x10 (khi đủ lệnh)", variable=var_or_normal, font=("Arial", 9))
    chk_or_normal.pack(anchor="w", pady=2)

    var_or_free = BooleanVar(value=True)
    chk_or_free = Checkbutton(tab_officer_recruit, text="Chiêu mộ Miễn phí x1 (khi có sẵn)", variable=var_or_free, font=("Arial", 9))
    chk_or_free.pack(anchor="w", pady=2)

    var_or_elite = BooleanVar(value=False)
    chk_or_elite = Checkbutton(tab_officer_recruit, text="Chiêu mộ Tinh Anh x10 (nếu >= 9 lệnh tinh anh)", variable=var_or_elite, font=("Arial", 9))
    chk_or_elite.pack(anchor="w", pady=2)

    frame_or_params = Frame(tab_officer_recruit)
    frame_or_params.pack(fill="x", pady=4)

    Label(frame_or_params, text="Ngưỡng lệnh thường tối thiểu (>=):").grid(row=0, column=0, sticky="w", pady=3)
    entry_or_threshold = Entry(frame_or_params, width=8)
    entry_or_threshold.insert(0, "9")
    entry_or_threshold.grid(row=0, column=1, sticky="e", pady=3)

    lbl_or_desc = Label(tab_officer_recruit, text="• Mở bảng điều khiển cạnh trái -> Trung tâm chiêu mộ\n• Tự động bấm tâm màn hình bỏ qua hiệu ứng mở thẻ\n• Tự bấm nút Xác Nhận xanh và thoát về Thành chính\n• An toàn 100%: Tuyệt đối không tiêu vàng/kim cương", justify="left", fg="#444")
    lbl_or_desc.pack(anchor="w", pady=4)

    def do_run_officer_recruit():
        nonlocal active_thread
        if is_busy():
            lbl_status.config(text="Có task đang chạy, vui lòng chờ...", fg="orange")
            return

        try:
            thresh = int(entry_or_threshold.get().strip())
        except ValueError:
            thresh = 9

        norm_opt = var_or_normal.get()
        free_opt = var_or_free.get()
        elite_opt = var_or_elite.get()

        btn_start_officer_recruit.config(state="disabled")
        lbl_status.config(text="Đang kiểm tra & Chiêu Mộ Sĩ Quan...", fg="blue")

        def _worker():
            try:
                import importlib
                import entry_recovery
                import officer_recruit_task
                import live_run_binhdoanz_monster_loop
                importlib.reload(entry_recovery)
                importlib.reload(officer_recruit_task)
                from live_run_binhdoanz_monster_loop import DirectAdbAdapter
                from officer_recruit_task import OfficerRecruitTask, OfficerRecruitConfig

                adapter = DirectAdbAdapter()
                def on_progress(step, msg):
                    lbl_status.config(text=f"[{step}] {msg}", fg="blue")
                    print(f"[OfficerRecruit] {step}: {msg}")

                cfg = OfficerRecruitConfig(
                    enable_normal_recruit=norm_opt,
                    enable_free_recruit=free_opt,
                    enable_elite_recruit=elite_opt,
                    recruit_advanced=elite_opt,
                    ticket_threshold=thresh,
                )
                task = OfficerRecruitTask(adapter=adapter, config=cfg, on_progress=on_progress)
                result = task.run()
                last = task.last_result() if hasattr(task, "last_result") else result
                summary = getattr(last, "summary", getattr(result, "summary", str(result)))
                color = "green" if getattr(last, "success", getattr(result, "success", False)) else "red"
                lbl_status.config(text=f"Chiêu Mộ Sĩ Quan xong: {summary}", fg=color)
            except Exception as e:
                lbl_status.config(text=f"Lỗi Chiêu Mộ: {e}", fg="red")
                print(f"[GUI] Error in officer recruit task: {e}")
            finally:
                btn_start_officer_recruit.config(state="normal")

        active_thread = threading.Thread(target=_worker, daemon=True)
        active_thread.start()

    btn_start_officer_recruit = Button(tab_officer_recruit, text="🎖 Bắt Đầu Chiêu Mộ Sĩ Quan", command=do_run_officer_recruit, bg="#8E24AA", fg="white", font=("Arial", 10, "bold"), pady=4)
    btn_start_officer_recruit.pack(fill="x", pady=(10, 2))

    # ========================================================
    # TAB 10: CHỮA THƯƠNG BỆNH VIỆN (WOUNDED HEALING)
    # ========================================================
    tab_wounded_heal = Frame(notebook, padx=10, pady=8)
    notebook.add(tab_wounded_heal, text="🏥 Chữa Thương")

    lbl_wh_info = Label(tab_wounded_heal, text="Thu thập lính đã hồi phục & Chữa thương binh trong Viện y tế.", font=("Arial", 8, "italic"), fg="#555")
    lbl_wh_info.pack(anchor="w", pady=(0, 6))

    var_wh_collect = BooleanVar(value=True)
    chk_wh_collect = Checkbutton(tab_wounded_heal, text="Thu thập lính đã hồi phục (Nút màu lam)", variable=var_wh_collect, font=("Arial", 9))
    chk_wh_collect.pack(anchor="w", pady=2)

    var_wh_heal = BooleanVar(value=True)
    chk_wh_heal = Checkbutton(tab_wounded_heal, text="Chữa thương binh (Nhãn đỏ -> Viện y tế -> Hồi phục)", variable=var_wh_heal, font=("Arial", 9))
    chk_wh_heal.pack(anchor="w", pady=2)

    var_wh_help = BooleanVar(value=True)
    chk_wh_help = Checkbutton(tab_wounded_heal, text="Bấm icon bắt tay nhờ Liên Minh viện trợ sau khi chữa", variable=var_wh_help, font=("Arial", 9))
    chk_wh_help.pack(anchor="w", pady=2)

    lbl_wh_desc = Label(tab_wounded_heal, text="• Mở bảng điều khiển cạnh trái -> Trung tâm hậu cần\n• Tự kiểm tra nút Thu thập lam & Nhãn chữa thương đỏ\n• Tự bấm Hồi phục xanh trong viện y tế\n• Bấm icon bắt tay trên nóc bệnh viện tại Thành chính", justify="left", fg="#444")
    lbl_wh_desc.pack(anchor="w", pady=6)

    def do_run_wounded_heal():
        nonlocal active_thread
        if is_busy():
            lbl_status.config(text="Có task đang chạy, vui lòng chờ...", fg="orange")
            return

        collect_opt = var_wh_collect.get()
        heal_opt = var_wh_heal.get()
        help_opt = var_wh_help.get()

        btn_start_wounded_heal.config(state="disabled")
        lbl_status.config(text="Đang kiểm tra & Chữa Thương Bệnh Viện...", fg="blue")

        def _worker():
            try:
                import importlib
                import entry_recovery
                import wounded_healing_task
                import live_run_binhdoanz_monster_loop
                importlib.reload(entry_recovery)
                importlib.reload(wounded_healing_task)
                from live_run_binhdoanz_monster_loop import DirectAdbAdapter
                from wounded_healing_task import WoundedHealingTask, WoundedHealingConfig

                adapter = DirectAdbAdapter()
                def on_progress(step, msg):
                    lbl_status.config(text=f"[{step}] {msg}", fg="blue")
                    print(f"[WoundedHealing] {step}: {msg}")

                cfg = WoundedHealingConfig(
                    enable_collect=collect_opt,
                    enable_heal=heal_opt,
                    enable_alliance_help=help_opt,
                )
                task = WoundedHealingTask(adapter=adapter, config=cfg, on_progress=on_progress)
                result = task.run()
                last = task.last_result() if hasattr(task, "last_result") else result
                summary = getattr(last, "summary", getattr(result, "summary", str(result)))
                color = "green" if getattr(last, "success", getattr(result, "success", False)) else "red"
                lbl_status.config(text=f"Chữa Thương xong: {summary}", fg=color)
            except Exception as e:
                lbl_status.config(text=f"Lỗi Chữa Thương: {e}", fg="red")
                print(f"[GUI] Error in wounded healing task: {e}")
            finally:
                btn_start_wounded_heal.config(state="normal")

        active_thread = threading.Thread(target=_worker, daemon=True)
        active_thread.start()

    btn_start_wounded_heal = Button(tab_wounded_heal, text="🏥 Bắt Đầu Chữa Thương & Thu Thập", command=do_run_wounded_heal, bg="#00897B", fg="white", font=("Arial", 10, "bold"), pady=4)
    btn_start_wounded_heal.pack(fill="x", pady=(10, 2))

    # ========================================================
    # TAB 11: QUYÊN GÓP KHOA KỸ (ALLIANCE TECH DONATION)
    # ========================================================
    tab_alliance_tech = Frame(notebook, padx=10, pady=8)
    notebook.add(tab_alliance_tech, text="🔬 Khoa Kỹ LM")

    lbl_at_info = Label(tab_alliance_tech, text="Quyên góp Khoa Kỹ Liên Minh (ưu tiên Ngôi Sao hoặc mục đầu).", font=("Arial", 8, "italic"), fg="#555")
    lbl_at_info.pack(anchor="w", pady=(0, 6))

    frame_at_params = Frame(tab_alliance_tech)
    frame_at_params.pack(fill="x", pady=4)

    Label(frame_at_params, text="Số lần quyên góp đơn tối đa (1-4):").grid(row=0, column=0, sticky="w", pady=3)
    entry_at_clicks = Entry(frame_at_params, width=8)
    entry_at_clicks.insert(0, "4")
    entry_at_clicks.grid(row=0, column=1, sticky="e", pady=3)

    var_at_quick = BooleanVar(value=True)
    chk_at_quick = Checkbutton(tab_alliance_tech, text="Chấp nhận 'Hoàn thành nhanh 12 lần' (nút màu lục)", variable=var_at_quick, font=("Arial", 9))
    chk_at_quick.pack(anchor="w", pady=2)

    lbl_at_desc = Label(tab_alliance_tech, text="• Kiểm tra slot quyên góp: nếu hết lượt (0/20) tự dừng sạch\n• Ưu tiên công nghệ có ngôi sao; nếu không có bấm item đầu\n• Popup hồi thời gian CD: Tự động bấm ESC đóng lại\n• Tuyệt đối không tiêu Kim Cương/Vàng", justify="left", fg="#444")
    lbl_at_desc.pack(anchor="w", pady=4)

    def do_run_alliance_tech():
        nonlocal active_thread
        if is_busy():
            lbl_status.config(text="Có task đang chạy, vui lòng chờ...", fg="orange")
            return

        try:
            clicks = int(entry_at_clicks.get().strip())
            clicks = max(1, min(4, clicks))
        except ValueError:
            clicks = 4

        quick_opt = var_at_quick.get()

        btn_start_alliance_tech.config(state="disabled")
        lbl_status.config(text=f"Đang chạy Quyên Góp Khoa Kỹ ({clicks} clicks)...", fg="blue")

        def _worker():
            try:
                import importlib
                import entry_recovery
                import alliance_tech_task
                import live_run_binhdoanz_monster_loop
                importlib.reload(entry_recovery)
                importlib.reload(alliance_tech_task)
                from live_run_binhdoanz_monster_loop import DirectAdbAdapter
                from alliance_tech_task import AllianceTechTask, AllianceTechConfig

                adapter = DirectAdbAdapter()
                def on_progress(step, msg):
                    lbl_status.config(text=f"[{step}] {msg}", fg="blue")
                    print(f"[AllianceTech] {step}: {msg}")

                cfg = AllianceTechConfig(
                    max_individual_donations=clicks,
                    accept_quick_donate=quick_opt,
                )
                task = AllianceTechTask(adapter=adapter, config=cfg, on_progress=on_progress)
                result = task.run()
                last = task.last_result() if hasattr(task, "last_result") else result
                summary = getattr(last, "summary", getattr(result, "summary", str(result)))
                color = "green" if getattr(last, "success", getattr(result, "success", False)) else "red"
                lbl_status.config(text=f"Khoa Kỹ xong: {summary}", fg=color)
            except Exception as e:
                lbl_status.config(text=f"Lỗi Khoa Kỹ: {e}", fg="red")
                print(f"[GUI] Error in alliance tech task: {e}")
            finally:
                btn_start_alliance_tech.config(state="normal")

        active_thread = threading.Thread(target=_worker, daemon=True)
        active_thread.start()

    btn_start_alliance_tech = Button(tab_alliance_tech, text="🔬 Bắt Đầu Quyên Góp Khoa Kỹ", command=do_run_alliance_tech, bg="#1E88E5", fg="white", font=("Arial", 10, "bold"), pady=4)
    btn_start_alliance_tech.pack(fill="x", pady=(10, 2))

    # ========================================================
    # TAB 12: THU HOẠCH THÀNH (CITY HARVEST)
    # ========================================================
    tab_city_harvest = Frame(notebook, padx=10, pady=8)
    notebook.add(tab_city_harvest, text="🌾 Thu Hoạch")

    lbl_ch_info = Label(tab_city_harvest, text="Thu hoạch toàn bộ tài nguyên (Lúa, Dầu, Thép, Khoáng) trong Thành chính.", font=("Arial", 8, "italic"), fg="#555")
    lbl_ch_info.pack(anchor="w", pady=(0, 6))

    lbl_ch_desc = Label(tab_city_harvest, text="• Ổn định màn hình Thành chính & dọn dẹp các banner quảng cáo\n• Tự động kích hoạt rung giả lập (Native Shake / Rock)\n• Tài nguyên tự động bay về kho chỉ trong 2.5s\n• Xác minh trạng thái sau thu hoạch an toàn", justify="left", fg="#444")
    lbl_ch_desc.pack(anchor="w", pady=4)

    def do_run_city_harvest():
        nonlocal active_thread
        if is_busy():
            lbl_status.config(text="Có task đang chạy, vui lòng chờ...", fg="orange")
            return

        btn_start_city_harvest.config(state="disabled")
        lbl_status.config(text="Đang chạy Thu Hoạch Thành Chính...", fg="blue")

        def _worker():
            try:
                import importlib
                import entry_recovery
                import city_harvest_task
                import live_run_binhdoanz_monster_loop
                importlib.reload(entry_recovery)
                importlib.reload(city_harvest_task)
                from live_run_binhdoanz_monster_loop import DirectAdbAdapter
                from city_harvest_task import CityHarvestTask, CityHarvestConfig, CityHarvestResult

                adapter = DirectAdbAdapter()
                def on_progress(step, msg):
                    lbl_status.config(text=f"[{step}] {msg}", fg="blue")
                    print(f"[CityHarvest] {step}: {msg}")

                cfg = CityHarvestConfig(
                    max_stabilize_attempts=4,
                    post_shake_delay_s=2.5,
                    timeout_s=30.0,
                )
                task = CityHarvestTask(adapter=adapter, config=cfg, on_progress=on_progress)
                result = task.run()
                color = "green" if result == CityHarvestResult.SUCCESS else "red"
                lbl_status.config(text=f"Thu Hoạch xong: {result.value}", fg=color)
            except Exception as e:
                lbl_status.config(text=f"Lỗi Thu Hoạch: {e}", fg="red")
                print(f"[GUI] Error in city harvest task: {e}")
            finally:
                btn_start_city_harvest.config(state="normal")

        active_thread = threading.Thread(target=_worker, daemon=True)
        active_thread.start()

    btn_start_city_harvest = Button(tab_city_harvest, text="🌾 Bắt Đầu Thu Hoạch Thành", command=do_run_city_harvest, bg="#E65100", fg="white", font=("Arial", 10, "bold"), pady=4)
    btn_start_city_harvest.pack(fill="x", pady=(10, 2))

    # ========================================================
    # TAB 13: CHIÊU MỘ QUÂN ĐỘI (ARMY RECRUITMENT & COLLECTION)
    # ========================================================
    tab_army = Frame(notebook, padx=10, pady=8)
    notebook.add(tab_army, text="🪖 Quân Đội")

    lbl_army_info = Label(tab_army, text="Chiêu mộ lính mới & Thu gom lính đã luyện xong tại 4 Doanh Trại / Xưởng Cơ giới.", font=("Arial", 8, "italic"), fg="#555")
    lbl_army_info.pack(anchor="w", pady=(0, 6))

    frame_army_mode = Frame(tab_army)
    frame_army_mode.pack(fill="x", pady=2)

    var_army_mode = StringVar(value="ALL")
    Radiobutton(frame_army_mode, text="Chiêu mộ & Thu gom", variable=var_army_mode, value="ALL").pack(side="left", padx=4)
    Radiobutton(frame_army_mode, text="Chỉ thu gom lính", variable=var_army_mode, value="COLLECT_ONLY").pack(side="left", padx=4)
    Radiobutton(frame_army_mode, text="Chỉ chiêu mộ", variable=var_army_mode, value="RECRUIT_ONLY").pack(side="left", padx=4)

    frame_army_cfg = Frame(tab_army)
    frame_army_cfg.pack(fill="x", pady=4)

    Label(frame_army_cfg, text="Cấp độ lính (Level 1-10, để trống: mặc định):").grid(row=0, column=0, sticky="w", pady=2)
    entry_army_lvl = Entry(frame_army_cfg, width=6)
    entry_army_lvl.grid(row=0, column=1, sticky="w", padx=6, pady=2)

    Label(frame_army_cfg, text="Loại quân trên thanh chọn:").grid(row=1, column=0, sticky="w", pady=2)
    frame_army_slot = Frame(frame_army_cfg)
    frame_army_slot.grid(row=1, column=1, sticky="w", padx=6, pady=2)
    var_army_slot = IntVar(value=1)
    Radiobutton(frame_army_slot, text="Loại 1 (Trái)", variable=var_army_slot, value=1).pack(side="left", padx=2)
    Radiobutton(frame_army_slot, text="Loại 2 (Phải)", variable=var_army_slot, value=2).pack(side="left", padx=2)

    lbl_army_desc = Label(tab_army, text="• Tự quét 4 vị trí trại lính rảnh (IDLE) và thu gom nút màu cam\n• Chọn tab cấp độ và loại quân (slot 1 trái / slot 2 phải) theo cấu hình\n• An toàn tuyệt đối: TUYỆT ĐỐI không tiêu Gói tài nguyên hay Kim cương/Vàng\n• Tự thoát về Thành chính an toàn", justify="left", fg="#444")
    lbl_army_desc.pack(anchor="w", pady=4)

    def do_run_army():
        nonlocal active_thread
        if is_busy():
            lbl_status.config(text="Có task đang chạy, vui lòng chờ...", fg="orange")
            return

        mode = var_army_mode.get()
        lvl_str = entry_army_lvl.get().strip()
        target_lvl = None
        if lvl_str.isdigit():
            target_lvl = int(lvl_str)

        selected_slot = var_army_slot.get()
        if selected_slot not in (1, 2):
            selected_slot = 1

        btn_start_army.config(state="disabled")
        lbl_status.config(text=f"Đang chạy Tác vụ Quân Đội ({mode}, Slot {selected_slot})...", fg="blue")

        def _worker():
            try:
                import importlib
                import entry_recovery
                import army_task
                import live_run_binhdoanz_monster_loop
                importlib.reload(entry_recovery)
                importlib.reload(army_task)
                from live_run_binhdoanz_monster_loop import DirectAdbAdapter
                from army_task import ArmyTask, ArmyConfig

                adapter = DirectAdbAdapter()
                cfg_kwargs = {"use_resources": False, "troop_slot": selected_slot}
                if target_lvl is not None:
                    cfg_kwargs["target_level"] = target_lvl
                cfg = ArmyConfig(**cfg_kwargs)
                task = ArmyTask(adapter=adapter, config=cfg)
                task.initialize()

                if mode == "COLLECT_ONLY":
                    lbl_status.config(text="Đang thu gom lính...", fg="blue")
                    res = task.run_collection()
                elif mode == "RECRUIT_ONLY":
                    lbl_status.config(text=f"Đang chiêu mộ lính (Slot {selected_slot})...", fg="blue")
                    res = task.run_recruitment(target_level=target_lvl, troop_slot=selected_slot)
                else:
                    lbl_status.config(text=f"Đang chiêu mộ (Slot {selected_slot}) & thu gom lính...", fg="blue")
                    res = task.run(target_level=target_lvl, troop_slot=selected_slot)

                summary = res.summary if hasattr(res, "summary") else str(res.result_type)
                color = "green" if res.success else "red"
                lbl_status.config(text=f"Quân Đội xong: {summary}", fg=color)
            except Exception as e:
                lbl_status.config(text=f"Lỗi Quân Đội: {e}", fg="red")
                print(f"[GUI] Error in army task: {e}")
            finally:
                btn_start_army.config(state="normal")

        active_thread = threading.Thread(target=_worker, daemon=True)
        active_thread.start()

    btn_start_army = Button(tab_army, text="🪖 Bắt Đầu Quân Đội (Chiêu Mộ / Thu Gom)", command=do_run_army, bg="#2E7D32", fg="white", font=("Arial", 10, "bold"), pady=4)
    btn_start_army.pack(fill="x", pady=(10, 2))


    # --- STATUS BAR ---
    lbl_status = Label(root, text="Sẵn sàng (Ready)", font=("Arial", 9), fg="#333", relief="sunken", anchor="w", padx=8, pady=4)
    lbl_status.pack(side="bottom", fill="x")

    root.mainloop()





def debug():
    image = imageio.imread("screenshots/strongest_commander_problem.png")
    proc_cross_nation_global_ranking_page(None, data, image, 385, "frenzy")



def main():
    op_pywinauto()
    #extract_strongest_commander_ranking(None)



if __name__ == "__main__":
    #debug()
    main()
    ...



#test_pywinauto()
#data = op_extract_ranking()

#pp.pprint(data)

