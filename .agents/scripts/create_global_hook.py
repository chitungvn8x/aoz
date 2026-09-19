import json
import os

content = {
    "aoz-global-safety-gate": {
        "PreToolUse": [
            {
                "matcher": "run_command|write_to_file|replace_file_content|view_file",
                "hooks": [
                    {
                        "type": "command",
                        "command": 'python "D:\\Automation AI Tool\\AOZ_ORCHESTRATION\\.agents\\scripts\\aoz_approval_hook.py"',
                        "timeout": 15
                    }
                ]
            }
        ]
    }
}

target = r"C:\Users\chitu\.gemini\config\hooks.json"
with open(target, "w", encoding="utf-8") as f:
    json.dump(content, f, indent=2)

print("Successfully created global hook at:", target)
print("File exists:", os.path.exists(target))
