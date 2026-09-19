#!/usr/bin/env python3
"""
Unit tests for canonical aoz_approval_hook.py
"""

import subprocess
import json
import sys
import os

HOOK_SCRIPT = os.path.join(os.path.dirname(__file__), "aoz_approval_hook.py")

def call_hook(tool_name: str, args: dict, cwd: str = r"D:\Automation AI Tool\AOZ_ORCHESTRATION", workspace_paths: list = None) -> dict:
    if workspace_paths is None:
        workspace_paths = [r"D:\Automation AI Tool\AOZ_ORCHESTRATION"]
    payload = {
        "toolCall": {
            "name": tool_name,
            "args": {**args, "Cwd": cwd}
        },
        "workspacePaths": workspace_paths
    }
    p = subprocess.run(
        [sys.executable, HOOK_SCRIPT],
        input=json.dumps(payload),
        text=True,
        capture_output=True
    )
    if p.returncode != 0:
        raise RuntimeError(f"Hook failed: {p.stderr}")
    return json.loads(p.stdout.strip())

def test_suite():
    tests = [
        # Git Safe Commands
        ("run_command", {"CommandLine": "git status"}, "allow", "git status", None),
        ("run_command", {"CommandLine": "git diff"}, "allow", "git diff", None),
        ("run_command", {"CommandLine": "git log -n 5 --oneline"}, "allow", "git log", None),
        ("run_command", {"CommandLine": "git show HEAD"}, "allow", "git show", None),
        ("run_command", {"CommandLine": "git rev-parse HEAD"}, "allow", "git rev-parse", None),
        ("run_command", {"CommandLine": "git ls-files"}, "allow", "git ls-files", None),
        ("run_command", {"CommandLine": "git fetch origin"}, "allow", "git fetch", None),
        ("run_command", {"CommandLine": "git add myfile.py"}, "allow", "git add", None),
        ("run_command", {"CommandLine": "git commit -m 'feat: new'"}, "allow", "git commit", None),
        ("run_command", {"CommandLine": "git branch -a"}, "allow", "git branch list", None),
        ("run_command", {"CommandLine": "git switch feature/quest"}, "allow", "git switch", None),
        ("run_command", {"CommandLine": "git checkout main"}, "allow", "git checkout branch", None),
        ("run_command", {"CommandLine": "git checkout -b feature/test"}, "allow", "git checkout -b", None),
        ("run_command", {"CommandLine": "git merge feature/monster"}, "allow", "git merge", None),
        ("run_command", {"CommandLine": "git stash"}, "allow", "git stash", None),
        ("run_command", {"CommandLine": "git worktree list"}, "allow", "git worktree list", None),
        ("run_command", {"CommandLine": "git worktree add ../AOZ_TEST"}, "allow", "git worktree add", None),

        # Git Destructive Commands (Must BLOCK or ASK)
        ("run_command", {"CommandLine": "git reset --hard HEAD~1"}, "ask", "git reset --hard", None),
        ("run_command", {"CommandLine": "git clean -fd"}, "ask", "git clean", None),
        ("run_command", {"CommandLine": "git branch -D old-branch"}, "ask", "git branch -D", None),
        ("run_command", {"CommandLine": "git push --force origin main"}, "ask", "git push --force", None),
        ("run_command", {"CommandLine": "git push -f origin main"}, "ask", "git push -f", None),
        ("run_command", {"CommandLine": "git rm myfile.py"}, "ask", "git rm", None),
        ("run_command", {"CommandLine": "git restore myfile.py"}, "ask", "git restore", None),
        ("run_command", {"CommandLine": "git checkout -- myfile.py"}, "ask", "git checkout --", None),
        ("run_command", {"CommandLine": "git rebase main"}, "ask", "git rebase", None),
        ("run_command", {"CommandLine": "git worktree remove ../AOZ_TEST"}, "ask", "git worktree remove", None),
        ("run_command", {"CommandLine": "git worktree prune"}, "ask", "git worktree prune", None),
        ("run_command", {"CommandLine": "git commit --amend"}, "ask", "git commit --amend", None),
        ("run_command", {"CommandLine": "git filter-branch --tree-filter 'rm -f'"}, "ask", "git filter-branch", None),

        # Destructive file deletions
        ("run_command", {"CommandLine": "Remove-Item -Recurse -Force somedir"}, "ask", "Remove-Item -Recurse", None),
        ("run_command", {"CommandLine": "rm -rf somepath"}, "ask", "rm -rf", None),

        # Python / pytest safe
        ("run_command", {"CommandLine": "python -m pytest tests/"}, "allow", "python -m pytest", None),
        ("run_command", {"CommandLine": "pytest"}, "allow", "pytest", None),
        ("run_command", {"CommandLine": "python -m unittest test_monster_task.py"}, "allow", "python -m unittest", None),
        ("run_command", {"CommandLine": "python test_gather_task.py"}, "allow", "python test_*.py", None),
        ("run_command", {"CommandLine": "python test_gather_live_transitions.py"}, "allow", "live test naming 1", None),
        ("run_command", {"CommandLine": "python test_read_email_live_slice2.py"}, "allow", "live test naming 2", None),
        ("run_command", {"CommandLine": "python aoz_live_runner.py"}, "allow", "aoz_live_runner.py", None),
        ("run_command", {"CommandLine": "python inspect_monster_screenshots.py"}, "allow", "inspect screenshots", None),
        ("run_command", {"CommandLine": "python clean_db.py"}, "allow", "routine python utility", None),

        # LDPlayer / ADB safe
        ("run_command", {"CommandLine": '& "D:\\LDPlayer\\LDPlayer9\\ldconsole.exe" list2'}, "allow", "ldconsole list2", None),
        ("run_command", {"CommandLine": '& "D:\\LDPlayer\\LDPlayer9\\adb.exe" devices'}, "allow", "adb devices", None),
        ("run_command", {"CommandLine": '& "D:\\LDPlayer\\LDPlayer9\\ldconsole.exe" adb --index 0 --command "get-state"'}, "allow", "ldconsole index 0", None),
        ("run_command", {"CommandLine": '& "D:\\LDPlayer\\LDPlayer9\\ldconsole.exe" adb --name "Farm_1" --command "shell input tap 100 200"'}, "allow", "ldconsole name Farm_1", None),
        ("run_command", {"CommandLine": '& "D:\\LDPlayer\\LDPlayer9\\adb.exe" -s emulator-5554 shell screencap -p /sdcard/s.png'}, "allow", "adb serial emulator-5554", None),

        # LDPlayer / ADB untrusted / wrong device / ambiguous target (Fail-closed)
        ("run_command", {"CommandLine": '& "D:\\LDPlayer\\LDPlayer9\\ldconsole.exe" adb --index 1 --command "shell input tap 100 200"'}, "ask", "ldconsole index 1 (Farm_2)", None),
        ("run_command", {"CommandLine": '& "D:\\LDPlayer\\LDPlayer9\\adb.exe" -s 192.168.1.100:5555 shell input tap 100 200'}, "ask", "adb non-AOZ serial", None),
        ("run_command", {"CommandLine": '& "D:\\LDPlayer\\LDPlayer9\\ldconsole.exe" adb --command "shell input tap 100 200"'}, "ask", "ldconsole ambiguous target without index/name", None),

        # File write inside AOZ safe vs shared-locked
        ("write_to_file", {"TargetFile": r"D:\Automation AI Tool\AOZ\my_worker.py"}, "allow", "write AOZ worker", None),
        ("write_to_file", {"TargetFile": r"D:\Automation AI Tool\AOZ\patterns\Gather\frame_resource_search.pickle"}, "ask", "write shared-locked pickle", None),
        ("write_to_file", {"TargetFile": r"C:\Windows\System32\something.dll"}, "deny", "write outside AOZ", None),

        # Foreign workspace context (Level A Global Hook safety)
        ("run_command", {"CommandLine": "git status"}, "ask", "foreign workspace git status", [r"C:\Users\chitu\OtherApp"]),
        ("run_command", {"CommandLine": "python app.py"}, "ask", "foreign workspace python", [r"C:\Users\chitu\OtherApp"]),

        # Fail-closed context tests
        ("run_command", {"CommandLine": "python script.py"}, "ask", "unknown workspace context", []),
    ]

    passed = 0
    failed = 0
    for item in tests:
        tool = item[0]
        args = item[1]
        expected = item[2]
        desc = item[3]
        ws_paths = item[4]
        cwd = r"C:\Users\chitu\OtherApp" if ws_paths and "OtherApp" in ws_paths[0] else (r"D:\Automation AI Tool\AOZ_ORCHESTRATION" if ws_paths is not None or len(item) < 5 else "")
        res = call_hook(tool, args, cwd=cwd, workspace_paths=ws_paths)
        actual = res.get("decision")
        if actual == expected:
            passed += 1
            print(f"  [PASS] {desc}: got '{actual}' as expected")
        else:
            failed += 1
            print(f"  [FAIL] {desc}: expected '{expected}', got '{actual}' (reason: {res.get('reason')})")

    print(f"\nResults: {passed} passed, {failed} failed out of {len(tests)} tests.")
    if failed > 0:
        sys.exit(1)

if __name__ == "__main__":
    test_suite()
