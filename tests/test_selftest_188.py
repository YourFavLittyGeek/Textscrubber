"""1.8.8 F12: the headless self-test that Windows CI runs on the frozen and on the installed program."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
needs_tk = pytest.mark.skipif(importlib.util.find_spec("tkinter") is None
                              or importlib.util.find_spec("customtkinter") is None, reason="no GUI toolkit")


@needs_tk
def test_self_test_passes_and_writes_result(tmp_path):
    out = tmp_path / "st.json"
    env = {k: v for k, v in os.environ.items() if k not in ("ACCIO_DATA_DIR", "ACCIO_KEYS_DIR", "DISPLAY")}
    p = subprocess.run([sys.executable, str(ROOT / "run_accio.py"), "--self-test", str(out)], cwd=tmp_path,
                       env=env, capture_output=True, text=True, timeout=180)
    res = json.loads(out.read_text(encoding="utf-8"))
    assert p.returncode == 0 and res["ok"], res
    assert len(res["checks"]) == 6 and all(c["ok"] for c in res["checks"].values())
    # 1.9: the sixth check runs the bundled demo project end to end
    assert any(k.startswith("demo project end to end") for k in res["checks"])


def test_self_test_reports_a_failing_check(monkeypatch, tmp_path):
    from accio import engine, selftest
    monkeypatch.setattr(engine, "analyze", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("broken")))
    res = selftest.run_checks()
    assert not res["ok"] and not res["checks"]["classification of synthetic reports"]["ok"]
    assert "broken" in res["checks"]["classification of synthetic reports"]["detail"]
