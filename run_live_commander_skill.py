"""
Live Test Runner for Commander Skill Harvest Task on LDPlayer.
Chay truc tiep bang: python run_live_commander_skill.py
"""
import sys
import os

from ldplayer_adapter import LDPlayerAdapter
from commander_skill_task import CommanderSkillTask, CommanderSkillConfig

def main():
    print("=" * 60)
    print(">>> [LIVE TEST] KET NOI GIA LAP LDPLAYER...")
    print("=" * 60)
    
    adapter = LDPlayerAdapter()
    adapter.connect()
    
    hwnd = getattr(adapter, "_hwnd", "N/A")
    render_hwnd = getattr(adapter, "_render_hwnd", "N/A")
    print(f">>> [LIVE TEST] Da ket noi: Main HWND={hwnd}, Render HWND={render_hwnd}")
    
    def on_progress(step, msg):
        print(f">>> [{step}] {msg}")

    config = CommanderSkillConfig()
    
    print("\n>>> [LIVE TEST] BAT DAU CHAY COMMANDER SKILL HARVEST TASK...")
    task = CommanderSkillTask(adapter=adapter, config=config, on_progress=on_progress)
    result = task.run()

    last = task.last_result()
    print("\n" + "=" * 60)
    print(f"KET QUA CUOI CUNG: {result.name} (Success: {last.success if last else False})")
    if last and last.summary:
        print(f"CHI TIET: {last.summary}")
    print("=" * 60)

if __name__ == "__main__":
    main()
