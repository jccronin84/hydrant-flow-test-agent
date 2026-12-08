"""Escalation and review rules. Each finding cites a clause from the registry.

Two levels that stop or mark the work (criterion 6):
  escalate  -> "needs a person": no result is computed and nothing can be approved.
  flag      -> the result is computed but marked for engineer review.
Plus `info` findings that explain what was applied.

All numbers in messages are formatted here from values computed in calcs.py.
"""

from __future__ import annotations

from . import calcs, registry
from .schema import FieldTest

# Plausible ranges for readings stated in psi. Outside these, the units are probably not psi.
MAX_PLAUSIBLE_STATIC_PSI = 200
MAX_PLAUSIBLE_PITOT_PSI = 150


def _f(code: str, level: str, clause_ids, message: str) -> dict:
    """A finding. clause_ids: one ID or a list (primary first). Utility rules and pinned standards only
    are shown with quotes; see registry.pinned_quotes()."""
    ids = [clause_ids] if isinstance(clause_ids, str) else list(clause_ids)
    return {"code": code, "level": level, "clause_id": ids[0], "clause_ids": ids,
            "citation": registry.cite_all(ids), "quotes": registry.pinned_quotes(ids), "message": message}


def pre_calc_checks(ft: FieldTest, gis_result: dict) -> list[dict]:
    """Checks that must pass before any number is computed."""
    out = []
    status = gis_result.get("status")
    if not ft.residual_hydrant_id:
        out.append(_f("ESC_MISSING_FIELD", "escalate", ["UTIL-REQUIRED-FIELDS", "M17-RECORD-READINGS", "M32-RECORD-TEST"],
                      "The test hydrant (where static and residual pressure were read) is not identified in the submission."))
    elif status == "not_found":
        out.append(_f("ESC_UNKNOWN_HYDRANT", "escalate", ["UTIL-GIS-ID", "M32-RECORD-TEST"],
                      f"Hydrant '{ft.residual_hydrant_id}' is not in the GIS hydrant layer. "
                      "Confirm the ID with the tester or GIS before logging."))
    elif status == "ambiguous":
        out.append(_f("ESC_AMBIGUOUS_HYDRANT", "escalate", ["UTIL-GIS-ID", "M32-RECORD-TEST"],
                      f"'{ft.residual_hydrant_id}' matches {len(gis_result['candidates'])} hydrants in GIS "
                      f"({', '.join(gis_result['candidates'])}). Confirm which hydrant was tested."))

    missing = []
    if ft.static_psi is None:
        missing.append("static pressure")
    if ft.residual_psi is None:
        missing.append("residual pressure")
    computable = [o for o in ft.outlets if o.diameter_in and o.pitot_psi]
    reported_only = [o for o in ft.outlets if not (o.diameter_in and o.pitot_psi) and o.reported_flow_gpm]
    if not computable and not reported_only:
        missing.append("a flow for at least one outlet (pitot pressure and outlet size, or the flow in gpm)")
    if not ft.test_date:
        missing.append("test date")
    if missing:
        out.append(_f("ESC_MISSING_FIELD", "escalate", ["UTIL-REQUIRED-FIELDS", "M17-RECORD-READINGS", "M32-RECORD-TEST"],
                      "Missing required field(s): " + "; ".join(missing) + "."))

    units = (ft.pressure_units or "").strip().lower()
    implausible = ((ft.static_psi or 0) > MAX_PLAUSIBLE_STATIC_PSI or
                   any((o.pitot_psi or 0) > MAX_PLAUSIBLE_PITOT_PSI for o in ft.outlets))
    if (units and units not in ("psi", "psig", "unknown", "none")) or implausible:
        out.append(_f("ESC_UNITS", "escalate", "M17-PITOT-FLOW",
                      f"Pressure readings (static {ft.static_psi}, pitot "
                      f"{', '.join(str(o.pitot_psi) for o in ft.outlets)}) are not plausible as psi"
                      f"{' (stated units: ' + ft.pressure_units + ')' if units and units != 'psi' else ''}. "
                      "Confirm the units with the tester."))

    if reported_only:
        gaps = sorted({g for o in reported_only for g, v in (("pitot pressure", o.pitot_psi),
                                                              ("outlet size", o.diameter_in)) if not v})
        out.append(_f("FLAG_REPORTED_FLOW", "flag", ["UTIL-REPORTED-FLOW", "M32-RECORD-TEST", "M17-PITOT-FLOW"],
                      f"Flow for {len(reported_only)} outlet(s) is taken as reported by the tester "
                      f"({', '.join(f'{o.reported_flow_gpm:,.0f} gpm' for o in reported_only)}); "
                      f"{' and '.join(gaps)} not provided, so the flow cannot be checked in code. "
                      "Common when the flow is read off the gauge face."))

    if ft.static_psi is not None and ft.residual_psi is not None and ft.residual_psi >= ft.static_psi:
        out.append(_f("ESC_RESIDUAL_GE_STATIC", "escalate", "NFPA291-PROJECTION",
                      f"Residual pressure ({ft.residual_psi:g} psi) is not below static ({ft.static_psi:g} psi). "
                      "The projection is undefined; this is likely a recording error."))
    return out


def post_calc_checks(ft: FieldTest, result: calcs.TestResult, hydrant: dict, prior: dict | None) -> list[dict]:
    """Review flags and information, computed after the deterministic calculation."""
    out = []
    min_drop = float(registry.value("M17-MIN-DROP"))
    large_main = float(registry.value("UTIL-LARGE-MAIN"))
    static_tol = float(registry.value("UTIL-STATIC-CHANGE"))

    low_drop = result.pressure_drop_psi < min_drop
    if low_drop:
        out.append(_f("FLAG_LOW_DROP", "flag", "M17-MIN-DROP",
                      f"Pressure drop was {result.pressure_drop_psi:g} psi, below the {min_drop:g} psi minimum for a "
                      "reliable projection. The result is usable with caution; small gauge errors change it a lot."))
    main = hydrant.get("main_diameter_in") if hydrant else None
    if low_drop and main and main >= large_main:
        out.append(_f("FLAG_LARGE_MAIN", "flag", ["UTIL-LARGE-MAIN", "M17-ADD-FLOW-HYDRANT"],
                      f"GIS shows a {main:g}-in main at the test hydrant. On mains this size, future tests should flow "
                      "more than one hydrant to produce a larger pressure drop."))

    if prior:
        ch = calcs.change_from_prior({"static_psi": ft.static_psi, "flow_at_rating_gpm": result.flow_at_rating_gpm},
                                     {"static_psi": prior["static_psi"], "flow_at_rating_gpm": prior["flow_at_rating_gpm"],
                                      "test_date": prior["test_date"]})
        if abs(ch["static_change_psi"]) > static_tol:
            out.append(_f("FLAG_STATIC_CHANGE", "flag", "UTIL-STATIC-CHANGE",
                          f"Static pressure is {ch['static_change_psi']:+g} psi from the last approved test "
                          f"({prior['test_date']}, {prior['static_psi']:g} psi). Check for an operational change, a "
                          "new improvement, or a reading error."))
        pct = ch["flow_at_rating_change_pct"]
        out.append(_f("INFO_HISTORY", "info", ["UTIL-TEST-HISTORY", "NFPA291-ORDINARY-DEMAND", "M32-FIELD-TEST-USE"],
                      f"Compared with the last approved test on {prior['test_date']}: flow at "
                      f"{result.rating_psi:g} psi changed by {ch['flow_at_rating_change_gpm']:+,.0f} gpm"
                      f"{f' ({pct:+.0f}%)' if pct is not None else ''}."))
    else:
        out.append(_f("INFO_HISTORY", "info", ["UTIL-TEST-HISTORY", "NFPA291-ORDINARY-DEMAND", "M32-FIELD-TEST-USE"],
                      "No earlier approved test is on file for this hydrant."))

    tol = float(registry.value("UTIL-FLOW-CROSSCHECK"))
    for i, (o, q, basis) in enumerate(zip(ft.outlets, result.outlet_flows_gpm, result.outlet_flow_basis), 1):
        if basis == "computed" and o.reported_flow_gpm:
            diff = calcs.pct_difference(q, o.reported_flow_gpm)
            if abs(diff) > tol:
                out.append(_f("FLAG_FLOW_MISMATCH", "flag", ["UTIL-FLOW-CROSSCHECK", "M17-FIELD-CALC"],
                              f"Outlet {i}: computed flow {q:,.0f} gpm differs from the reported "
                              f"{o.reported_flow_gpm:,.0f} gpm by {diff:+.1f}% (more than {tol:g}%). Check the "
                              "outlet size, coefficient, or gauge reading."))
            else:
                out.append(_f("INFO_FLOW_CROSSCHECK", "info", ["UTIL-FLOW-CROSSCHECK", "M17-FIELD-CALC"],
                              f"Outlet {i}: computed flow {q:,.0f} gpm agrees with the reported "
                              f"{o.reported_flow_gpm:,.0f} gpm ({diff:+.1f}%)."))

    if ft.reported_projected_flow_gpm:
        at = ft.reported_projected_at_psi or result.rating_psi
        mine = calcs.projected_flow_gpm(result.total_flow_gpm, ft.static_psi, ft.residual_psi, at)
        diff = calcs.pct_difference(mine, ft.reported_projected_flow_gpm)
        if abs(diff) > tol:
            out.append(_f("FLAG_PROJECTION_MISMATCH", "flag", ["UTIL-FLOW-CROSSCHECK", "NFPA291-PROJECTION"],
                          f"The tester's projected flow at {at:g} psi ({ft.reported_projected_flow_gpm:,.0f} gpm) differs "
                          f"from the NFPA 291 projection computed here ({mine:,.0f} gpm) by {diff:+.1f}% (more than "
                          f"{tol:g}%). Check the tester's calculation and the readings."))
        else:
            out.append(_f("INFO_PROJECTION_CROSSCHECK", "info", ["UTIL-FLOW-CROSSCHECK", "NFPA291-PROJECTION"],
                          f"The tester's projected flow at {at:g} psi ({ft.reported_projected_flow_gpm:,.0f} gpm) agrees "
                          f"with the projection computed here ({mine:,.0f} gpm, {diff:+.1f}%)."))

    lo, hi = registry.value("NFPA291-PITOT-RANGE")
    out_of_range = [o.pitot_psi for o in ft.outlets if o.pitot_psi and not (lo <= o.pitot_psi <= hi)]
    if out_of_range:
        out.append(_f("INFO_PITOT_RANGE", "info", "NFPA291-PITOT-RANGE",
                      f"Pitot reading(s) {', '.join(f'{p:g}' for p in out_of_range)} psi are outside the {lo}-{hi} psi "
                      "range NFPA 291 recommends; opening additional outlets helps control the reading."))

    if any(o.coefficient is None and o.diameter_in and o.pitot_psi for o in ft.outlets):
        out.append(_f("INFO_DEFAULT_COEF", "info", "M17-OUTLET-COEFFICIENT",
                      f"Outlet coefficient was not stated for every outlet; {calcs.DEFAULT_OUTLET_COEFFICIENT} "
                      "(smooth, rounded) was used."))
    out.append(_f("INFO_RATING", "info", ["NFPA291-RATING-PRESSURE", "NFPA291-PROJECTION", "NFPA291-ROUNDING", "NFPA291-MIN-RESIDUAL", "M31-FIRE-FLOW-RESIDUAL"],
                  f"Available flow is reported at {result.rating_psi:g} psi residual: "
                  f"{result.flow_at_rating_gpm:,.0f} gpm, reported as {result.flow_at_rating_rounded_gpm:,.0f} gpm "
                  f"(test flow {result.total_flow_gpm:,.0f} gpm at "
                  f"{ft.residual_psi:g} psi)."))
    return out
