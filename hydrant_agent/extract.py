"""Field extraction: the model reads the submission; code validates what it returns.

The model never computes anything here. It copies values from the text into a
fixed JSON shape. Every numeric value is then checked against the source text
(grounding check) so a value the model invented cannot reach the log.
"""

from __future__ import annotations

import json
import re

from pydantic import ValidationError

from . import llm
from .schema import FieldTest, Outlet

SYSTEM = """You extract hydrant flow test data from field reports for a water utility.
A report may be an email thread with replies and quoted earlier messages. It may contain MORE THAN ONE
flow test (for example an original test and a retest on a later date). Return EVERY distinct test,
most recent first. A test is one set of static/residual/pitot readings taken on one date.
Copy values exactly as written. Do not calculate, convert units, or guess.
If a value is not in the text, use null. Return only JSON with this shape:
{"tests": [
 {
  "residual_hydrant_id": string|null,   // ID code of the TEST hydrant where static and residual were read.
                                          // An ID code only, never a street location or description.
  "hydrant_id_from_context": boolean,     // true if this test's IDs come from ANOTHER message in the thread,
                                          // e.g. a later message says "we used the same hydrants as before"
  "flow_hydrant_ids": [string],          // ID codes of hydrant(s) that were opened and flowed
  "test_date": "YYYY-MM-DD"|null,        // date the test was performed (write 1/2/26 as 2026-01-02)
  "test_time": "HH:MM"|null,
  "tester_org": string|null,             // company or department that did the test
  "static_psi": number|null,
  "residual_psi": number|null,
  "pressure_units": "psi"|string|null,   // "psi" if stated or the report says all psi; null if no units appear
  "outlets": [{"diameter_in": number|null, "pitot_psi": number|null, "coefficient": number|null,
               "reported_flow_gpm": number|null}],   // flow in gpm WRITTEN for this outlet, e.g.
                                                       // "Pitot 20 = 750 GPM" or "flowed 1,050 gpm". Never a
                                                       // projected or "available" flow; never calculated.
  "reported_projected_flow_gpm": number|null, // a PROJECTED or available flow the tester states for this test,
                                          // e.g. "Flow at 20 psi was 1257 gpm" -> 1257. Not an outlet flow.
  "reported_projected_at_psi": number|null,   // the residual pressure that projection is for (20 in that
                                          // example; testers sometimes write "20 GPM" when they mean 20 psi)
  "notes": string|null                   // problems the tester mentions, e.g. a missed reading
 }
]}
Outlet diameter: only if a size is written (e.g. "Outlet 2.5", "2-1/2 inch"). Never work it out from a flow.
Outlet coefficient: 0.9 only if the text says rounded/smooth, 0.8 for square/sharp, 0.7 for
square/projecting, or the number given; else null.
A 4-1/2 inch outlet is 4.5. A 2-1/2 inch outlet is 2.5."""


def _parse_tests(content: str) -> list[FieldTest]:
    data = json.loads(content)
    if isinstance(data, dict) and isinstance(data.get("tests"), list):
        items = data["tests"]
    elif isinstance(data, list):
        items = data
    else:  # a single test object
        items = [data]
    tests = [FieldTest.model_validate(t) for t in items if isinstance(t, dict)]
    if not tests:
        raise ValueError("no tests in response")
    return tests


def extract_with_llm(text: str, model: str | None = None) -> tuple[list[FieldTest], dict]:
    """Returns (validated tests, most recent first; meta). Retries once with the validation error."""
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"Field report:\n-----\n{text}\n-----\nJSON:"}]
    meta = {"model": model or llm.MODEL, "attempts": 0, "seconds": 0.0, "raw": None}
    last_err = None
    for _ in range(2):
        msg, secs = llm.chat(messages, model=model, json_mode=True)
        meta["attempts"] += 1
        meta["seconds"] += secs
        meta["raw"] = msg.content
        try:
            tests = _parse_tests(msg.content)
            tests.sort(key=lambda t: t.test_date or "", reverse=True)
            return tests, meta
        except (json.JSONDecodeError, ValidationError, ValueError) as e:
            last_err = str(e)[:500]
            messages += [{"role": "assistant", "content": msg.content or ""},
                         {"role": "user", "content": f"That JSON was invalid: {last_err}. Return corrected JSON only."}]
    raise ValueError(f"Extraction failed validation twice: {last_err}")


# "Flow at 20 psi was 1257 gpm", "available flow of 2,300 gpm at 20 psi": a projection, not a measured flow.
PROJECTED_FLOW = re.compile(
    r"(?:flow\s+at\s+\d+(?:\.\d+)?\s*(?:psi|gpm)?\s*(?:residual)?\s*(?:was|is|=|of|:)?\s*([\d,]+(?:\.\d+)?))"
    r"|(?:(?:available|projected|fire)\s+flow\s*(?:was|is|=|of|:)?\s*([\d,]+(?:\.\d+)?))", re.I)


def projected_flow_values(text: str) -> set[float]:
    vals = set()
    for m in PROJECTED_FLOW.finditer(text):
        for g in m.groups():
            if g:
                vals.add(float(g.replace(",", "")))
    return vals


def drop_projected_as_measured(tests: list[FieldTest], text: str) -> list[str]:
    """Clear any 'reported' outlet flow that is really a projected flow quoted in the text. Returns notes."""
    proj, notes = projected_flow_values(text), []
    for t in tests:
        for o in t.outlets:
            if o.reported_flow_gpm is not None and o.reported_flow_gpm in proj:
                notes.append(f"{o.reported_flow_gpm:,.0f} gpm ignored as an outlet flow (stated as a projected flow)")
                o.reported_flow_gpm = None
    return notes


SAME_HYDRANTS = re.compile(r"\bsame (?:test |flow |residual )?hydrants?\b", re.I)


def resolve_context_ids(tests: list[FieldTest], text: str) -> list[FieldTest]:
    """Decide in code which tests took their hydrant IDs from another message in the thread.

    The model's own yes/no on this proved inconsistent, so it is ignored. Rules (tests are most recent first):
      * Only a submission with more than one test can carry an ID from one message to another.
      * If an older test has no residual ID, the thread says "same hydrant(s)", and exactly one newer test
        names a residual ID, the older test takes that ID (and the newer test's flow IDs if it has none).
      * A test is marked ID-from-context when an older test shares its residual ID with a newer one; the
        most recent test with that ID is where the ID was stated.
    """
    for t in tests:
        t.hydrant_id_from_context = False
    if len(tests) < 2:
        return tests
    named = [t for t in tests if t.residual_hydrant_id]
    if SAME_HYDRANTS.search(text) and len({t.residual_hydrant_id for t in named}) == 1:
        src = named[0]
        for t in tests:
            if not t.residual_hydrant_id and (t.test_date or "") < (src.test_date or ""):
                t.residual_hydrant_id = src.residual_hydrant_id
                if not t.flow_hydrant_ids:
                    t.flow_hydrant_ids = list(src.flow_hydrant_ids)
    seen: set[str] = set()
    for t in tests:  # most recent first: the first test with an ID is where it was stated
        rid = t.residual_hydrant_id
        if rid and rid in seen:
            t.hydrant_id_from_context = True
        elif rid:
            seen.add(rid)
    return tests


# ---------------------------------------------------------------- baseline (no model)
_NUM = r"(\d+(?:\.\d+)?)"


def extract_with_rules(text: str) -> FieldTest:
    """Regex baseline used for comparison in the evaluation, and as a fallback when no model is running.

    Handles the structured emails and PDF forms; it is expected to miss free-form wording.
    """
    t = text
    g = lambda pat: (m.group(1) if (m := re.search(pat, t, re.I)) else None)
    resid = g(r"(?:residual|test)\s*(?:\((?:test|residual)\)\s*)?hydrant(?:\s*ID)?\s*[:=]?\s*([A-Z]+-?\d+)") or \
        g(r"residual gauge was on\s+([A-Z]+-\d+)")
    flow = re.findall(r"flow hydrant(?:\s*ID\(s\))?\s*[:=]?\s*([A-Z]+-\d+(?:\s*,\s*[A-Z]+-\d+)*)", t, re.I)
    flow_ids = [s.strip() for s in flow[0].split(",")] if flow else []
    outlets = []
    for m in re.finditer(rf"Outlet\s*\d+:\s*{_NUM}\s*in\.?.*?pitot\s*{_NUM}\s*psi(?:.*?coefficient\s*{_NUM})?", t, re.I):
        outlets.append(Outlet(diameter_in=float(m.group(1)), pitot_psi=float(m.group(2)),
                              coefficient=float(m.group(3)) if m.group(3) else None))
    if not outlets:
        for m in re.finditer(rf"^\s*\d+\s+{_NUM}\s+{_NUM}\s+{_NUM}\s*$", t, re.M):
            outlets.append(Outlet(diameter_in=float(m.group(1)), pitot_psi=float(m.group(2)),
                                  coefficient=float(m.group(3))))
    num = lambda pat: float(v) if (v := g(pat)) else None
    return FieldTest(
        residual_hydrant_id=resid,
        flow_hydrant_ids=flow_ids,
        test_date=g(r"(\d{4}-\d{2}-\d{2})"),
        test_time=g(r"\d{4}-\d{2}-\d{2}\s+(\d{2}:\d{2})") or g(r"Time:\s*(\d{2}:\d{2})"),
        tester_org=g(r"Tested by:\s*(.+)"),
        static_psi=num(rf"static(?: pressure)?\s*(?:\(psi\))?\s*[:=]?\s*{_NUM}"),
        residual_psi=num(rf"residual(?: pressure)?\s*(?:\(psi\))?\s*[:=]?\s*{_NUM}"),
        pressure_units="psi" if re.search(r"\bpsi\b", t, re.I) else None,
        outlets=outlets,
    )


# ---------------------------------------------------------------- grounding check
def _numbers_in(text: str) -> set[float]:
    vals = {float(x) for x in re.findall(r"\d+(?:\.\d+)?", text)}
    vals |= {float(x.replace(",", "")) for x in re.findall(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", text)}
    # common fractional sizes written as 4-1/2 or 2-1/2
    for whole, num, den in re.findall(r"(\d+)-(\d)/(\d)", text):
        vals.add(int(whole) + int(num) / int(den))
    return vals


def ungrounded_values(ft: FieldTest, text: str) -> list[str]:
    """Extracted values that do not appear in the source text. Any hit means the model may have invented it."""
    nums = _numbers_in(text)
    up = text.upper()
    bad = []
    for name in ("static_psi", "residual_psi"):
        v = getattr(ft, name)
        if v is not None and v not in nums:
            bad.append(f"{name}={v:g}")
    for i, o in enumerate(ft.outlets, 1):
        for name in ("diameter_in", "pitot_psi", "reported_flow_gpm"):
            v = getattr(o, name)
            if v is not None and v not in nums:
                bad.append(f"outlet {i} {name}={v:g}")
    v = ft.reported_projected_flow_gpm
    if v is not None and v not in nums:
        bad.append(f"reported_projected_flow_gpm={v:g}")
    if ft.residual_hydrant_id and ft.residual_hydrant_id.upper() not in up:
        bad.append(f"residual_hydrant_id={ft.residual_hydrant_id}")
    return bad
