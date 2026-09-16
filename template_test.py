"""Template Test - Kiem tra template matching Navigator tren Age of Origins.

Test 3 templates:
  - frame_main_city.png
  - frame_my_info.png
  - frame_ranking_globe.png

Su dung chinh matching method tu source cu:
  cv2.matchTemplate(image, pattern, cv2.TM_SQDIFF_NORMED)
  threshold = 0.85
"""
import sys
import os
import numpy as np
import cv2
import pickle
import ctypes
import ctypes.wintypes as wintypes
import time


def get_box_absolute(image, box):
    """Chuyen normalized box thanh absolute pixel coordinates."""
    height = image.shape[0]
    width = image.shape[1]
    minbx = min(box[0][0], box[1][0])
    minby = min(box[0][1], box[1][1])
    maxbx = max(box[0][0], box[1][0])
    maxby = max(box[0][1], box[1][1])
    box = ((int(minbx * width), int(minby * height)), 
           (int(maxbx * width), int(maxby * height)))
    return box


def get_box(image, box):
    """Extract region tu image using normalized box."""
    box = get_box_absolute(image, box)
    return image[box[0][1]:box[1][1], box[0][0]:box[1][0], :]


def find_max_pattern(image, pattern, threshold=0.85):
    """Find pattern trong image using TM_SQDIFF_NORMED.
    
    Returns: (center_x, center_y) hoac None neu khong match
    """
    try:
        match = cv2.matchTemplate(image, pattern, cv2.TM_SQDIFF_NORMED)
        minv, maxv, minloc, maxloc = cv2.minMaxLoc(match)
        
        if minv > 1 - threshold:
            return None, minv
        
        top_left = minloc
        center = (top_left[0] + pattern.shape[1] // 2, 
                  top_left[1] + pattern.shape[0] // 2)
        return center, minv
    except Exception as e:
        return None, 1.0


def load_template_info(frame_name, ref_box_name):
    """Load template va pickle info tu Navigator."""
    image_file = f"patterns/Navigator/frame_{frame_name}.png"
    pfile = f"patterns/Navigator/frame_{frame_name}.pickle"
    
    # Load pickle
    with open(pfile, 'rb') as f:
        data = pickle.load(f)
    boxes = data['rectangles']
    ref_box = boxes[ref_box_name]
    
    # Load reference image
    ref_image = cv2.imread(image_file)
    
    # Extract pattern tu reference image
    ref_pattern = get_box(ref_image, ref_box)
    
    return {
        'name': frame_name,
        'image_file': image_file,
        'pickle_file': pfile,
        'ref_image': ref_image,
        'ref_pattern': ref_pattern,
        'ref_box': ref_box,
        'boxes': boxes,
    }


def test_template(template_info, game_screenshot_bgr, threshold=0.85):
    """Test template matching.
    
    Args:
        template_info: dict tu load_template_info()
        game_screenshot_bgr: game screenshot in BGR format
        threshold: matching threshold (mac dinh 0.85)
    
    Returns:
        dict voi results
    """
    ref_pattern = template_info['ref_pattern']
    
    # Chay matching
    center, score = find_max_pattern(game_screenshot_bgr, ref_pattern, threshold)
    
    result = {
        'name': template_info['name'],
        'template_size': (ref_pattern.shape[1], ref_pattern.shape[0]),
        'screenshot_size': (game_screenshot_bgr.shape[1], game_screenshot_bgr.shape[0]),
        'score': score,
        'threshold': threshold,
        'pass': score <= 1 - threshold,  # TM_SQDIFF_NORMED: lower is better
        'center': center,
    }
    
    return result


def draw_debug_image(game_screenshot_rgb, template_info, result, save_path):
    """Ve debug image voi rectangle tai vi tri match."""
    debug_img = game_screenshot_rgb.copy()
    ref_pattern = template_info['ref_pattern']
    
    if result['center']:
        cx, cy = result['center']
        tw, th = result['template_size']
        
        # Ve rectangle
        top_left = (cx - tw // 2, cy - th // 2)
        bottom_right = (cx + tw // 2, cy + th // 2)
        
        color = (0, 255, 0) if result['pass'] else (255, 0, 0)  # Green if pass, Red if fail
        cv2.rectangle(debug_img, top_left, bottom_right, color, 2)
        
        # Ve crosshair
        cv2.line(debug_img, (cx - 15, cy), (cx + 15, cy), color, 1)
        cv2.line(debug_img, (cx, cy - 15), (cx, cy + 15), color, 1)
        
        # Ve text
        score_text = f"Score: {result['score']:.4f}"
        status_text = "PASS" if result['pass'] else "FAIL"
        cv2.putText(debug_img, score_text, (10, 25), 
                   cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
        cv2.putText(debug_img, status_text, (10, 55), 
                   cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2)
    else:
        # Khong match
        cv2.putText(debug_img, f"NO MATCH (score={result['score']:.4f})", 
                   (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
        cv2.putText(debug_img, "FAIL", (10, 55), 
                   cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
    
    cv2.imwrite(save_path, cv2.cvtColor(debug_img, cv2.COLOR_RGB2BGR))
    return debug_img


def run_template_test():
    """Chay template test cho 3 Navigator frames."""
    print('=== TEMPLATE MATCHING TEST ===')
    print('Target: Age of Origins (International)')
    print('Matching method: cv2.TM_SQDIFF_NORMED')
    print('Threshold: 0.85')
    print()
    
    # 1. Connect to LDPlayer
    print('[1] Connecting to LDPlayer...')
    from ldplayer_adapter import LDPlayerAdapter
    adapter = LDPlayerAdapter()
    adapter.connect()
    print()
    
    # 2. Capture game area
    print('[2] Capturing game area...')
    game_img_rgb = adapter.capture_game_area()
    game_img_bgr = cv2.cvtColor(game_img_rgb, cv2.COLOR_RGB2BGR)
    print(f'    Game area: {game_img_rgb.shape[1]}x{game_img_rgb.shape[0]}')
    print()
    
    # 3. Define templates to test
    templates_to_test = [
        ("main_city", "event_menu"),
        ("my_info", "ranking"),
        ("ranking_globe", "globe_ranking"),
    ]
    
    # 4. Test each template
    print('[3] Testing templates...')
    print()
    
    results = []
    for frame_name, ref_box_name in templates_to_test:
        print(f'--- Template: frame_{frame_name} ---')
        
        # Load template
        template_info = load_template_info(frame_name, ref_box_name)
        print(f'    Template file: {template_info["image_file"]}')
        print(f'    Template size: {template_info["ref_pattern"].shape[1]}x{template_info["ref_pattern"].shape[0]}')
        print(f'    Screenshot:    {game_img_bgr.shape[1]}x{game_img_bgr.shape[0]}')
        
        # Test matching
        result = test_template(template_info, game_img_bgr, threshold=0.85)
        results.append((template_info, result))
        
        # Print results
        print(f'    Best score:    {result["score"]:.6f}')
        print(f'    Threshold:     {result["threshold"]}')
        print(f'    Pass/Fail:     {"PASS" if result["pass"] else "FAIL"}')
        if result['center']:
            print(f'    Match center:  ({result["center"][0]}, {result["center"][1]})')
        else:
            print(f'    Match center:  None')
        print()
    
    # 5. Save debug images
    print('[4] Saving debug images...')
    debug_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'debug')
    os.makedirs(debug_dir, exist_ok=True)
    for template_info, result in results:
        save_path = os.path.join(debug_dir, f"debug_template_{result['name']}.png")
        draw_debug_image(game_img_rgb, template_info, result, save_path)
        print(f'    Saved: {save_path}')
    print()
    
    # 6. Summary
    print('[5] SUMMARY:')
    print(f'    {"Template":<20} {"Score":<12} {"Threshold":<12} {"Result"}')
    print(f'    {"-"*20} {"-"*12} {"-"*12} {"-"*10}')
    for template_info, result in results:
        status = "PASS" if result["pass"] else "FAIL"
        print(f'    {result["name"]:<20} {result["score"]:<12.6f} {result["threshold"]:<12} {status}')
    print()
    
    # 7. Detailed analysis for failed templates
    print('[6] DETAILED ANALYSIS:')
    for template_info, result in results:
        if not result["pass"]:
            print(f'    Template: {result["name"]}')
            print(f'      a. Template dimension: {result["template_size"][0]}x{result["template_size"][1]}')
            print(f'      b. Screenshot dimension: {result["screenshot_size"][0]}x{result["screenshot_size"][1]}')
            print(f'      c. Best similarity: {result["score"]:.6f} (lower = better for SQDIFF)')
            print(f'      d. Best match position: {result["center"]}')
            print(f'      e. Source threshold: {result["threshold"]}')
            print(f'      f. Required score: <= {1 - result["threshold"]:.4f}')
            print()
    
    return results


if __name__ == '__main__':
    results = run_template_test()
