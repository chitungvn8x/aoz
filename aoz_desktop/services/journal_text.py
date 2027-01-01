"""Words for the log screen: result codes and the short notes of the tasks, said the way a person would."""
from __future__ import annotations

import re
from typing import Dict, Tuple

from aoz_desktop.services.phone_alert_service import CODE_TEXT

# Done / nothing to do / not possible now, better next time. Everything else is a failure.
OK: Dict[str, str] = {
    "SUCCESS": "", "SUCCESS_MAIN_CITY": "Đã nhận thưởng nhiệm vụ", "SUCCESS_WORLD_MAP": "", "COMPLETED": "", "PARTIAL_SUCCESS": "Làm được một phần",
    "CONGRATULATIONS_REWARD_REACHED": "Đã nhận quà trong thư", "ALL_HELPED": "Đã giúp đồng minh", "SKILL_ACTIVATED": "Đã dùng kỹ năng",
    "EXPLORATION_DISPATCHED": "Đã gửi đội thám hiểm", "HEALING_STARTED": "Đã bắt đầu chữa thương", "RECRUITED": "Đã chiêu mộ",
    "TEST_LIMIT_REACHED": "Đã xuất đủ số đoàn quân", "HELP_SENT": "Đã nhờ liên minh giúp", "UPGRADE_CONFIRMED": "Đã bắt đầu nâng cấp",
    "CREATED": "Đã tạo tài khoản và đổi tên thành phố", "ALREADY_CREATED": "Tài khoản đã có sẵn", "GROWTH_COMPLETE": "Đã nhận hết thưởng tăng trưởng",
}
SKIP: Dict[str, str] = {
    "NOTHING_DONE": "Lượt này không có gì để làm",
    "NO_REWARD_MAIL": "Thư không có quà", "NO_UNREAD_MAIL": "Không có thư mới", "NO_QUEST_REWARD_AVAILABLE": "Chưa có thưởng nhiệm vụ nào để nhận",
    "NO_EXPLORATION_AVAILABLE": "Chưa có lượt thám hiểm", "NO_HELP_NEEDED": "Không ai cần giúp", "SKILL_ON_COOLDOWN": "Kỹ năng đang hồi",
    "SKIPPED_NO_DONATION": "Hết lượt cống hiến", "QUEUE_FULL": "Các đoàn quân đang ở ngoài thành", "OUT_OF_MOBILITY": "Hết thể lực",
    "QUEUE_BUSY": "Đội xây đang bận, để lượt sau", "ALL_SLOTS_BUSY": "Các ô đều đang bận", "INSUFFICIENT_RESOURCES": "Thiếu tài nguyên, để lượt sau",
    "GOLD_CONFIRMATION_BLOCKED": "Thiếu tài nguyên, rương trong túi không đủ, bot không dùng vàng",
    "RESOURCES_LACKING": "Thiếu tài nguyên, để lượt sau", "NO_RECRUIT_AVAILABLE": "Chưa có lượt chiêu mộ miễn phí", "NO_TROOPS": "Không còn quân để đi",
    "NO_TROOPS_AVAILABLE": "Không còn quân để đi", "NO_WOUNDED_OR_ACTION_NEEDED": "Không có thương binh", "NO_CHANCES_REMAINING": "Hết lượt trong ngày",
    "ALREADY_CLAIMED": "Đã nhận từ trước", "SKIPPED_ALREADY_CLAIMED": "Đã nhận từ trước", "SKIPPED_DISABLED": "Việc này đang tắt",
    "INSUFFICIENT_TICKETS": "Không đủ vé", "TARGET_LEVEL_REACHED": "Đã đạt cấp mong muốn", "BLOCKED_BY_CITY_HALL": "Phải nâng Chủ thành trước",
    "DAILY_NO_REWARD": "Chưa có thưởng ngày", "DAILY_ALL_OPENED": "Đã mở hết rương ngày", "RESOURCE_LOCKED": "Tài nguyên này chưa mở khóa",
    "GOLD_REQUIRED_ABORTED": "Cần dùng vàng nên bot không bấm", "RESOURCE_REQUIRED_NOT_ALLOWED": "Cần dùng tài nguyên không cho phép",
    "CREATION_LIMIT": "Game báo tạo nhân vật quá nhiều lần, thử lại sau", "TIME_LIMIT": "Hết giờ, lượt sau làm tiếp", "OUT_OF_SPEEDUPS": "Hết tăng tốc phù hợp",
}
FAIL: Dict[str, str] = {
    "TECHNICAL_FAILURE": "Bot không làm được bước này trên màn hình game", "TECHNICAL": "Bot không làm được bước này trên màn hình game",
    "FAILED": "Không làm xong việc này", "STUCK": "Bot bị kẹt, không đi tiếp được",
    "ENTRY_STATE_INVALID": "Không về được thành phố để bắt đầu việc này", "MAX_STEPS_EXCEEDED": "Đã thử nhiều lần mà không về được đúng màn hình",
    "UNSAFE_ENTRY_FOR_RETRY": "Không về được thành phố nên không thử lại", "UNKNOWN_STATE": "Game hiện một màn hình bot không nhận ra",
    "UNKNOWN": "Game hiện một màn hình bot không nhận ra", "UNKNOWN_POPUP": "Game hiện một cửa sổ lạ",
    "DETAIL_MODAL_LOAD_FAILED": "Bảng cống hiến không mở ra", "MAIL_SCREEN_NOT_DETECTED": "Không mở được hòm thư",
    "MAIL_CLICK_FAILED": "Không bấm được nút thư", "DRAWER_OPEN_FAILED": "Bảng kỹ năng không mở ra", "SKILL_NOT_FOUND": "Không thấy kỹ năng này",
    "QUEST_NOT_OPENED": "Không mở được bảng nhiệm vụ", "GROWTH_LOOP_EXCEEDED": "Nhận thưởng nhiều lần mà bảng nhiệm vụ không đổi",
    "TRANSITION_FAILED": "Không chuyển được giữa thành phố và bản đồ", "SCREEN_TRANSITION_TIMEOUT": "Chờ chuyển màn hình quá lâu",
    "RESET_TO_MAIN_ZONE_FAILED": "Không đưa được góc nhìn về giữa thành phố", "CAMERA_RESET_FAILED": "Không đưa được góc nhìn về giữa thành phố",
    "ZONE00_RESET_FAILED": "Không đưa được góc nhìn về giữa thành phố", "MAIN_ZONE_RESET_FAILED": "Không đưa được góc nhìn về giữa thành phố",
    "MONSTER_NOT_FOUND": "Không tìm thấy quái đúng cấp", "RESOURCE_NOT_FOUND": "Không tìm thấy mỏ phù hợp", "RESOURCE_SEARCH_FAILED": "Không tìm được mỏ",
    "GAME_CLOSED": "Game bị tắt giữa chừng", "BUILDING_NOT_FOUND": "Không tìm thấy công trình", "TARGET_NOT_FOUND": "Không tìm thấy công trình",
    "WRONG_BUILDING": "Mở nhầm công trình", "SCAN_INCOMPLETE": "Chưa xem hết được thành phố", "NAVIGATION_REFERENCE_LOST": "Mất dấu vị trí trong thành phố",
    "ACTION_OUTCOME_UNVERIFIED": "Đã bấm nhưng không thấy kết quả", "UPGRADE_NOT_CONFIRMED": "Đã bấm nâng cấp nhưng game chưa nhận",
    "RECRUIT_CENTER_NOT_FOUND": "Không tìm thấy trung tâm chiêu mộ", "EXIT_RECOVERY_FAILED": "Làm xong nhưng không về được thành phố",
    "ENTRY_RECOVERY_FAILED": "Không về được thành phố", "MAIN_CITY_UNREACHABLE": "Không về được thành phố", "TIMEOUT": "Chờ game quá lâu",
    "CAPTURE_FAILED": "Không chụp được màn hình máy", "UNLINKED_CHARACTER": "Nhân vật đang mở chưa liên kết tài khoản, tạo mới sẽ mất nó. Hãy liên kết trước",
    "NAME_TAKEN": "Tên này đã có người dùng trong game, cần đặt tên khác", "RENAME_NOT_FREE": "Đổi tên đang tốn vàng nên bot không bấm",
    "REGISTER_FAILED": "Game không nhận mẫu đăng ký", "CREDENTIAL_ERROR": "Sai tên đăng nhập hoặc mật khẩu", "LOGIN_FAILED": "Đăng nhập xong nhưng game không vào thành phố",
    "LANDMARK_MISSING": "Không thấy nút cần bấm để đổi tài khoản", "LANDMARK_NOT_FOUND": "Không thấy nút cần bấm", "DEVICE_ERROR": "Mất kết nối với máy",
    "CANCELLED": "Bạn đã bấm dừng", "SAFETY_VIOLATION": "Bot dừng để an toàn", "PAID_RESOURCE_DETECTED": "Cần trả tiền hoặc vàng nên bot dừng",
}
ALIAS = {"CLOSED": "GAME_CLOSED", "DETAIL_MODAL": "DETAIL_MODAL_LOAD_FAILED", "DRAWER": "DRAWER_OPEN_FAILED"}
_KNOWN = {**FAIL, **SKIP, **OK}

# The city tasks write their notes without accents (their windows are matched against such text).
_PLAIN = [line.split("|") for line in """
Khong con tang toc dung duoc ma khong lang phi|Đã dùng hết tăng tốc phù hợp
Thieu tai nguyen, ruong trong tui khong du (khong dung vang)|Thiếu tài nguyên, rương trong túi không đủ
cong trinh con|công trình còn
trong luc cho da nang|trong lúc chờ đã nâng
khong co viec phu nao hop|không có việc phụ nào hợp
Ke hoach 7 ngay chua co qua moi|Kế hoạch 7 ngày chưa có quà mới
Khong thay Ke hoach 7 ngay (da het 7 ngay)|Đã hết 7 ngày, không còn kế hoạch này
phan qua Ke hoach 7 ngay|phần quà Kế hoạch 7 ngày
Da nhan|Đã nhận
Khieu chien 7 ngay|Khiêu chiến 7 ngày
khieu chien|khiêu chiến
thua tran sau|thua trận sau
de luot sau vi con xe chua ve|để lượt sau vì còn xe chưa về
dung vi khong thay Nhiem vu khiêu chiến|dừng vì không thấy Nhiệm vụ khiêu chiến
het gio, lan sau danh tiep|hết giờ, lần sau đánh tiếp
Het luot trong ngay|hết lượt trong ngày
Da lam het viec mien phi|Đã làm hết việc miễn phí
co o dat can them quan moi chiem duoc|có ô đất cần thêm quân mới chiếm được
doi xay dung dang ranh|đội xây đang rảnh
doi xay dung dang ban|đội xây đang bận
doi xay dung con|đội xây còn
Xong|Xong
chuong|chương
lam|làm
nhiem vu|nhiệm vụ
nhan thuong cap Chu thanh|nhận thưởng cấp Chủ thành
con cho|còn chờ
chua du dieu kien nghien cuu|chưa đủ điều kiện nghiên cứu
can danh zombie ngoai ban do|cần đánh zombie ngoài bản đồ
khong toi duoc noi làm nhiệm vụ|không tới được nơi làm nhiệm vụ
can cong trinh khac truoc|cần công trình khác trước
chua ai trong lien minh can tro giup|chưa ai trong liên minh cần trợ giúp
khai phá xong: Khai pha xong|khai phá xong
Khai pha xong|Khai phá xong
Chu thanh len|Chủ thành lên
Chu thanh da nang xong|Chủ thành đã nâng xong
Chu thanh dang len|Chủ thành đang lên
Chu thanh dang|Chủ thành đang
Chu thanh da Lv|Chủ thành đã Lv
bang nang cap ghi|bảng nâng cấp ghi
xong se chiem khu dat cuoi|xong sẽ chiếm khu đất cuối
khong con o dat nao de khai pha|không còn ô đất nào để khai phá
Het Ke hoach giai cuu va khong con o dat nao doi nang Chu thanh|Hết Kế hoạch giải cứu và không còn ô đất nào để đi
Mo Ke hoach giai cuu nhieu lan ma khong tien trien|Mở Kế hoạch giải cứu nhiều lần mà không tiến triển
het tang toc phu hop|hết tăng tốc phù hợp
dang nang|đang nâng
Khong nhan ra man hinh qua lau|Game hiện một màn hình bot không nhận ra quá lâu
Het thoi gian toi da cua task|Hết thời gian tối đa của việc này
Ket o man hinh|Kẹt ở màn hình
Game bao tao nhan vat qua nhieu lan, hay thu lai sau|Game báo tạo nhân vật quá nhiều lần, thử lại sau
Game khong mo form dang ky sau khi bam tao moi|Game không mở mẫu đăng ký sau khi bấm tạo mới
Nhan vat dang mo chua lien ket; tao moi se mat no vinh vien. Hay lien ket no hoac doi sang tai khoan da lien ket roi chay lai|Nhân vật đang mở chưa liên kết, tạo mới sẽ mất nó. Hãy liên kết hoặc đổi sang tài khoản đã liên kết rồi chạy lại
Da tao tai khoan va doi ten thanh pho|Đã tạo tài khoản và đổi tên thành phố
Man hinh tai game qua lau|Màn hình tải game quá lâu
Khong chup duoc man hinh|Không chụp được màn hình
Giai phong quang truong that bai|Giải phóng quảng trường thất bại
Khong doc duoc cap Chu thanh|Không đọc được cấp Chủ thành
thang|thắng
tran|trận
phut|phút
khong|không
tu Lv.|từ Lv.
""".strip().splitlines()]
_BUILDINGS = {"oil_refinery": "Nhà máy lọc dầu", "farm": "Nông trại", "steel_mill": "Nhà máy thép", "mine": "Mỏ", "hospital": "Bệnh viện",
              "warehouse": "Nhà kho", "barracks": "Doanh trại", "city_hall": "Chủ thành"}
_PLAIN_RE = [(re.compile(rf"(?<!\w){re.escape(a)}(?!\w)" if a[-1].isalnum() else rf"(?<!\w){re.escape(a)}"), b) for a, b in _PLAIN]
_ACCENT = re.compile(r"[à-ỹđÀ-ỸĐ]")
_FALLEN = re.compile(r"^(?:\w+ result=|(?:Email read|Quest reward claim|Monster attack) result: |Gather completed with result: )([A-Z_]+)")


def with_accents(text: str) -> str:
    for pattern, good in _PLAIN_RE:
        text = pattern.sub(good, text)
    text = re.sub(r"(\d) lan\b", r"\1 lần", text)
    for key, name in _BUILDINGS.items():
        text = re.sub(rf"\b{key}\b", name, text)
    return text[:1].upper() + text[1:]


def bare(code: str) -> str:
    """ERR-SW-LOGIN-FAILED, ERR_QUEUE_BUSY -> the part the tables know."""
    text = re.sub(r"^ERR[-_]", "", str(code or "").strip().upper()).replace("-", "_")
    text = re.sub(r"^(SW|CS|CE|BE|DL|AH|AC)_", "", text)
    return ALIAS.get(text, text)


def code_text(code: str) -> str:
    return CODE_TEXT.get(str(code or "")) or _KNOWN.get(bare(code), "")


def split_summary(summary: str) -> Tuple[str, str]:
    """(result code, note for the user) of what a task says at its end. "" where there is nothing to say."""
    text = str(summary or "").strip().rstrip(".")
    match = _FALLEN.match(text)
    if match:
        code = match.group(1)
        parts = [_KNOWN.get(code, "")]
        sent = re.search(r"dispatched=(\d+)", text)
        if sent and int(sent.group(1)):
            parts.insert(0, f"Đã đánh {sent.group(1)} trận")
        donated = re.search(r"donated=(\d+)", text)
        if donated and int(donated.group(1)):
            parts = [f"Đã cống hiến {donated.group(1)} lần"]
        rest = text.split("; ", 1)[1] if text.startswith("Monster") and "; " in text else ""
        return code, ". ".join(p for p in (*parts, with_accents(rest) if rest else "") if p)
    match = re.match(r"Recruited (\d+), Collected (\d+)", text)
    if match:
        made, got = map(int, match.groups())
        return ("SUCCESS" if made or got else "NOTHING_DONE"), f"Luyện {made} đợt lính, nhận {got} đợt" if made or got else "Không luyện được đợt lính nào"
    match = re.search(r"wounded healing cycle: collected=(\w+), healing_started=(\w+)", text)
    if match:
        done = [say for flag, say in zip(match.groups(), ("đã nhận quân lành", "đã chữa đợt mới")) if flag == "True"]
        return "SUCCESS", ", ".join(done).capitalize()
    for pattern, code in ((r"No healed troops", "NO_WOUNDED_OR_ACTION_NEEDED"), (r"No free officer recruit", "NO_RECRUIT_AVAILABLE"),
                          (r"Gather queue full", "QUEUE_FULL"), (r"Recruitment finished", "RECRUITED"),
                          (r".*(Operation cancelled|stop request)", "CANCELLED"), (r"([A-Z]+_[A-Z_]+):", "")):
        match = re.match(pattern, text)
        if match:
            code = code or match.group(1)
            return code, _KNOWN.get(code, "")
    said = with_accents(text)
    return "", said if _ACCENT.search(said) else ""


def failure_text(result: str, error_code: str, summary: str) -> str:
    """Why a task failed, in one sentence."""
    code, note = split_summary(summary)
    for text in (note if code != "SUCCESS" else "", code_text(result) if bare(result) != "FAILED" else "", code_text(error_code), code_text(result)):
        if text:
            return text
    return "Bot gặp màn hình không như mong đợi"


def reason_text(reason: str) -> Tuple[str, str]:
    """(code, sentence) of the reason a phone was stopped for."""
    text = str(reason or "").strip()
    match = re.match(r"^\[([A-Z0-9_]+)\]\s*", text)
    code, detail = (match.group(1), text[match.end():]) if match else ("", text)
    said = [code_text(code)] if code else []
    if re.search(r"Entry contract violation|requires ENTRY", detail):
        said.append("Game không về được đúng màn hình để bắt đầu việc")
    elif "failed EXIT contract" in detail:
        said.append("Làm xong việc nhưng game không về được thành phố")
    elif "Safe-skip về Main City thất bại" in detail:
        tail = detail.split(" lỗi: ", 1)[-1]
        said.append("Việc bị lỗi và game không về được thành phố. " + failure_text("", "", tail))
    elif "failed to launch" in detail:
        said.append("Không mở được game")
    elif "failed to start or reach ADB" in detail:
        said.append("Không mở được LDPlayer")
    else:
        vn = re.sub(r"Account switch failed for account: \S+", "", detail).strip(" .")
        if _ACCENT.search(vn):
            said.append(vn)
    said = list(dict.fromkeys(s.rstrip(".") for s in said if s))
    return code, ". ".join(said) + "." if said else "Bot dừng máy này vì không tự xử lý được."
