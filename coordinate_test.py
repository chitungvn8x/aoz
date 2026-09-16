"""Coordinate test - Xac minh mapping game <-> screen.
 
Test:
  - capture game area
  - chon mot diem test trong game
  - in game coordinate
  - in converted screen coordinate
  - KHONG click neu chua xac minh

Debug mode:
  - luu anh game co danh dau diem test
"""
import sys
import numpy as np
import cv2
import ctypes
import ctypes.wintypes as wintypes


def run_coordinate_test(debug=False, test_click=False):
    """Chay coordinate test.
    
    Args:
        debug: Neu True, luu anh co danh dau diem test
        test_click: Neu True, click vao diem test (chi sau khi xac minh)
    """
    print('=== COORDINATE TEST ===')
    print()
    
    # 1. Connect to LDPlayer
    print('[1] Connecting to LDPlayer...')
    from ldplayer_adapter import LDPlayerAdapter
    adapter = LDPlayerAdapter()
    adapter.connect()
    
    if not adapter._render_hwnd:
        print('ERROR: RenderWindow not found!')
        return
    
    print()
    
    # 2. In thong tin coordinate system
    print('[2] COORDINATE SYSTEM INFO:')
    print(f'    LDPlayer Window HWND:    {adapter._hwnd}')
    print(f'    RenderWindow HWND:       {adapter._render_hwnd}')
    print()
    
    # Full window rect
    win_rect = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(adapter._hwnd, ctypes.byref(win_rect))
    print(f'    Full LDPlayer Window:')
    print(f'      Rect:   ({win_rect.left}, {win_rect.top}) - ({win_rect.right}, {win_rect.bottom})')
    print(f'      Size:   {win_rect.right - win_rect.left}x{win_rect.bottom - win_rect.top}')
    print()
    
    # Game area rect
    game_rect = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(adapter._render_hwnd, ctypes.byref(game_rect))
    print(f'    RenderWindow (Game Area):')
    print(f'      Rect:   ({game_rect.left}, {game_rect.top}) - ({game_rect.right}, {game_rect.bottom})')
    print(f'      Size:   {game_rect.right - game_rect.left}x{game_rect.bottom - game_rect.top}')
    print()
    
    # Offset
    print(f'    Offset (Window -> Game):')
    print(f'      left:   {adapter._render_offset_x}px')
    print(f'      top:    {adapter._render_offset_y}px')
    print()
    
    # Formula
    print('    Conversion Formula:')
    print(f'      Game -> Screen:  sx = gx + {adapter._render_offset_x},  sy = gy + {adapter._render_offset_y}')
    print(f'      Screen -> Game:  gx = sx - {adapter._render_offset_x},  gy = sy - {adapter._render_offset_y}')
    print()
    
    # 3. Capture game area
    print('[3] Capturing game area...')
    game_img = adapter.capture_game_area()
    print(f'    Game area size: {game_img.shape[1]}x{game_img.shape[0]}')
    print()
    
    # 4. Test points
    print('[4] TEST POINTS:')
    test_points = [
        (270, 480, 'Center of game'),
        (0, 0, 'Top-left corner'),
        (539, 959, 'Bottom-right corner'),
        (270, 0, 'Top-center'),
        (270, 959, 'Bottom-center'),
        (0, 480, 'Left-center'),
        (539, 480, 'Right-center'),
    ]
    
    print(f'    {"Game (gx,gy)":<20} {"Screen (sx,sy)":<20} {"Description"}')
    print(f'    {"-"*20} {"-"*20} {"-"*30}')
    
    for gx, gy, desc in test_points:
        sx, sy = adapter.game_to_screen(gx, gy)
        print(f'    ({gx:>3}, {gy:>3})           ({sx:>3}, {sy:>3})           {desc}')
    print()
    
    # 5. Debug mode - luu anh voi danh dau
    if debug:
        print('[5] DEBUG MODE: Saving annotated image...')
        debug_img = game_img.copy()
        
        # Ve crosshair tai moi diem test
        for gx, gy, desc in test_points:
            # Vong tron
            cv2.circle(debug_img, (gx, gy), 10, (0, 255, 0), 2)
            # Crosshair
            cv2.line(debug_img, (gx - 15, gy), (gx + 15, gy), (0, 255, 0), 1)
            cv2.line(debug_img, (gx, gy - 15), (gx, gy + 15), (0, 255, 0), 1)
            # Label
            cv2.putText(debug_img, f'({gx},{gy})', (gx + 15, gy - 5), 
                       cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 0), 1)
        
        # Ve vong tron o center
        cv2.circle(debug_img, (270, 480), 20, (0, 0, 255), 2)
        
        cv2.imwrite('debug_coordinate_test.png', cv2.cvtColor(debug_img, cv2.COLOR_RGB2BGR))
        print('    Saved: debug_coordinate_test.png')
        print('    RED circle = center test point')
        print('    GREEN crosshairs = all test points')
        print()
    
    # 6. Test click (neu duoc cho phep)
    if test_click:
        print('[6] TEST CLICK: Clicking at center (270, 480)...')
        print('    WARNING: This will click in the game!')
        adapter.click(270, 480)
        print('    Clicked!')
        print()
    else:
        print('[6] TEST CLICK: Skipped (test_click=False)')
        print('    To enable, run with: test_click=True')
        print()
    
    # 7. Verify round-trip
    print('[7] ROUND-TRIP VERIFICATION:')
    for gx, gy, desc in test_points[:3]:
        sx, sy = adapter.game_to_screen(gx, gy)
        gx2, gy2 = adapter.screen_to_game(sx, sy)
        match = (gx == gx2 and gy == gy2)
        print(f'    ({gx},{gy}) -> ({sx},{sy}) -> ({gx2},{gy2}) : {"OK" if match else "FAIL"}')
    print()
    
    print('=== TEST COMPLETE ===')
    print()
    print('NEXT STEPS:')
    print('1. Check debug_coordinate_test.png if debug=True')
    print('2. Verify that green crosshairs align with expected positions')
    print('3. If correct, run with test_click=True to test actual click')
    print('4. After verifying click, proceed to template testing')


if __name__ == '__main__':
    # Default: debug mode ON, test click OFF
    debug = '--debug' in sys.argv
    test_click = '--click' in sys.argv
    
    run_coordinate_test(debug=debug, test_click=test_click)
