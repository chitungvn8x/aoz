import os
import shutil
import hashlib

CANONICAL_HOOK = r"D:\Automation AI Tool\AOZ_ORCHESTRATION\.agents\hooks.json"
CANONICAL_SCRIPT = r"D:\Automation AI Tool\AOZ_ORCHESTRATION\.agents\scripts\aoz_approval_hook.py"

def get_hash(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest().upper()

expected_hook_hash = get_hash(CANONICAL_HOOK)
expected_script_hash = get_hash(CANONICAL_SCRIPT)

print(f"Canonical Hook Hash:   {expected_hook_hash}")
print(f"Canonical Script Hash: {expected_script_hash}")

worktrees = [
    r"D:\Automation AI Tool\AOZ",
    r"D:\Automation AI Tool\AOZ_ORCHESTRATION",
    r"D:\Automation AI Tool\AOZ_INTEGRATION",
    r"D:\Automation AI Tool\AOZ_QUEST",
    r"D:\Automation AI Tool\AOZ_READ_EMAIL"
]

for wt in worktrees:
    target_agents = os.path.join(wt, ".agents")
    target_scripts = os.path.join(target_agents, "scripts")
    os.makedirs(target_scripts, exist_ok=True)
    
    target_hook = os.path.join(target_agents, "hooks.json")
    target_script = os.path.join(target_scripts, "aoz_approval_hook.py")
    
    if os.path.abspath(CANONICAL_HOOK) != os.path.abspath(target_hook):
        shutil.copyfile(CANONICAL_HOOK, target_hook)
    if os.path.abspath(CANONICAL_SCRIPT) != os.path.abspath(target_script):
        shutil.copyfile(CANONICAL_SCRIPT, target_script)
    
    h_hash = get_hash(target_hook)
    s_hash = get_hash(target_script)
    
    status = "OK" if h_hash == expected_hook_hash and s_hash == expected_script_hash else "MISMATCH"
    print(f"[{os.path.basename(wt)}] Hook: {h_hash[:10]}... Script: {s_hash[:10]}... Status: {status}")
