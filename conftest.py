"""Repository-wide pytest collection policy."""

# Interactive hardware diagnostics are scripts, not automated tests. Importing
# this module attempts a live LDPlayer connection and opens a Tk window.
collect_ignore = [
    "coordinate_test.py",
    "navigator_flow_test.py",
    "phase1_test.py",
    "run_live_dependency_resolver_test.py",
    "template_test.py",
    "test_main_debug.py",
    "test_tkinter.py",
]


def _keep_tests_offline():
    """Tests never start, close or reach the LDPlayer and the phones of this PC.

    In force for the whole pytest process, not per test: the startup thread of a runner outlives its test, and
    with a fixture that was undone by then it opened the user's real LDPlayer (2027-01-02).
    A test that patches subprocess.run or psutil itself still sees its own fake.
    """
    import os
    import subprocess
    import sys

    blocked = {"ldconsole", "dnconsole", "dnplayer", "dnmultiplayer", "dnmultiplayerex", "ld", "adb", "taskkill"}

    def program(args):
        if isinstance(args, (list, tuple)):
            first = str(args[0]) if args else ""
        else:
            text = str(args).strip()
            first = text[1:].split('"')[0] if text.startswith('"') else text.split(" ")[0]
        return os.path.basename(first.replace("\\", "/")).lower().removesuffix(".exe")

    real_run = subprocess.run

    def run(*popenargs, **k):
        args = popenargs[0] if popenargs else k.get("args")
        if program(args) in blocked:
            empty = "" if k.get("text") or k.get("universal_newlines") or k.get("encoding") else b""
            return subprocess.CompletedProcess(args, 1, empty, empty)
        return real_run(*popenargs, **k)

    subprocess.run = run

    def refuse(event, args):                     # every other way to start a program
        if event == "subprocess.Popen" and (program(args[1]) in blocked or args[0] and program([args[0]]) in blocked):
            raise FileNotFoundError(f"offline tests do not start {args[0] or args[1]}")
        if event in ("os.startfile", "os.system") and program(args[0]) in blocked:
            raise FileNotFoundError(f"offline tests do not start {args[0]}")

    sys.addaudithook(refuse)

    try:
        import psutil
    except ImportError:
        return

    def spare(method):
        def guarded(self):
            if any(n in self.name().lower() for n in ("dnplayer", "boxheadless", "ld9box")):
                raise psutil.AccessDenied(self.pid)
            return method(self)
        return guarded

    psutil.Process.kill = spare(psutil.Process.kill)
    psutil.Process.terminate = spare(psutil.Process.terminate)


_keep_tests_offline()
