"""Debug main.py - xem khi nao bi hang."""
import sys
import ctypes
import json
import numpy as np
import time

print('[1] Starting...', flush=True)

# Doc config
with open('emulator_config.json', 'r') as f:
    config = json.load(f)
emulator_type = config.get('emulator', 'bluestacks').lower()
print(f'[2] Config: {emulator_type}', flush=True)

# Tao adapter
if emulator_type == 'ldplayer':
    from ldplayer_adapter import LDPlayerAdapter
    adapter = LDPlayerAdapter()
else:
    from emulator_adapter import BlueStacksAdapter
    adapter = BlueStacksAdapter()

print('[3] Connecting...', flush=True)
adapter.connect()

print('[4] Getting window...', flush=True)
dlg = adapter.window

print('[5] Creating Navigator...', flush=True)
from aooutils.Navigator import Navigator
nav = Navigator(dlg)

print('[6] Getting window rect...', flush=True)
r = dlg.rectangle()
winsize = (r.width(), r.height())
print(f'    Window size: {winsize}', flush=True)

print('[7] Moving window...', flush=True)
ctypes.windll.user32.SetForegroundWindow(adapter._hwnd)
ctypes.windll.user32.MoveWindow(adapter._hwnd, 0, 0, winsize[0], winsize[1], True)

print('[8] Taking screenshot...', flush=True)
img = dlg.capture_as_image()
print(f'    Screenshot: {img.size}', flush=True)

print('[9] Creating tkinter window...', flush=True)
import tkinter as tk

root = tk.Tk()
print('    Tk() created', flush=True)
root.title('Gogogo')
print('    title set', flush=True)

# Center window
root.update_idletasks()
width = root.winfo_width()
height = root.winfo_height()
screen_w = root.winfo_screenwidth()
screen_h = root.winfo_screenheight()
x = (screen_w // 2) - (width // 2)
y = (screen_h // 2) - (height // 2)
root.geometry('300x500+{}+{}'.format(x, y))
print(f'    geometry set: 300x500+{x}+{y}', flush=True)

frame = tk.Frame(root)
frame.pack()

# Screenshot button
def take_screenshot():
    img2 = adapter.capture()
    import cv2
    img_bgr = cv2.cvtColor(img2, cv2.COLOR_RGB2BGR)
    cv2.imwrite('test_ldplayer.png', img_bgr)
    print('Screenshot saved: test_ldplayer.png', flush=True)

tk.Button(frame, text='Take Screenshot', command=take_screenshot).pack(side=tk.BOTTOM)
print('    button added', flush=True)

print('[10] Calling mainloop()...', flush=True)
print('    LOOK FOR THE WINDOW NOW!', flush=True)
root.mainloop()
print('[11] Done', flush=True)
