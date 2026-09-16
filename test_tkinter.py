"""Test tkinter window - xem co hien thi duoc khong."""
import sys
print(f"Python: {sys.version}")
print(f"Tkinter version: {sys.modules.get('tkinter', 'NOT IMPORTED')}")

try:
    import tkinter as tk
    print("tkinter imported OK")
    
    root = tk.Tk()
    print("Tk() created")
    root.title("LDPlayer Test")
    print("title set")
    root.geometry("400x300+100+100")
    print("geometry set")
    root.lift()
    print("lifted")
    root.attributes("-topmost", True)
    print("topmost set")
    
    label = tk.Label(root, text="BAN THAY CUA SO NAY KHONG?", font=("Arial", 20))
    label.pack(pady=50)
    print("label added")
    
    root.update()
    print("update() done - window should be visible NOW")
    
    root.after(10000, root.destroy)
    root.mainloop()
    print("Done")
except Exception as e:
    print(f"ERROR: {e}")
    import traceback
    traceback.print_exc()
