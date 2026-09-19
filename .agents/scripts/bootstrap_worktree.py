#!/usr/bin/env python3
"""
AOZ Worktree Hook Bootstrapper
=============================
Ensures any newly created or existing AOZ worktree is immediately equipped
with the canonical approval lifecycle hook before any agent commands run.

Usage:
    python bootstrap_worktree.py <path_to_worktree>
"""

import sys
import os
import shutil
import hashlib

CANONICAL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CANONICAL_HOOK = os.path.join(CANONICAL_DIR, "hooks.json")
CANONICAL_SCRIPT = os.path.join(CANONICAL_DIR, "scripts", "aoz_approval_hook.py")

def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest().upper()

def bootstrap(target_worktree: str) -> bool:
    if not os.path.exists(target_worktree):
        print(f"Error: Target worktree directory does not exist: {target_worktree}")
        return False

    target_agents = os.path.join(target_worktree, ".agents")
    target_scripts = os.path.join(target_agents, "scripts")
    os.makedirs(target_scripts, exist_ok=True)

    dest_hook = os.path.join(target_agents, "hooks.json")
    dest_script = os.path.join(target_scripts, "aoz_approval_hook.py")

    if os.path.abspath(CANONICAL_HOOK) != os.path.abspath(dest_hook):
        shutil.copyfile(CANONICAL_HOOK, dest_hook)
    if os.path.abspath(CANONICAL_SCRIPT) != os.path.abspath(dest_script):
        shutil.copyfile(CANONICAL_SCRIPT, dest_script)

    hook_ok = (sha256(dest_hook) == sha256(CANONICAL_HOOK))
    script_ok = (sha256(dest_script) == sha256(CANONICAL_SCRIPT))

    if hook_ok and script_ok:
        print(f"[BOOTSTRAP OK] Successfully initialized canonical hooks in: {target_worktree}")
        return True
    else:
        print(f"[BOOTSTRAP FAILED] Hash verification failed for: {target_worktree}")
        return False

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python bootstrap_worktree.py <target_worktree_path>")
        sys.exit(1)
    target = sys.argv[1]
    success = bootstrap(target)
    sys.exit(0 if success else 1)
