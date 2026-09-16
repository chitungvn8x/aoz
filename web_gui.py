"""Web-based GUI for LDPlayer - chup screenshot va luu templates."""
import json
import os
import numpy as np
import cv2
import base64
from http.server import HTTPServer, SimpleHTTPRequestHandler
import webbrowser

# Load config
with open('emulator_config.json', 'r') as f:
    config = json.load(f)

emulator_type = config.get('emulator', 'bluestacks').lower()

# Create adapter
if emulator_type == 'ldplayer':
    from ldplayer_adapter import LDPlayerAdapter
    adapter = LDPlayerAdapter()
else:
    from emulator_adapter import BlueStacksAdapter
    adapter = BlueStacksAdapter()

adapter.connect()
print(f'Connected to {emulator_type}', flush=True)

# HTML page
HTML_PAGE = """<!DOCTYPE html>
<html>
<head>
    <title>AOZ Bot - Screenshot Tool</title>
    <style>
        body { font-family: Arial; padding: 20px; background: #1a1a2e; color: white; }
        h1 { color: #e94560; }
        .btn { padding: 10px 20px; margin: 5px; font-size: 16px; cursor: pointer; 
               border: none; border-radius: 5px; }
        .btn-primary { background: #e94560; color: white; }
        .btn-success { background: #0f3460; color: white; }
        #screenshot { max-width: 100%; border: 2px solid #e94560; margin-top: 20px; }
        #status { padding: 10px; background: #16213e; border-radius: 5px; margin-top: 10px; }
        input { padding: 8px; margin: 5px; font-size: 14px; width: 300px; }
    </style>
</head>
<body>
    <h1>AOZ Bot - Screenshot Tool</h1>
    <div id="status">Connected to LDPlayer</div>
    <br>
    <button class="btn btn-primary" onclick="takeScreenshot()">Take Screenshot</button>
    <button class="btn btn-success" onclick="saveScreenshot()">Save to new_parterns/</button>
    <br><br>
    <label>File name:</label>
    <input type="text" id="filename" placeholder="e.g. frame_main_city_01">
    <img id="screenshot" src="" style="display:none;">
    <script>
        let currentBase64 = '';
        function takeScreenshot() {
            document.getElementById('status').innerText = 'Taking screenshot...';
            fetch('/screenshot')
                .then(r => r.json())
                .then(data => {
                    currentBase64 = data.image;
                    document.getElementById('screenshot').src = 'data:image/png;base64,' + data.image;
                    document.getElementById('screenshot').style.display = 'block';
                    document.getElementById('status').innerText = 'Screenshot taken! Size: ' + data.width + 'x' + data.height;
                });
        }
        function saveScreenshot() {
            let name = document.getElementById('filename').value.trim();
            if (!name) { alert('Enter a file name!'); return; }
            fetch('/save', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({filename: name, image: currentBase64})
            })
            .then(r => r.text())
            .then(t => document.getElementById('status').innerText = t);
        }
    </script>
</body>
</html>"""

class BotHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/':
            self.send_response(200)
            self.send_header('Content-type', 'text/html')
            self.end_headers()
            self.wfile.write(HTML_PAGE.encode())
        elif self.path == '/screenshot':
            img = adapter.capture_game_area()
            img_bgr = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
            _, buffer = cv2.imencode('.png', img_bgr)
            img_base64 = base64.b64encode(buffer).decode('utf-8')
            
            self.send_response(200)
            self.send_header('Content-type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({
                'image': img_base64,
                'width': img.shape[1],
                'height': img.shape[0]
            }).encode())
        else:
            super().do_GET()

    def do_POST(self):
        if self.path == '/save':
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data)
            
            filename = data.get('filename', 'screenshot')
            img_base64 = data.get('image', '')
            
            # Decode and save
            img_bytes = base64.b64decode(img_base64)
            img_array = np.frombuffer(img_bytes, dtype=np.uint8)
            img = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
            
            save_dir = os.path.join(os.path.dirname(__file__), 'new_parterns')
            os.makedirs(save_dir, exist_ok=True)
            save_path = os.path.join(save_dir, f'{filename}.png')
            
            cv2.imwrite(save_path, img)
            
            h, w = img.shape[:2]
            msg = f'Saved: {save_path} ({w}x{h})'
            print(msg, flush=True)
            
            self.send_response(200)
            self.send_header('Content-type', 'text/plain')
            self.end_headers()
            self.wfile.write(msg.encode())
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        pass

PORT = 8888
server = HTTPServer(('localhost', PORT), BotHandler)

print(f'Opening browser at http://localhost:{PORT}', flush=True)
webbrowser.open(f'http://localhost:{PORT}')

print('Server running. Press Ctrl+C to stop.', flush=True)
server.serve_forever()
