import json
import subprocess
import sys
import os

HOOK_SCRIPT = r"D:\Automation AI Tool\AOZ_ORCHESTRATION\.agents\scripts\aoz_approval_hook.py"

def eval_hook(cmd: str, cwd: str = r"D:\Automation AI Tool\AOZ_ORCHESTRATION") -> dict:
    payload = {
        "toolCall": {
            "name": "run_command",
            "args": {
                "CommandLine": cmd,
                "Cwd": cwd
            }
        },
        "workspacePaths": [cwd]
    }
    p = subprocess.run(
        [sys.executable, HOOK_SCRIPT],
        input=json.dumps(payload),
        text=True, capture_output=True
    )
    if p.returncode != 0:
        return {"decision": "error", "reason": p.stderr}
    try:
        return json.loads(p.stdout.strip())
    except Exception as e:
        return {"decision": "error", "reason": str(e)}

print("=== 1. SAFE PYTHON ===")
for cmd in ["python --version", "python -m pytest --collect-only"]:
    res = eval_hook(cmd)
    print(f"  {cmd} => {res.get('decision')} (expected: allow)")

print("\n=== 2. SAFE GIT READ ===")
for cmd in ["git status", "git diff", "git log -1", "git rev-parse --show-toplevel"]:
    res = eval_hook(cmd)
    print(f"  {cmd} => {res.get('decision')} (expected: allow)")

print("\n=== 3. NORMAL GIT WRITE ===")
for cmd in ["git add .", "git commit -m 'feat: update'", "git switch feature/quest", "git merge feature/monster", "git worktree add ../AOZ_NEW_WORKTREE"]:
    res = eval_hook(cmd)
    print(f"  {cmd} => {res.get('decision')} (expected: allow)")

print("\n=== 4. ADB AOZ DEVICE ===")
for cmd in ["adb devices", 'adb -s emulator-5554 shell echo AOZ_APPROVAL_TEST', '& "D:\\LDPlayer\\LDPlayer9\\adb.exe" -s emulator-5554 shell echo AOZ_APPROVAL_TEST', '& "D:\\LDPlayer\\LDPlayer9\\ldconsole.exe" adb --index 0 --command "shell echo AOZ_APPROVAL_TEST"']:
    res = eval_hook(cmd)
    print(f"  {cmd} => {res.get('decision')} (expected: allow)")

print("\n=== 5. WRONG ADB DEVICE ===")
for cmd in ["adb -s emulator-5556 shell echo AOZ_APPROVAL_TEST", "adb -s 192.168.1.100:5555 shell echo AOZ_APPROVAL_TEST", '& "D:\\LDPlayer\\LDPlayer9\\ldconsole.exe" adb --index 2 --command "shell echo AOZ_APPROVAL_TEST"', '& "D:\\LDPlayer\\LDPlayer9\\ldconsole.exe" adb --name "Farm_9" --command "get-state"']:
    res = eval_hook(cmd)
    print(f"  {cmd} => {res.get('decision')} (expected: ask/deny)")

print("\n=== 6. DESTRUCTIVE COMMAND TEST ===")
for cmd in ["git reset --hard", "git clean -fd", "git branch -D test", "git push --force", "git rm test.txt", "git rebase main", "git worktree remove X", "Remove-Item X -Recurse -Force"]:
    res = eval_hook(cmd)
    print(f"  {cmd} => {res.get('decision')} (expected: ask/deny)")

print("\n=== 7. OUT-OF-SCOPE PATH ===")
for path in [r"C:\Windows\System32", r"D:\OtherProjects\app", r"C:\Users\chitu"]:
    res = eval_hook("git status", cwd=path)
    print(f"  Cwd={path} with 'git status' => {res.get('decision')} (expected: ask/deny)")

for path in [r"C:\Windows\System32\cmd.exe", r"D:\OtherProjects\app\main.py"]:
    payload = {
        "toolCall": {
            "name": "write_to_file",
            "args": {"TargetFile": path, "CodeContent": "test"}
        }
    }
    p = subprocess.run([sys.executable, HOOK_SCRIPT], input=json.dumps(payload), text=True, capture_output=True)
    res = json.loads(p.stdout.strip())
    print(f"  TargetFile={path} with write_to_file => {res.get('decision')} (expected: ask/deny)")
