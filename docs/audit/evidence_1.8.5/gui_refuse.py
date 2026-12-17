# Run from this folder with the repository on sys.path (replace REPO with the checkout path). Synthetic data only.
import sys; sys.path.insert(0,"REPO"); sys.path.insert(0,"REPO/tests")
import types; _pt=types.ModuleType("pytest"); _pt.mark=types.SimpleNamespace(parametrize=lambda *a,**k:(lambda f:f)); sys.modules["pytest"]=_pt
from accio import gui
from accio.export import ReviewExportError
out=open("gui_refuse.txt","w")
for n in ("showerror","showinfo","showwarning"): setattr(gui.messagebox,n,lambda *a,n=n,**k: out.write(f"{n} {a}\n"))
import test_patch_182 as t
app=gui.AccioApp(); app.results=t.big(); app.run_info={"Duplicate policy (research analyses)":"exclude_confirmed"}
gui.filedialog.asksaveasfilename=lambda **k:"out/gui.xlsx"
gui.open_path=lambda p:None
def boom(*a,**k): raise ReviewExportError("cohort fingerprint differs")
gui.export_review=boom
try:
    app.make_review_sample(); out.write("returned normally\n")
except Exception as e:
    out.write(f"UNCAUGHT {type(e).__name__}: {e}\n")
out.close(); app.destroy()
