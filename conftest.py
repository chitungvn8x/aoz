"""Repository-wide pytest collection policy."""

# Interactive hardware diagnostics are scripts, not automated tests. Importing
# this module attempts a live LDPlayer connection and opens a Tk window.
collect_ignore = [
    "coordinate_test.py",
    "navigator_flow_test.py",
    "phase1_test.py",
    "run_live_dependency_resolver_test.py",
    "tools/legacy/template_test.py",
    "tools/legacy/test_main_debug.py",
    "test_tkinter.py",
]
