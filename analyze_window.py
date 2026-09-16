"""Phan tich LDPlayer window - xac dinh game area."""
import ctypes
import ctypes.wintypes as wintypes
import re
import numpy as np
import cv2

# Tim LDPlayer window
hwnd = None

EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

def find_callback(h, lparam):
    global hwnd
    length = ctypes.windll.user32.GetWindowTextLengthW(h)
    if length > 0:
        buff = ctypes.create_unicode_buffer(length + 1)
        ctypes.windll.user32.GetWindowTextW(h, buff, length + 1)
        if re.match('.*LDPlayer.*', buff.value):
            hwnd = h
            return False
    return True

ctypes.windll.user32.EnumWindows(EnumWindowsProc(find_callback), 0)

if not hwnd:
    print('LDPlayer not found')
    exit()

# Move window to (0,0) voi size 542x995
ctypes.windll.user32.MoveWindow(hwnd, 0, 0, 542, 995, True)

print('=== PHAN TICH LDPlayer WINDOW ===')
print()

# 1. Window rect (toan bo window frame)
window_rect = wintypes.RECT()
ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(window_rect))
ww = window_rect.right - window_rect.left
wh = window_rect.bottom - window_rect.top
print(f'Window Rect:  left={window_rect.left}, top={window_rect.top}, right={window_rect.right}, bottom={window_rect.bottom}')
print(f'Window Size:  {ww}x{wh}')
print()

# 2. Client rect (vung render chu trong)
client_rect = wintypes.RECT()
ctypes.windll.user32.GetClientRect(hwnd, ctypes.byref(client_rect))
cw = client_rect.right - client_rect.left
ch = client_rect.bottom - client_rect.top
print(f'Client Rect:  left={client_rect.left}, top={client_rect.top}, right={client_rect.right}, bottom={client_rect.bottom}')
print(f'Client Size:  {cw}x{ch}')
print()

# 3. Phan tich gia tri
print('=== PHAN TICH CHENH LECH ===')
print(f'Window vs Client: {ww}x{wh} vs {cw}x{ch}')
print(f'  Width diff:  {ww - cw}px')
print(f'  Height diff: {wh - ch}px')
print()

# 4. Kiem tra child windows
print('=== CHILD WINDOWS ===')

def enum_children(h, lparam):
    length = ctypes.windll.user32.GetWindowTextLengthW(h)
    title = ''
    if length > 0:
        buff = ctypes.create_unicode_buffer(length + 1)
        ctypes.windll.user32.GetWindowTextW(h, buff, length + 1)
        title = buff.value
    
    child_rect = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(h, ctypes.byref(child_rect))
    cw2 = child_rect.right - child_rect.left
    ch2 = child_rect.bottom - child_rect.top
    
    cls_buff = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetClassNameW(h, cls_buff, 256)
    
    print(f'  Child: hwnd={h}, class="{cls_buff.value}", title="{title}", rect=({child_rect.left},{child_rect.top})-({child_rect.right},{child_rect.bottom}) size={cw2}x{ch2}')
    return True

EnumChildrenProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
ctypes.windll.user32.EnumChildWindows(hwnd, EnumChildrenProc(enum_children), 0)
print()

# 5. Chup full screenshot
print('=== CHUP SCREENSHOT ===')

class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]

def capture_window(hwnd):
    rect = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    
    hwndDC = ctypes.windll.user32.GetDC(hwnd)
    mfcDC = ctypes.windll.gdi32.CreateCompatibleDC(hwndDC)
    saveBitMap = ctypes.windll.gdi32.CreateCompatibleBitmap(hwndDC, width, height)
    ctypes.windll.gdi32.SelectObject(mfcDC, saveBitMap)
    ctypes.windll.user32.PrintWindow(hwnd, mfcDC, 3)
    
    bmpinfo = BITMAPINFOHEADER()
    bmpinfo.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmpinfo.biWidth = width
    bmpinfo.biHeight = -height
    bmpinfo.biPlanes = 1
    bmpinfo.biBitCount = 32
    bmpinfo.biCompression = 0
    
    buf = ctypes.create_string_buffer(width * height * 4)
    ctypes.windll.gdi32.GetDIBits(mfcDC, saveBitMap, 0, height, buf, ctypes.byref(bmpinfo), 0)
    
    img = np.frombuffer(buf, dtype=np.uint8).reshape((height, width, 4))
    img = img[:, :, :3]
    
    ctypes.windll.gdi32.DeleteObject(saveBitMap)
    ctypes.windll.gdi32.DeleteDC(mfcDC)
    ctypes.windll.user32.ReleaseDC(hwnd, hwndDC)
    
    return img

full_img = capture_window(hwnd)
print(f'Full screenshot: {full_img.shape[1]}x{full_img.shape[0]}')

# Luu debug
cv2.imwrite('debug_full_window.png', cv2.cvtColor(full_img, cv2.COLOR_RGB2BGR))
print('Saved: debug_full_window.png')
print()

# 6. Phan tich pixel de tim game area
print('=== PHAN TICH PIXEL ===')
print('Tim vung render game (khong phai title bar/toolbar)...')

# Kiem trahang dau tien (co phai title bar khong?)
row_0 = full_img[0, :, :]
row_mid = full_img[wh//2, :, :]
row_bottom = full_img[-1, :, :]

print(f'Row 0 (top) average color:    R={row_0[:,0].mean():.0f} G={row_0[:,1].mean():.0f} B={row_0[:,2].mean():.0f}')
print(f'Row mid average color:        R={row_mid[:,0].mean():.0f} G={row_mid[:,1].mean():.0f} B={row_mid[:,2].mean():.0f}')
print(f'Row bottom average color:     R={row_bottom[:,0].mean():.0f} G={row_bottom[:,1].mean():.0f} B={row_bottom[:,2].mean():.0f}')
print()

# Kiem tra tung hang de tim noi bat dau game content
print('Scanning rows for game content boundary...')
prev_row_mean = None
boundary_top = 0
for y in range(wh):
    row = full_img[y, :, :]
    row_mean = row.mean()
    if prev_row_mean is not None:
        diff = abs(row_mean - prev_row_mean)
        if diff > 10:  # Threshold for significant change
            print(f'  Row {y}: significant change (diff={diff:.1f}), mean={row_mean:.0f}')
            if boundary_top == 0:
                boundary_top = y
    prev_row_mean = row_mean

print(f'Detected game area top: row {boundary_top}')
print()

# 7. Doa chieu voi Android resolution
print('=== DOA CHIEU VOI ANDROID RESOLUTION ===')
print(f'Android resolution: 540x960')
print(f'Full screenshot:   {full_img.shape[1]}x{full_img.shape[0]}')
print(f'Client area:       {cw}x{ch}')
print()

# 8. Khoi tao crop offsets
# Mac dinh: crop het window, giu client area
left_offset = 0
top_offset = 0
right_offset = ww - cw
bottom_offset = wh - ch

print(f'Mac dinh crop offsets: left={left_offset}, top={top_offset}, right={right_offset}, bottom={bottom_offset}')
print(f'Game area size: {cw}x{ch}')
print()

# 9. Luu debug game area
if cw > 0 and ch > 0:
    game_area = full_img[top_offset:wh-bottom_offset, left_offset:ww-right_offset]
    cv2.imwrite('debug_game_area.png', cv2.cvtColor(game_area, cv2.COLOR_RGB2BGR))
    print(f'Saved: debug_game_area.png ({game_area.shape[1]}x{game_area.shape[0]})')
