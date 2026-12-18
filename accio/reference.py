"""Reference standard for validation (1.8.8, finding F3; approved decision Q4, option A).

Per review unit, from the two reviewers' states (Positive, Negative, Indeterminate, Missing, Invalid):

    R1 \\ R2         P               N               I               Missing         Invalid
    P               P (agreed)      adjudication    adjudication    adjudication    repair/adjudication
    N               adjudication    N (agreed)      adjudication    adjudication    repair/adjudication
    I               adjudication    adjudication    I (agreed)      adjudication    repair/adjudication
    Missing         adjudication    adjudication    adjudication    UNRESOLVED      repair/adjudication
    Invalid         repair/adj.     repair/adj.     repair/adj.     repair/adj.     repair/adjudication

Nothing is decided automatically: a unit that needs adjudication stays UNRESOLVED (never negative) until a
verified adjudication workbook gives it a final label with a reason. The validation report must name the
reference standard chosen by the user: Reviewer 1, Reviewer 2, agreed labels only, or the adjudicated
reference. Originals are kept; every final label records its source.
"""
from __future__ import annotations

import json
import secrets
import time

from .research import norm_id, shown_example

REF_R1 = "Reviewer 1 labels"
REF_R2 = "Reviewer 2 labels"
REF_AGREED = "Agreed labels only (both reviewers gave the same label)"
REF_ADJ = "Adjudicated reference (agreed labels + adjudicated disagreements)"
REF_SINGLE = "Reviewer 1 labels (single reviewer; no second review)"
CHOICES = (REF_R1, REF_R2, REF_AGREED, REF_ADJ)
SHORT = {"Positive": "P", "Negative": "N", "Indeterminate": "I", "Missing": "Missing", "Invalid": "Invalid"}
ADJ_STATUSES = ("pending", "adjudicated", "not adjudicated")
ADJ_COLS = ["Review ID", "Row check (do not edit)", "Reviewer 1 label", "Reviewer 2 label", "Reviewer 1 notes",
            "Reviewer 2 notes", "Adjudication status", "Final adjudicated label (1 / 0 / I)",
            "Reason for the final label", "Date adjudicated", "Adjudicator"]
ADJ_ID = "Adjudication ID"


class AdjudicationError(ValueError):
    """An adjudication workbook that cannot be proven complete and unchanged: nothing is imported."""


def rule(a: str, b: str) -> str:
    """'agreed', 'unresolved' (both missing) or 'adjudication' for one unit's two reviewer states."""
    if a == b and a in ("Positive", "Negative", "Indeterminate"):
        return "agreed"
    if a == b == "Missing":
        return "unresolved"
    return "adjudication"


def adjudication_units(ag) -> list:
    """Units that go to the adjudicator: every unit except agreed ones and those that NO reviewer answered."""
    return [k for k, a, b in ag["per_unit"] if rule(a, b) == "adjudication"]


def reference_table(ag, adjudication=None) -> list:
    """One row per review unit: unit, R1, R2, final (P/N/I or None), source. adjudication = {unit: {"final":
    "P"|"N"|"I"|None, "status": ..., "reason": ..., "date": ..., "adjudicator": ...}} from import_adjudication."""
    adjudication = adjudication or {}
    rows = []
    for k, a, b in ag["per_unit"]:
        r = rule(a, b)
        row = {"unit": k, "Reviewer 1": SHORT[a], "Reviewer 2": SHORT[b], "final": None, "source": "",
               "reason": "", "date": "", "adjudicator": ""}
        if r == "agreed":
            row["final"], row["source"] = SHORT[a], "agreed (both reviewers)"
        elif r == "unresolved":
            row["source"] = "unresolved (no reviewer answered)"
        else:
            adj = adjudication.get(norm_id(k))
            if adj and adj["status"] == "adjudicated":
                row.update(final=adj["final"], source="adjudicated", reason=adj["reason"], date=adj["date"],
                           adjudicator=adj["adjudicator"])
            elif adj:
                row["source"] = "unresolved (adjudicator did not decide)"
            else:
                row["source"] = "unresolved (adjudication required" + (
                    "; a reviewer's answer is invalid" if "Invalid" in (a, b) else "") + ")"
        rows.append(row)
    return rows


def reference_states(choice, s1, s2, table, adjudicated: bool) -> tuple:
    """(states for validate(), disclosure dict). Never substitutes Reviewer 1 for another choice."""
    if choice not in CHOICES and choice != REF_SINGLE:
        raise ValueError("Choose the reference standard.")
    if choice in (REF_R1, REF_SINGLE):
        st, label = s1, choice
    elif choice == REF_R2:
        if s2 is None:
            raise ValueError("No second reviewer is loaded.")
        st, label = s2, choice
    else:
        if table is None:
            raise ValueError("No second reviewer is loaded.")
        if choice == REF_ADJ and not adjudicated:
            raise ValueError("No adjudication has been imported yet.")
        st = {"labels": {}, "indeterminate": set(), "conflicting": set(), "unrecognised": set(), "repeated": 0}
        for r in table:
            if r["final"] is None or (choice == REF_AGREED and r["source"] != "agreed (both reviewers)"):
                continue
            if r["final"] == "I":
                st["indeterminate"].add(r["unit"])
            else:
                st["labels"][r["unit"]] = r["final"] == "P"
        label = choice
    counts = {}
    if table is not None:
        for r in table:
            src = r["source"].split(" (")[0] if r["source"] else ""
            if choice == REF_AGREED and src == "adjudicated":
                src = "excluded (not agreed)"
            counts[src] = counts.get(src, 0) + 1
    disclosure = {"Reference standard": label,
                  "Final labels by source": "; ".join(f"{v} {k}" for k, v in sorted(counts.items())) or "—",
                  "Unresolved units": sum(1 for r in (table or []) if r["final"] is None)
                  if choice in (REF_AGREED, REF_ADJ) else "—",
                  "Note": "Unresolved units are not counted as negative; they are left out of the estimates."}
    return st, disclosure


# ---- adjudication round trip --------------------------------------------------------------------------------
def _manifest_dir():
    from .transact import _private_dir, data_root
    return _private_dir(data_root() / "adjudications")


def new_manifest(design_id, units_shown: list, r1: dict, r2: dict) -> dict:
    """Recorded in Accio's protected area when the adjudication workbook is written: what was sent out. Holds
    review codes only (no MRN)."""
    from .research import new_row_tokens
    toks = new_row_tokens(len(units_shown))
    return {ADJ_ID: time.strftime("%Y%m%d-") + secrets.token_hex(4).upper(), "Design ID": str(design_id),
            "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            "units": {norm_id(c): {"shown": c, "token": t, "r1": r1[c], "r2": r2[c]}
                      for c, t in zip(units_shown, toks)}}


def save_manifest(m: dict):
    from .transact import _fsync_write
    _fsync_write(_manifest_dir() / f"{m[ADJ_ID]}.json", json.dumps(m, indent=1).encode("utf-8"))


def load_manifest(adj_id: str) -> dict:
    import re
    if not re.fullmatch(r"[0-9A-Za-z-]{6,40}", adj_id or ""):
        raise AdjudicationError("The workbook's Adjudication ID is missing or not valid.")
    p = _manifest_dir() / f"{adj_id}.json"
    if not p.exists():
        raise AdjudicationError(f"Adjudication {adj_id} was not created by this Accio installation (no record of "
                                "it). Import it on the computer that wrote it, or create a new adjudication workbook.")
    return json.loads(p.read_text(encoding="utf-8"))


def import_adjudication(path, design_id, expected_units=None) -> dict:
    """Read a completed adjudication workbook. All-or-nothing: raises AdjudicationError unless every row is a
    unit that was sent out (code + row check, each once, none missing), the reviewer labels are unchanged,
    every row is 'adjudicated' (final 1/0/I with a reason) or 'not adjudicated' (stays unresolved), and the
    Design ID matches. Returns {"Adjudication ID", "decisions": {norm code: {...}}}."""
    from openpyxl import load_workbook
    from .ingest import _fmt
    from .research import norm_token
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001
        raise AdjudicationError(f"The file could not be read as a workbook ({type(e).__name__}).")
    try:
        if "Adjudication" not in wb.sheetnames or "About" not in wb.sheetnames:
            raise AdjudicationError("This is not an Accio adjudication workbook (sheets missing).")
        about = {r[0]: r[1] for r in wb["About"].iter_rows(values_only=True) if r and r[0]}
        rows = [list(r) for r in wb["Adjudication"].iter_rows(values_only=True)]
    finally:
        wb.close()
    m = load_manifest(str(about.get(ADJ_ID) or ""))
    if str(about.get("Design ID") or "") != m["Design ID"] or m["Design ID"] != str(design_id or ""):
        raise AdjudicationError("The adjudication workbook belongs to another review design than the reviewers "
                                "loaded now.")
    head = [str(h or "").strip() for h in (rows[0] if rows else [])]
    if head[:len(ADJ_COLS)] != ADJ_COLS:
        raise AdjudicationError("The adjudication sheet's columns were changed (moved, renamed or deleted).")
    ix = {h: i for i, h in enumerate(head)}
    decisions, seen, problems = {}, set(), []
    for n, r in enumerate(rows[1:], 2):
        r = r + [None] * (len(head) - len(r))
        code = norm_id(_fmt(r[ix["Review ID"]]) or "")
        if not code and not any(v not in (None, "") for v in r):
            continue
        u = m["units"].get(code)
        if u is None:
            problems.append(f"row {n}: review ID {shown_example(code) if code else '(empty)'} was not sent for adjudication")
            continue
        if code in seen:
            problems.append(f"row {n}: review ID {shown_example(u['shown'])} appears more than once")
            continue
        seen.add(code)
        if norm_token(r[ix["Row check (do not edit)"]]) != u["token"]:
            problems.append(f"row {n}: review ID and row check do not match (rows partly sorted or edited)")
            continue
        if (_fmt(r[ix["Reviewer 1 label"]]) != u["r1"]) or (_fmt(r[ix["Reviewer 2 label"]]) != u["r2"]):
            problems.append(f"row {n}: the reviewers' original labels were changed")
            continue
        status = str(r[ix["Adjudication status"]] or "").strip().lower()
        final = str(_fmt(r[ix["Final adjudicated label (1 / 0 / I)"]]) or "").strip().upper()
        reason = str(r[ix["Reason for the final label"]] or "").strip()
        if status not in ADJ_STATUSES:
            problems.append(f"row {n}: status must be one of {', '.join(ADJ_STATUSES)}")
        elif status == "pending":
            problems.append(f"row {n}: still pending")
        elif status == "adjudicated":
            if final not in ("1", "0", "I"):
                problems.append(f"row {n}: an adjudicated unit needs a final label of 1, 0 or I")
            elif not reason:
                problems.append(f"row {n}: an adjudicated unit needs a reason")
        elif final:
            problems.append(f"row {n}: 'not adjudicated' but a final label was entered")
        decisions[code] = {"status": status, "final": {"1": "P", "0": "N", "I": "I"}.get(final),
                           "reason": reason, "date": str(_fmt(r[ix["Date adjudicated"]]) or ""),
                           "adjudicator": str(r[ix["Adjudicator"]] or "").strip(), "shown": u["shown"]}
    missing = set(m["units"]) - seen
    if missing:
        problems.append(f"{len(missing)} unit(s) sent for adjudication are missing from the workbook")
    if expected_units is not None and {norm_id(x) for x in expected_units} != set(m["units"]):
        problems.append("the units needing adjudication changed since this workbook was made (other reviewer "
                        "files are loaded now)")
    if problems:
        raise AdjudicationError("The adjudication was NOT imported; nothing was changed.\n• " + "\n• ".join(
            problems[:12]) + (f"\n• … and {len(problems) - 12} more" if len(problems) > 12 else ""))
    return {ADJ_ID: m[ADJ_ID], "decisions": decisions}
