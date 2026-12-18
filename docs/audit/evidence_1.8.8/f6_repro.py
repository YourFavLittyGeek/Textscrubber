"""F6 evidence: how a coded reviewer workbook's answers are read by the label dialog's parser.
Usage: python f6_repro.py <accio root>. Synthetic answers only."""
import inspect
import sys
from pathlib import Path

root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
import accio  # noqa: E402
from accio.research import collect_label_states  # noqa: E402

strict = "strict" in inspect.signature(collect_label_states).parameters
answers = [("RV-0001", "none"), ("RV-0002", "-"), ("RV-0003", "control"), ("RV-0004", "likely"), ("RV-0005", "1")]
s = collect_label_states(answers, strict=True) if strict else collect_label_states(answers)
print("Accio", accio.__version__, "tree:", root.name, "| coded workbooks parsed strictly:", strict)
for k, raw in answers:
    state = ("Positive" if s["labels"][k] else "Negative") if k in s["labels"] else (
        "Indeterminate" if k in s["indeterminate"] else "NOT RECOGNISED (left out)")
    print(f"  {raw!r:10} -> {state}")
