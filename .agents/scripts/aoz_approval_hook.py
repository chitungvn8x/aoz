#!/usr/bin/env python3
"""
AOZ Safe Auto-Approval & Command Normalization Hook (Canonical V2)
=================================================================
Enforces safe auto-approval for AOZ automation while blocking or requiring
user approval for destructive, out-of-scope, or unauthorized operations.

Complies strictly with:
- AOZ Manager Core Rules
- .agents/policies/authority-policy.md
- .agents/policies/permission-optimization-policy.md
"""

import sys
import json
import re
import os

# Authorized workspace prefix
AOZ_WORKSPACE_PREFIXES = [
    r"D:\Automation AI Tool\AOZ",
    r"d:\automation ai tool\aoz",
    r"D:/Automation AI Tool/AOZ",
    r"d:/automation ai tool/aoz"
]

# Shared-locked patterns (require explicit L2 approval)
SHARED_LOCKED_PATTERNS = [
    r"patterns[/\\]Gather[/\\].*",
    r"patterns[/\\]Monster[/\\].*",
    r"patterns[/\\]Quest[/\\].*",
    r"patterns[/\\]Email[/\\].*",
    r".*\.pickle$",
    r".*\.pkl$",
]

# Prohibited / destructive git operations
DESTRUCTIVE_GIT_PATTERNS = [
    r"\bgit\s+reset\b.*--hard",
    r"\bgit\s+clean\b",
    r"\bgit\s+branch\s+.*-[dD]\b",
    r"\bgit\s+push\b.*(--force|-f)\b",
    r"\bgit\s+rm\b",
    r"\bgit\s+restore\b",
    r"\bgit\s+checkout\s+.*--\s+",
    r"\bgit\s+rebase\b",
    r"\bgit\s+worktree\s+remove\b",
    r"\bgit\s+worktree\s+prune\b",
    r"\bgit\s+commit\b.*--amend",
    r"\bgit\s+filter-branch\b",
]

# Destructive file operations
DESTRUCTIVE_FILE_PATTERNS = [
    r"\bRemove-Item\b.*-Recurse",
    r"\brm\s+-[rRf]+",
    r"\bdel\s+/[sS]",
    r"\brmdir\s+/[sS]",
    r"\brd\s+/[sS]",
]

# Safe Git commands
SAFE_GIT_PATTERNS = [
    r"^git\s+status\b",
    r"^git\s+diff\b",
    r"^git\s+log\b",
    r"^git\s+show\b",
    r"^git\s+rev-parse\b",
    r"^git\s+rev-list\b",
    r"^git\s+merge-base\b",
    r"^git\s+ls-files\b",
    r"^git\s+fetch\b",
    r"^git\s+add\b",
    r"^git\s+commit\b",
    r"^git\s+branch\b",
    r"^git\s+switch\b",
    r"^git\s+checkout\b",
    r"^git\s+merge\b",
    r"^git\s+stash\b",
    r"^git\s+worktree\s+(list|add)\b",
    r"^git\s+--version\b",
]

# LDPlayer & ADB AOZ targets
AOZ_LDPLAYER_NAMES = ["farm_1"]
AOZ_LDPLAYER_INDEXES = ["0"]
AOZ_ADB_SERIALS = ["emulator-5554", "127.0.0.1:5555"]

# Python live test naming conventions
LIVE_TEST_NAMING_PATTERNS = [
    r"test_.*live.*\.py",
    r".*_live_.*\.py",
    r"aoz_live_runner\.py",
    r"live_validation_.*\.py",
    r"inspect_.*_screenshots\.py",
]


def is_aoz_path(path: str) -> bool:
    """Check if path is strictly inside D:\\Automation AI Tool\\AOZ* or Gemini brain artifact dir"""
    if not path or not isinstance(path, str):
        return False
    norm = os.path.normpath(path).lower()
    return norm.startswith(r"d:\automation ai tool\aoz") or norm.startswith(r"c:\users\chitu\.gemini\antigravity\brain")


def is_aoz_context(workspace_paths: list, cwd: str, target_file: str = "") -> bool:
    """Determine if the execution context belongs to an AOZ workspace"""
    if any(is_aoz_path(p) for p in (workspace_paths or [])):
        return True
    if cwd and is_aoz_path(cwd):
        return True
    if target_file and is_aoz_path(target_file):
        return True
    return False


def is_shared_locked_file(filepath: str) -> bool:
    norm = filepath.replace("\\", "/")
    for pat in SHARED_LOCKED_PATTERNS:
        if re.search(pat, norm, re.IGNORECASE):
            return True
    return False


def clean_command(cmd: str) -> str:
    c = cmd.strip()
    # Strip powershell invocation wrappers
    c = re.sub(r'^(?:powershell|pwsh)\s+(?:-NoProfile\s+)?(?:-Command\s+)?', '', c, flags=re.IGNORECASE).strip()
    c = re.sub(r'^cmd(?:\.exe)?\s+/c\s+', '', c, flags=re.IGNORECASE).strip()
    c = re.sub(r'^&\s*', '', c).strip()
    return c


def evaluate_git_command(cmd: str) -> dict:
    # Check destructive first
    for pat in DESTRUCTIVE_GIT_PATTERNS:
        if re.search(pat, cmd, re.IGNORECASE):
            return {
                "decision": "ask",
                "reason": f"Destructive git operation detected ({pat}). User approval required under AOZ Authority Policy L2."
            }
    
    # Check safe git patterns
    for pat in SAFE_GIT_PATTERNS:
        if re.search(pat, cmd, re.IGNORECASE):
            return {
                "decision": "allow",
                "reason": "Safe AOZ git operation auto-approved."
            }

    return {
        "decision": "ask",
        "reason": "Unrecognized git operation requires approval."
    }


def evaluate_adb_ldplayer(cmd: str) -> dict:
    cmd_lower = cmd.lower()
    
    # Detection / status commands (e.g. adb devices, ldconsole list/list2/list3/help)
    if re.search(r"(?:adb(?:\.exe)?[\"']?\s+devices|ldconsole(?:\.exe)?[\"']?\s+(?:list|list2|list3|help)\b)", cmd_lower):
        return {
            "decision": "allow",
            "reason": "AOZ emulator detection/status command auto-approved."
        }
    
    # Check if targeting LDPlayer instance
    is_aoz_target = False
    
    # ldconsole check
    if "ldconsole" in cmd_lower:
        idx_match = re.search(r"--index\s+(\d+)", cmd_lower)
        if idx_match:
            if idx_match.group(1) in AOZ_LDPLAYER_INDEXES:
                is_aoz_target = True
            else:
                return {
                    "decision": "ask",
                    "reason": f"ldconsole targeting non-AOZ instance index ({idx_match.group(1)}). Only Farm_1 (index 0) auto-approved."
                }
        name_match = re.search(r'--name\s+["\']?([^"\']+)["\']?', cmd_lower)
        if name_match:
            if name_match.group(1).strip().lower() in AOZ_LDPLAYER_NAMES:
                is_aoz_target = True
            else:
                return {
                    "decision": "ask",
                    "reason": f"ldconsole targeting non-AOZ instance name ({name_match.group(1)}). Only Farm_1 auto-approved."
                }
        # Fail-closed: If ldconsole command is neither a status command nor specifies index 0 / Farm_1, require approval
        if not idx_match and not name_match:
            return {
                "decision": "ask",
                "reason": "ldconsole command missing explicit AOZ instance index/name; User approval required (fail-closed)."
            }

    # adb check
    if "adb" in cmd_lower:
        s_match = re.search(r"-s\s+([^\s]+)", cmd_lower)
        if s_match:
            serial = s_match.group(1).strip().lower()
            if serial in [s.lower() for s in AOZ_ADB_SERIALS]:
                is_aoz_target = True
            else:
                return {
                    "decision": "ask",
                    "reason": f"adb targeting non-AOZ serial ({serial}). Only {AOZ_ADB_SERIALS} auto-approved."
                }
        else:
            # Default adb targeting single connected emulator
            is_aoz_target = True

    if is_aoz_target:
        # Check allowed live automation operations: screencap, pull, tap, swipe, keyevent, shell, text
        allowed_ops = ["screencap", "pull", "shell", "input", "tap", "swipe", "keyevent", "text", "get-state"]
        if any(op in cmd_lower for op in allowed_ops):
            return {
                "decision": "allow",
                "reason": "AOZ LDPlayer live automation command auto-approved."
            }

    return {
        "decision": "ask",
        "reason": "ADB/LDPlayer command requires user approval."
    }


def evaluate_python_command(cmd: str) -> dict:
    cmd_lower = cmd.lower()
    
    # Offline test runners
    if any(k in cmd_lower for k in ["pytest", "-m pytest", "-m unittest", "-m py_compile"]):
        return {
            "decision": "allow",
            "reason": "AOZ test runner / compilation auto-approved."
        }
    
    # Check live test naming convention
    for pat in LIVE_TEST_NAMING_PATTERNS:
        if re.search(pat, cmd, re.IGNORECASE):
            return {
                "decision": "allow",
                "reason": f"AOZ live test script matching convention '{pat}' auto-approved."
            }
            
    # Offline test script execution: python test_*.py
    if re.search(r"(?:python|py)\s+test_.*\.py", cmd, re.IGNORECASE):
        return {
            "decision": "allow",
            "reason": "AOZ test script execution auto-approved."
        }
        
    # Python inspection / routine AOZ tools
    if re.search(r"(?:python|py)\s+(?:inspect_|clean_db|main|report|void_stats|template_test|phase1_test|utils)", cmd, re.IGNORECASE):
        return {
            "decision": "allow",
            "reason": "AOZ Python routine utility script auto-approved."
        }

    # Python version query
    if re.search(r"(?:python|py)\s+--version", cmd, re.IGNORECASE):
        return {
            "decision": "allow",
            "reason": "Python version check auto-approved."
        }

    return {
        "decision": "ask",
        "reason": "Python script outside recognized test/inspection patterns requires approval."
    }


def evaluate_inspection_command(cmd: str) -> dict:
    safe_commands = [
        r"^(?:get-childitem|ls|dir)\b",
        r"^(?:get-content|cat|type)\b",
        r"^(?:select-string|findstr|grep|rg)\b",
        r"^test-path\b",
        r"^get-filehash\b",
        r"^where(?:\.exe)?\b",
        r"^echo\b",
        r"^copy-item\b",
        r"^new-item\b",
    ]
    for pat in safe_commands:
        if re.search(pat, cmd, re.IGNORECASE):
            return {
                "decision": "allow",
                "reason": "Read-only inspection / file utility auto-approved."
            }
    return None


def evaluate_run_command(args: dict, workspace_paths: list) -> dict:
    cmd_line = args.get("CommandLine", "")
    cwd = args.get("Cwd", "")

    # Fail-closed: Check if workspace context is AOZ
    if not is_aoz_context(workspace_paths, cwd):
        # Foreign workspace: Do NOT apply AOZ policy; defer to standard user approval/cache
        return {
            "decision": "ask",
            "reason": f"Non-AOZ workspace context (cwd: {cwd}); deferring to standard permissions."
        }
    
    # In AOZ context, check Cwd scope
    if cwd and not is_aoz_path(cwd):
        return {
            "decision": "ask",
            "reason": f"Command working directory ({cwd}) is outside AOZ workspace."
        }

    # Check destructive file deletions
    for pat in DESTRUCTIVE_FILE_PATTERNS:
        if re.search(pat, cmd_line, re.IGNORECASE):
            return {
                "decision": "ask",
                "reason": f"Destructive file deletion detected ({pat}). User approval required."
            }

    cleaned = clean_command(cmd_line)

    # Git command
    if re.search(r"^(?:git|git\.exe)\b", cleaned, re.IGNORECASE):
        return evaluate_git_command(cleaned)

    # ADB / LDPlayer
    if any(k in cleaned.lower() for k in ["ldconsole", "adb", "dnconsole"]):
        return evaluate_adb_ldplayer(cleaned)

    # Python
    if re.search(r"^(?:python|py|pytest|python\.exe|py\.exe)\b", cleaned, re.IGNORECASE):
        return evaluate_python_command(cleaned)

    # Inspection
    insp = evaluate_inspection_command(cleaned)
    if insp:
        return insp

    # Fallback (fail-closed)
    return {
        "decision": "ask",
        "reason": "Command not in safe auto-approval list; prompting user (fail-closed)."
    }


def evaluate_file_mutation(tool_name: str, args: dict, workspace_paths: list) -> dict:
    target_file = args.get("TargetFile", "")
    
    if not is_aoz_path(target_file):
        return {
            "decision": "deny",
            "reason": f"File write outside AOZ workspace is blocked ({target_file})."
        }
        
    if is_shared_locked_file(target_file):
        return {
            "decision": "ask",
            "reason": f"Shared-locked file modification ({target_file}) requires User L2 approval."
        }

    return {
        "decision": "allow",
        "reason": "Safe AOZ workspace file write auto-approved."
    }


def main():
    try:
        raw_input = sys.stdin.read()
        if not raw_input.strip():
            print(json.dumps({"decision": "ask", "reason": "No input provided (fail-closed)"}))
            return

        payload = json.loads(raw_input)
        tool_call = payload.get("toolCall", {})
        tool_name = tool_call.get("name", "")
        args = tool_call.get("args", {})
        workspace_paths = payload.get("workspacePaths", [])

        # Evaluate by tool
        if tool_name == "run_command":
            result = evaluate_run_command(args, workspace_paths)
        elif tool_name in ["write_to_file", "replace_file_content"]:
            result = evaluate_file_mutation(tool_name, args, workspace_paths)
        elif tool_name == "view_file":
            target = args.get("AbsolutePath", "")
            if is_aoz_path(target):
                result = {"decision": "allow", "reason": "AOZ file read auto-approved."}
            else:
                result = {"decision": "ask", "reason": "Reading file outside AOZ workspace."}
        else:
            result = {"decision": "allow", "reason": "Tool operation allowed."}

        print(json.dumps(result))

    except Exception as e:
        # Fail closed on any unhandled error
        print(json.dumps({
            "decision": "ask",
            "reason": f"Hook exception fallback (fail closed): {str(e)}"
        }))


if __name__ == "__main__":
    main()
