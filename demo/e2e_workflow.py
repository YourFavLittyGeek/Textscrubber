"""Drive the real Accio window through the whole workflow on the synthetic demo project, like a user would.

    python demo/e2e_workflow.py OUTPUT_FOLDER          (needs a display; on Linux run under Xvfb)

File dialogs and message boxes are answered by this script (each answer is logged); everything else is the
application's own code path: the same buttons call the same methods. Screenshots of each stage are saved in
OUTPUT_FOLDER/screens when ImageMagick's `import` is available. Writes OUTPUT_FOLDER/e2e_log.json.
Nothing touches the real settings, keys or session: ACCIO_DATA_DIR / ACCIO_KEYS_DIR point inside OUTPUT_FOLDER.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

for _s in (sys.stdout, sys.stderr):           # a Windows console code page cannot print every character
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "e2e_out").resolve()
shutil.rmtree(OUT, ignore_errors=True)
(OUT / "screens").mkdir(parents=True)
os.environ["ACCIO_DATA_DIR"] = str(OUT / "appdata")
os.environ["ACCIO_KEYS_DIR"] = str(OUT / "keys")
os.environ["USERPROFILE"] = os.environ["HOME"] = str(OUT / "home")       # settings / Documents isolated
os.environ["LOCALAPPDATA"] = str(OUT / "localappdata")                   # last-session file isolated (Windows)
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DEMO = OUT / "demo project"
sys.path.insert(0, str(ROOT / "demo"))
SHIPPED = ROOT / "demo" / "Accio demo project"
if SHIPPED.exists():                 # the committed demo project (no extra packages needed)
    shutil.copytree(SHIPPED, DEMO)
else:                                # rebuild it (needs python-docx and reportlab)
    import make_demo_project  # noqa: E402
    make_demo_project.build(DEMO)

from accio import gui as g  # noqa: E402

LOG, MSGS, ANSWERS = [], [], {}


def say(kind, *a, **k):
    MSGS.append((kind, " ".join(str(x) for x in a)[:600]))
    return ANSWERS.get(kind, True)


for n in ("showerror", "showinfo", "showwarning"):
    setattr(g.messagebox, n, lambda *a, n=n, **k: say(n, *a))
g.messagebox.askyesno = lambda *a, **k: say("askyesno", *a)
g.messagebox.askyesnocancel = lambda *a, **k: say("askyesnocancel", *a)
g.messagebox.askokcancel = lambda *a, **k: say("askokcancel", *a)
g.open_path = lambda p: MSGS.append(("open", str(p)))
DIALOG = {}
g.filedialog.askopenfilename = lambda **k: DIALOG.pop("open", "")
g.filedialog.askdirectory = lambda **k: DIALOG.pop("dir", "")
g.filedialog.asksaveasfilename = lambda **k: DIALOG.pop("save", "")
NAMES = []
g.simpledialog.askstring = lambda *a, **k: NAMES.pop(0) if NAMES else None

app = g.AccioApp()


def pump(sec=0.3):
    end = time.time() + sec
    while time.time() < end:
        app.update()
        time.sleep(0.02)


def wait(cond, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        app.update()
        if cond():
            return True
        time.sleep(0.05)
    return False


def shot(name):
    pump(0.4)
    if shutil.which("import"):
        subprocess.run(["import", "-window", "root", str(OUT / "screens" / f"{name}.png")], check=False)


def step(workflow, test, expected, actual, ok):
    LOG.append({"workflow": workflow, "test": test, "expected": expected, "actual": actual,
                "status": "Working" if ok is True else ("Partially working" if ok == "partial" else "Broken"),
                "messages": MSGS[:]})
    MSGS.clear()
    print(("PASS " if ok is True else "PART " if ok == "partial" else "FAIL ") + f"[{workflow}] {test}: {actual}")


def dialogs():
    return [w for w in app.winfo_children() if isinstance(w, g.ctk.CTkToplevel) and w.winfo_exists()]


pump(1.5)
shot("01 start")
step("Startup", "start the application with no settings", "main window, no error dialogs",
     f"window '{app.title()}', pages {list(app.pages)}", not [m for m in MSGS if m[0] == "showerror"])

STAGES = os.environ.get("E2E_STAGES", "all")
exec(compile(open(ROOT / "demo" / "e2e_stages.py", encoding="utf-8").read(), "e2e_stages.py", "exec"))

(OUT / "e2e_log.json").write_text(json.dumps(LOG, indent=1, default=str), encoding="utf-8")
print(f"\n{sum(s['status'] == 'Working' for s in LOG)} working, "
      f"{sum(s['status'] == 'Partially working' for s in LOG)} partial, "
      f"{sum(s['status'] == 'Broken' for s in LOG)} broken  ->  {OUT / 'e2e_log.json'}")
app.destroy()
sys.exit(0 if all(s["status"] == "Working" for s in LOG) else 1)
