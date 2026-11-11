"""
Live Test Runner for Biochemical Exploration Task on LDPlayer.
Chay truc tiep bang: python run_live_bio_exploration.py
"""
import sys
import os

from ldplayer_adapter import LDPlayerAdapter
from bio_exploration_task import BioExplorationTask, BioExplorationConfig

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

    config = BioExplorationConfig()
    
    print("\n>>> [LIVE TEST] BAT DAU CHAY BIOCHEMICAL EXPLORATION TASK...")
    task = BioExplorationTask(adapter=adapter, config=config, on_progress=on_progress)
    result = task.run()

    last = task.last_result()
    print("\n" + "=" * 60)
    print(f"KET QUA CUOI CUNG: {result.name} (Success: {last.success if last else False})")
    if last and last.summary:
        print(f"CHI TIET: {last.summary}")
    print("=" * 60)

if __name__ == "__main__":
    main()
