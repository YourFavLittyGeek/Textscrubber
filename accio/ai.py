"""Optional local AI second reader (Ollama on this computer — nothing leaves the PC).

Accio's rules stay the primary method; the model only re-reads selected reports
(by default the "Possible" ones) and answers yes / no / uncertain with a quote.
Quotes that do not appear verbatim in the report are rejected (hallucination guard).
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

DEFAULT_HOST = "http://localhost:11434"
DEFAULT_MODEL = "llama3.1:8b"

SYSTEM = ("You are a careful radiologist assisting a research study. Read the report and decide whether it "
          "describes the target diagnosis in THIS patient. Negated, resolved, family-history or purely "
          "differential mentions do not count as 'yes'. Answer only with JSON: "
          '{"answer": "yes" | "no" | "uncertain", "quote": "<exact sentence from the report that supports '
          'the answer, or empty>", "confidence": <0-100>}')


def _local_only(host: str):
    if not re.match(r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?/?$", host.strip()):
        raise ValueError("For patient privacy the AI reader only connects to a model on this computer "
                         "(localhost).")


def status(host=DEFAULT_HOST, timeout=2):
    """Return list of installed model names, or raise if Ollama is not running."""
    _local_only(host)
    with urllib.request.urlopen(host.rstrip("/") + "/api/tags", timeout=timeout) as r:
        return [m["name"] for m in json.load(r).get("models", [])]


def question_for(profile) -> str:
    return (f"Target diagnosis: {profile.name}. {profile.description} "
            f"Key findings: " + "; ".join(c.name for c in profile.concepts if c.weight > 0) + ".")


def review(text, question, model=DEFAULT_MODEL, host=DEFAULT_HOST, timeout=180):
    _local_only(host)
    body = {
        "model": model, "stream": False, "format": "json", "options": {"temperature": 0, "seed": 42},
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": f"{question}\n\nREPORT:\n{text[:12000]}"}],
    }
    req = urllib.request.Request(host.rstrip("/") + "/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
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
    if quote and not verified:
        ans_note = " (quote not found in report — downgraded)"
        ans = "uncertain" if ans == "yes" else ans
    else:
        ans_note = ""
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
