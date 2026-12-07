"""Generate all synthetic data for the project (no real utility data is used).

Creates:
  data/gis/hydrants.geojson         GIS hydrant layer export (read-only system of record)
  data/cmms/work_orders.csv         CMMS work-order export (read-only system of record)
  data/seed/approved_history.csv    prior approved tests (official log history)
  data/inbox/*                      field test submissions: emails, PDF forms, CSV crew export
  eval/cases.yaml                   answer key for every submitted test

Fictional utility: Pinecrest Water Utility. Coordinates are synthetic.
Run:  python scripts/generate_synthetic.py
Deterministic: same output every run (fixed seed).
"""

from __future__ import annotations

import csv
import json
import random
from pathlib import Path

import yaml
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
rng = random.Random(580)

# ---------------------------------------------------------------- GIS layer
ZONES = ["Zone 1 (Low)", "Zone 2 (Mid)", "Zone 3 (High)"]
STREETS = ["Aspen Dr", "Birch St", "Cedar Ave", "Elm Ct", "Juniper Way", "Lodgepole Ln",
           "Mesa Rd", "Ridge Pkwy", "Spruce St", "Willow Ave"]


def build_gis() -> list[dict]:
    hydrants = []
    for i in range(1, 41):
        hid = f"HYD-{1000 + i}"
        main = rng.choice([6, 8, 8, 8, 12, 12])
        if i in (12, 31):
            main = 16
        if i in (17, 18):  # new development main from the hold-out scenario (30-in transmission main)
            main = 30
        if i == 36:
            main = 24
        hydrants.append({
            "hydrant_id": hid,
            "legacy_id": f"H-{i}",
            "lat": round(40.55 + rng.uniform(-0.03, 0.03), 6),
            "lon": round(-105.07 + rng.uniform(-0.04, 0.04), 6),
            "address": f"{rng.randint(100, 4900)} {rng.choice(STREETS)}",
            "main_diameter_in": main,
            "pressure_zone": rng.choice(ZONES),
            "status": "In service",
            "owner": "Pinecrest Water Utility",
        })
    # Legacy numbering collision: two hydrants both carry old ID "H-27"
    hydrants[26]["legacy_id"] = "H-27"
    hydrants[38]["legacy_id"] = "H-27"
    return hydrants


def write_gis(hydrants: list[dict]) -> None:
    fc = {"type": "FeatureCollection", "name": "pinecrest_hydrants",
          "crs_note": "WGS84 lat/lon, synthetic",
          "features": [{"type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [h["lon"], h["lat"]]},
                        "properties": {k: v for k, v in h.items() if k not in ("lat", "lon")}}
                       for h in hydrants]}
    out = DATA / "gis" / "hydrants.geojson"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(fc, indent=1))


# ---------------------------------------------------------------- test records (truth)
# outcome: "ok", or lists of flags / escalations the agent must raise.
TESTS = [
    # id, file, residual, flow hydrants, date, time, org, static, residual_psi, outlets[(d, pitot, c)], expect
    dict(case="email_01", file="email_01_fire_dept.txt", residual_hydrant="HYD-1003", flow_hydrants=["HYD-1004"],
         date="2026-04-14", time="09:20", org="Pinecrest Fire Rescue", static=78, residual=61,
         outlets=[(2.5, 14, 0.9), (2.5, 12, 0.9)], escalate=[], flags=[]),
    dict(case="email_02", file="email_02_contractor.txt", residual_hydrant="HYD-1008", flow_hydrants=["HYD-1009"],
         date="2026-05-02", time="13:05", org="Front Range Fire Protection LLC", static=92, residual=70,
         outlets=[(4.5, 18, 0.9)], escalate=[], flags=[]),
    dict(case="email_03", file="email_03_crew_informal.txt", residual_hydrant="HYD-1015", flow_hydrants=["HYD-1016"],
         date="2026-04-22", time="07:45", org="Pinecrest Water Utility, Distribution Crew B", static=66, residual=50,
         outlets=[(2.5, 12, 0.9)], escalate=[], flags=[]),
    dict(case="email_04", file="email_04_missing_residual.txt", residual_hydrant="HYD-1020", flow_hydrants=["HYD-1021"],
         date="2026-05-11", time="10:30", org="Pinecrest Fire Rescue", static=71, residual=None,
         outlets=[(2.5, 15, 0.9)], escalate=["ESC_MISSING_FIELD"], flags=[]),
    dict(case="email_05", file="email_05_residual_typo.txt", residual_hydrant="HYD-1022", flow_hydrants=["HYD-1023"],
         date="2026-05-12", time="11:10", org="Front Range Fire Protection LLC", static=64, residual=68,
         outlets=[(2.5, 13, 0.9)], escalate=["ESC_RESIDUAL_GE_STATIC"], flags=[]),
    dict(case="email_06", file="email_06_unknown_hydrant.txt", residual_hydrant="HYD-1999", flow_hydrants=["HYD-1998"],
         date="2026-05-19", time="08:50", org="Summit Engineering Group", static=80, residual=62,
         outlets=[(2.5, 16, 0.9)], escalate=["ESC_UNKNOWN_HYDRANT"], flags=[]),
    dict(case="email_07", file="email_07_legacy_id.txt", residual_hydrant="H-27", flow_hydrants=["H-28"],
         date="2026-05-20", time="09:15", org="Pinecrest Fire Rescue", static=75, residual=58,
         outlets=[(2.5, 14, 0.9)], escalate=["ESC_AMBIGUOUS_HYDRANT"], flags=[]),
    dict(case="email_08", file="email_08_units_unclear.txt", residual_hydrant="HYD-1030", flow_hydrants=["HYD-1029"],
         date="2026-06-03", time="14:00", org="Summit Engineering Group", static=520, residual=410,
         outlets=[(2.5, 95, 0.9)], escalate=["ESC_UNITS"], flags=[]),
    dict(case="pdf_01", file="pdf_01_contractor_form.pdf", residual_hydrant="HYD-1005", flow_hydrants=["HYD-1006", "HYD-1007"],
         date="2026-06-09", time="10:00", org="Front Range Fire Protection LLC", static=84, residual=59,
         outlets=[(2.5, 15, 0.9), (2.5, 14, 0.8)], escalate=[], flags=[]),
    dict(case="pdf_02", file="pdf_02_small_drop.pdf", residual_hydrant="HYD-1010", flow_hydrants=["HYD-1011"],
         date="2026-06-10", time="09:30", org="Front Range Fire Protection LLC", static=88, residual=82,
         outlets=[(2.5, 22, 0.9)], escalate=[], flags=["FLAG_LOW_DROP", "FLAG_LARGE_MAIN"]),
    dict(case="pdf_03", file="pdf_03_large_main.pdf", residual_hydrant="HYD-1012", flow_hydrants=["HYD-1013"],
         date="2026-06-16", time="13:40", org="Summit Engineering Group", static=96, residual=92,
         outlets=[(2.5, 30, 0.9)], escalate=[], flags=["FLAG_LOW_DROP", "FLAG_LARGE_MAIN"]),
    dict(case="pdf_04", file="pdf_04_static_change.pdf", residual_hydrant="HYD-1001", flow_hydrants=["HYD-1002"],
         date="2026-06-23", time="10:20", org="Pinecrest Water Utility, Engineering", static=68, residual=52,
         outlets=[(2.5, 13, 0.9)], escalate=[], flags=["FLAG_STATIC_CHANGE"]),
    dict(case="csv_01_a", file="csv_01_spring_flushing.csv", residual_hydrant="HYD-1024", flow_hydrants=["HYD-1025"],
         date="2026-04-07", time="08:10", org="Pinecrest Water Utility, Flushing Crew A", static=74, residual=57,
         outlets=[(2.5, 14, 0.9)], escalate=[], flags=[]),
    dict(case="csv_01_b", file="csv_01_spring_flushing.csv", residual_hydrant="HYD-1033", flow_hydrants=["HYD-1034"],
         date="2026-04-07", time="09:05", org="Pinecrest Water Utility, Flushing Crew A", static=81, residual=63,
         outlets=[(2.5, 15, 0.9)], escalate=[], flags=[]),
    dict(case="csv_01_c", file="csv_01_spring_flushing.csv", residual_hydrant="HYD-1036", flow_hydrants=["HYD-1037"],
         date="2026-04-07", time="10:15", org="Pinecrest Water Utility, Flushing Crew A", static=90, residual=82,
         outlets=[(2.5, 20, 0.9)], escalate=[], flags=["FLAG_LOW_DROP", "FLAG_LARGE_MAIN"]),
]

# Prior approved tests: give history to several hydrants (HYD-1001 history drives the static-change flag)
HISTORY = [
    dict(residual_hydrant="HYD-1001", flow_hydrants=["HYD-1002"], date="2025-04-15", org="Pinecrest Water Utility, Flushing Crew A",
         static=84, residual=66, outlets=[(2.5, 14, 0.9)]),
    dict(residual_hydrant="HYD-1001", flow_hydrants=["HYD-1002"], date="2024-04-18", org="Pinecrest Water Utility, Flushing Crew A",
         static=83, residual=65, outlets=[(2.5, 14, 0.9)]),
    dict(residual_hydrant="HYD-1003", flow_hydrants=["HYD-1004"], date="2025-04-16", org="Pinecrest Water Utility, Flushing Crew A",
         static=80, residual=62, outlets=[(2.5, 14, 0.9), (2.5, 12, 0.9)]),
    dict(residual_hydrant="HYD-1024", flow_hydrants=["HYD-1025"], date="2025-04-09", org="Pinecrest Water Utility, Flushing Crew A",
         static=75, residual=58, outlets=[(2.5, 14, 0.9)]),
    dict(residual_hydrant="HYD-1024", flow_hydrants=["HYD-1025"], date="2024-04-11", org="Pinecrest Water Utility, Flushing Crew A",
         static=76, residual=60, outlets=[(2.5, 13, 0.9)]),
    dict(residual_hydrant="HYD-1033", flow_hydrants=["HYD-1034"], date="2025-04-09", org="Pinecrest Water Utility, Flushing Crew A",
         static=79, residual=61, outlets=[(2.5, 15, 0.9)]),
]


def outlets_text(outlets, style="list") -> str:
    lines = []
    for i, (d, p, c) in enumerate(outlets, 1):
        shape = {0.9: "smooth/rounded", 0.8: "square/sharp", 0.7: "square/projecting"}[c]
        lines.append(f"  Outlet {i}: {d} in. nozzle, pitot {p} psi, coefficient {c} ({shape})")
    return "\n".join(lines)


# ---------------------------------------------------------------- emails
def email_text(t: dict) -> str:
    c = t["case"]
    hdr = lambda frm, subj: (f"From: {frm}\nTo: distribution.engineering@pinecrestwater.example\n"
                             f"Date: {t['date']} {t['time']}\nSubject: {subj}\n\n")
    if c == "email_01":
        return hdr("Lt. Dana Ruiz <druiz@pinecrestfire.example>", f"Flow test results - {t['residual_hydrant']}") + (
            f"Hi engineering team,\n\nHere are the results from this morning's flow test.\n\n"
            f"Test (residual) hydrant: {t['residual_hydrant']}\nFlow hydrant: {t['flow_hydrants'][0]}\n"
            f"Date/time: {t['date']} {t['time']}\n"
            f"Static pressure: {t['static']} psi\nResidual pressure: {t['residual']} psi\n"
            f"Flowing outlets:\n{outlets_text(t['outlets'])}\n\n"
            f"Weather clear, no issues. Let me know if you need anything else.\n\nDana Ruiz\nPinecrest Fire Rescue, Fire Prevention")
    if c == "email_02":
        return hdr("Mark Ellison <mark@frontrangefp.example>", "Hydrant flow test - 2210 Ridge Pkwy development") + (
            f"Good afternoon,\n\nPer the developer's request we completed a flow test for the Ridge Pkwy project.\n"
            f"Residual gauge was on {t['residual_hydrant']}; we flowed the 4-1/2\" pumper nozzle on {t['flow_hydrants'][0]}.\n\n"
            f"Static: {t['static']} PSI\nResidual: {t['residual']} PSI\nPitot reading: {t['outlets'][0][1]} PSI on a 4.5\" outlet "
            f"(rounded, C = 0.9)\nTest date {t['date']} at {t['time']}.\n\n"
            f"Mark Ellison, NICET III\nFront Range Fire Protection LLC")
    if c == "email_03":
        return hdr("Crew B <crewb@pinecrestwater.example>", "flow test 1015") + (
            f"jon - did the flow test on {t['residual_hydrant']} this am ({t['date']}, about {t['time']}). "
            f"static was {t['static']}, dropped to {t['residual']} once we opened up {t['flow_hydrants'][0]}. "
            f"one 2.5 port, pitot hit {t['outlets'][0][1]}. standard rounded outlet. all psi. thx")
    if c == "email_04":
        return hdr("Lt. Dana Ruiz <druiz@pinecrestfire.example>", f"Flow test {t['residual_hydrant']}") + (
            f"Hi team,\n\nTest on {t['residual_hydrant']} (flowed {t['flow_hydrants'][0]}) on {t['date']} at {t['time']}.\n"
            f"Static pressure {t['static']} psi. Flowed one 2.5 in. outlet, pitot {t['outlets'][0][1]} psi, rounded outlet.\n"
            f"Our residual gauge cap was leaking so I didn't get a good residual reading - will try to redo next week.\n\nDana")
    if c == "email_05":
        return hdr("Mark Ellison <mark@frontrangefp.example>", f"Flow test results {t['residual_hydrant']}") + (
            f"Results:\nResidual hydrant {t['residual_hydrant']}, flow hydrant {t['flow_hydrants'][0]}\n"
            f"Date: {t['date']} {t['time']}\nStatic {t['static']} psi\nResidual {t['residual']} psi\n"
            f"{outlets_text(t['outlets'])}\n\nMark")
    if c == "email_06":
        return hdr("Priya Nair, P.E. <pnair@summiteng.example>", "Fire flow test for Mesa Rd subdivision") + (
            f"Hello,\n\nAttached below are our flow test results for the Mesa Rd subdivision submittal.\n\n"
            f"Test hydrant: {t['residual_hydrant']} (new hydrant near lot 14)\nFlow hydrant: {t['flow_hydrants'][0]}\n"
            f"Tested {t['date']} at {t['time']}\nStatic = {t['static']} psi, Residual = {t['residual']} psi\n"
            f"{outlets_text(t['outlets'])}\n\nRegards,\nPriya Nair, P.E.\nSummit Engineering Group")
    if c == "email_07":
        return hdr("Lt. Dana Ruiz <druiz@pinecrestfire.example>", "Flow test - old hydrant tag H-27") + (
            f"Hi,\n\nWe tested at the hydrant tagged {t['residual_hydrant']} (old tag, couldn't find a new ID plate) "
            f"and flowed {t['flow_hydrants'][0]}.\n{t['date']} {t['time']}\nStatic {t['static']} psi / residual {t['residual']} psi\n"
            f"{outlets_text(t['outlets'])}\n\nDana")
    if c == "email_08":
        return hdr("Priya Nair, P.E. <pnair@summiteng.example>", f"Flow test {t['residual_hydrant']}") + (
            f"Hello,\n\nTest hydrant {t['residual_hydrant']}, flowed {t['flow_hydrants'][0]}, {t['date']} {t['time']}.\n"
            f"Static {t['static']}, residual {t['residual']}, pitot {t['outlets'][0][1]} on a 2.5 in. rounded outlet.\n"
            f"(Readings from our new digital gauge.)\n\nPriya")
    raise ValueError(c)


# ---------------------------------------------------------------- PDF forms
def write_pdf(t: dict, path: Path) -> None:
    cv = canvas.Canvas(str(path), pagesize=letter)
    w, h = letter
    y = h - 60
    cv.setFont("Helvetica-Bold", 14)
    cv.drawString(50, y, "HYDRANT FLOW TEST REPORT")
    cv.setFont("Helvetica", 9)
    cv.drawString(50, y - 14, f"{t['org']}  |  Field Form FT-2 (synthetic)")
    y -= 50
    rows = [
        ("Date of test", t["date"]), ("Time", t["time"]), ("Tested by", t["org"]),
        ("Residual (test) hydrant ID", t["residual_hydrant"]),
        ("Flow hydrant ID(s)", ", ".join(t["flow_hydrants"])),
        ("Static pressure (psi)", str(t["static"])), ("Residual pressure (psi)", str(t["residual"])),
    ]
    cv.setFont("Helvetica", 11)
    for k, v in rows:
        cv.drawString(50, y, f"{k}:")
        cv.drawString(260, y, v)
        y -= 20
    y -= 10
    cv.setFont("Helvetica-Bold", 11)
    cv.drawString(50, y, "Flowing outlets")
    y -= 18
    cv.setFont("Helvetica", 11)
    cv.drawString(50, y, "Outlet   Diameter (in)   Pitot (psi)   Coefficient")
    y -= 16
    for i, (d, p, c) in enumerate(t["outlets"], 1):
        cv.drawString(50, y, f"{i:>4}     {d:>8}         {p:>6}        {c}")
        y -= 16
    y -= 16
    cv.setFont("Helvetica-Oblique", 9)
    cv.drawString(50, y, "Remarks: Water clear after 2 min. Tester to retain field notes.")
    cv.showPage()
    cv.save()


# ---------------------------------------------------------------- CSV crew export
def write_csv(rows: list[dict], path: Path) -> None:
    with path.open("w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["WO_NUM", "TEST_DATE", "TEST_TIME", "CREW", "RESID_HYD", "FLOW_HYD", "STATIC_PSI",
                     "RESID_PSI", "OUTLET_DIA_IN", "PITOT_PSI", "OUTLET_COEF", "NOTES"])
        for t in rows:
            d, p, c = t["outlets"][0]
            wr.writerow([t["wo"], t["date"], t["time"], t["org"], t["residual_hydrant"], t["flow_hydrants"][0],
                         t["static"], t["residual"], d, p, c, "spring flushing program"])


# ---------------------------------------------------------------- CMMS
def write_cmms(hydrants: list[dict]) -> None:
    out = DATA / "cmms" / "work_orders.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    wo = 26000
    for t in TESTS:
        if t["residual_hydrant"].startswith("HYD-1") and t["residual_hydrant"] != "HYD-1999":
            wo += 1
            t["wo"] = f"WO-{wo}"
            rows.append([t["wo"], t["residual_hydrant"], "FLOW TEST", t["org"], t["date"], "Completed"])
    for h in hydrants[::3]:
        wo += 1
        rows.append([f"WO-{wo}", h["hydrant_id"], "FLUSHING", "Pinecrest Water Utility, Flushing Crew A",
                     "2026-04-0" + str(rng.randint(6, 9)), "Completed"])
    with out.open("w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["WO_NUMBER", "ASSET_ID", "ACTIVITY", "ASSIGNED_TO", "WORK_DATE", "STATUS"])
        wr.writerows(rows)


def main() -> None:
    hydrants = build_gis()
    write_gis(hydrants)
    write_cmms(hydrants)

    inbox = DATA / "inbox"
    inbox.mkdir(parents=True, exist_ok=True)
    for t in TESTS:
        if t["case"].startswith("email"):
            (inbox / t["file"]).write_text(email_text(t))
        elif t["case"].startswith("pdf"):
            write_pdf(t, inbox / t["file"])
    write_csv([t for t in TESTS if t["case"].startswith("csv_01")], inbox / "csv_01_spring_flushing.csv")

    seed = DATA / "seed" / "approved_history.csv"
    seed.parent.mkdir(parents=True, exist_ok=True)
    with seed.open("w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["residual_hydrant", "flow_hydrants", "test_date", "tester_org", "static_psi", "residual_psi", "outlets_json"])
        for hst in HISTORY:
            wr.writerow([hst["residual_hydrant"], ";".join(hst["flow_hydrants"]), hst["date"], hst["org"],
                         hst["static"], hst["residual"], json.dumps([list(o) for o in hst["outlets"]])])

    key = {"cases": [{
        "case": t["case"], "file": t["file"],
        "expected": {
            "residual_hydrant_id": t["residual_hydrant"], "flow_hydrant_ids": t["flow_hydrants"],
            "test_date": t["date"], "static_psi": t["static"], "residual_psi": t["residual"],
            "outlets": [{"diameter_in": d, "pitot_psi": p, "coefficient": c} for d, p, c in t["outlets"]],
        },
        "expected_escalations": t["escalate"], "expected_flags": t["flags"],
    } for t in TESTS]}
    (ROOT / "eval").mkdir(exist_ok=True)
    (ROOT / "eval" / "cases.yaml").write_text(yaml.safe_dump(key, sort_keys=False))
    print(f"GIS hydrants: {len(hydrants)} | inbox files: {len(list(inbox.iterdir()))} | eval cases: {len(TESTS)}")


if __name__ == "__main__":
    main()
