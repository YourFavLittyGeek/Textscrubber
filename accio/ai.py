"""Optional local AI second reader (Ollama on this computer — nothing leaves the PC).

Accio's rules stay the primary method; the model only re-reads selected reports
(by default the "Possible" ones) and answers yes / no / uncertain with a quote.
Quotes that do not appear verbatim in the report are rejected (hallucination guard).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

DEFAULT_HOST = "http://localhost:11434"
DEFAULT_MODEL = "llama3.1:8b"

SYSTEM = ("You are a careful radiologist assisting a research study. Read the report and decide whether it "
          "describes the target diagnosis in THIS patient. Negated, resolved, family-history or purely "
          "differential mentions do not count as 'yes'. Answer only with JSON: "
          '{"answer": "yes" | "no" | "uncertain", "quote": "<exact sentence from the report that supports '
          'the answer, or empty>", "confidence": <0-100>}')


# Never use a system/corporate proxy: urllib honours HTTP_PROXY even for localhost, which would send the
# report text off this computer. No redirects either (a local server must not bounce us elsewhere).
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
MAX_CHARS = 12000


def _local_only(host: str):
    if not re.match(r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?/?$", host.strip()):
        raise ValueError("For patient privacy the AI reader only connects to a model on this computer "
                         "(localhost).")


def status(host=DEFAULT_HOST, timeout=2):
    """Return list of installed model names, or raise if Ollama is not running."""
    _local_only(host)
    with _OPENER.open(host.rstrip("/") + "/api/tags", timeout=timeout) as r:
        return [m["name"] for m in json.load(r).get("models", [])]


def find_ollama():
    """Path of ollama.exe / ollama if installed (the Accio installer puts it in the per-user location)."""
    cands = [shutil.which("ollama")]
    if os.environ.get("LOCALAPPDATA"):
        cands.append(os.path.join(os.environ["LOCALAPPDATA"], "Programs", "Ollama", "ollama.exe"))
    return next((c for c in cands if c and os.path.isfile(c)), None)


def ensure_running(host=DEFAULT_HOST, wait=15):
    """Return installed models; start the local Ollama server first if it is installed but not running.
    Raises FileNotFoundError if Ollama is not installed."""
    try:
        return status(host)
    except (urllib.error.URLError, OSError):
        pass
    exe = find_ollama()
    if not exe:
        raise FileNotFoundError("Ollama is not installed")
    flags = 0x08000000 if sys.platform.startswith("win") else 0          # CREATE_NO_WINDOW
    subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     stdin=subprocess.DEVNULL, creationflags=flags)
    t0 = time.time()
    while time.time() - t0 < wait:
        time.sleep(0.5)
        try:
            return status(host)
        except (urllib.error.URLError, OSError):
            continue
    raise TimeoutError("Ollama was started but did not answer.")


def pull(model=DEFAULT_MODEL, host=DEFAULT_HOST, progress=None, stop=None):
    """Download a model into the local Ollama (it fetches from the Ollama library; no report data is sent).
    progress(done_bytes, total_bytes, status_text)."""
    _local_only(host)
    req = urllib.request.Request(host.rstrip("/") + "/api/pull", data=json.dumps({"model": model}).encode(),
                                 headers={"Content-Type": "application/json"})
    with _OPENER.open(req, timeout=3600) as r:
        for line in r:
            if stop and stop():
                return False
            if not line.strip():
                continue
            d = json.loads(line)
            if d.get("error"):
                raise RuntimeError(d["error"])
            if progress:
                progress(d.get("completed", 0), d.get("total", 0), d.get("status", ""))
            if d.get("status") == "success":
                return True
    return False


def question_for(profile) -> str:
    return (f"Target diagnosis: {profile.name}. {profile.description} "
            f"Key findings: " + "; ".join(c.name for c in profile.concepts if c.weight > 0) + ".")


def review(text, question, model=DEFAULT_MODEL, host=DEFAULT_HOST, timeout=180):
    _local_only(host)
    body = {
        "model": model, "stream": False, "format": "json", "options": {"temperature": 0, "seed": 42},
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": f"{question}\n\nREPORT:\n{text[:MAX_CHARS]}"}],
    }
    req = urllib.request.Request(host.rstrip("/") + "/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with _OPENER.open(req, timeout=timeout) as r:
        content = json.load(r)["message"]["content"]
    try:
        out = json.loads(content)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", content, re.S)
        out = json.loads(m.group()) if m else {}
    ans = str(out.get("answer", "")).strip().lower()
    ans = ans if ans in ("yes", "no", "uncertain") else "uncertain"
    quote = str(out.get("quote", "")).strip()
    norm = lambda s: re.sub(r"\s+", " ", s).strip().lower()
    verified = bool(quote) and norm(quote) in norm(text)
    ans_note = ""
    if ans == "yes" and not verified:          # a "yes" must be backed by a verbatim quote (empty = not backed)
        ans = "uncertain"
        ans_note = " (no supporting quote — downgraded)" if not quote else " (quote not found in report — downgraded)"
    if len(text) > MAX_CHARS:
        ans_note += f" [AI read only the first {MAX_CHARS:,} characters]"
    try:
        conf = int(float(out.get("confidence", 0)))
    except (TypeError, ValueError):
        conf = 0
    return {"AI verdict": ans, "AI evidence": quote + ans_note, "AI confidence": max(0, min(100, conf)),
            "AI model": model}


def review_many(results, profile, classes=("Possible",), model=DEFAULT_MODEL, host=DEFAULT_HOST,
                progress=None, stop=None):
    todo = [r for r in results if r.classification in classes]
    q = question_for(profile)
    for i, r in enumerate(todo, 1):
        if stop and stop():
            break
        try:
            r.meta.update(review(r.text, q, model, host))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as e:
            r.meta.update({"AI verdict": "error", "AI evidence": str(e)[:200], "AI model": model})
        if progress:
            progress(i, len(todo))
    return len(todo)
