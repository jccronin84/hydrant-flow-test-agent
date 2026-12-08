"""Python calculations must match the published JavaScript calculator.

Reference values were produced by running src/lib/hydrantFlowFormulas.js from
jccronin84/hydrant-flow-test-calculator with Node on the same inputs.
"""

import pytest

from hydrant_agent import calcs

# (diameter_in, pitot_psi, coefficient, static_psi, residual_psi, js_outlet_q, js_projected_q, js_rating)
JS_REFERENCE = [
    (2.5, 12, 0.9, 82, 68, 581.2546003850206, 1298.2214371509224, 20),
    (4.5, 20, 0.9, 65, 52, 2431.284538173443, 4753.80250737282, 20),
    (2.5, 9, 0.8, 35, 22, 447.45000000000005, 525.3583610993945, 17.5),
    (2.5, 30, 0.7, 110, 104, 714.8121702040856, 3085.185048239682, 20),
]


@pytest.mark.parametrize("d,p,c,s,r,q_js,proj_js,rating_js", JS_REFERENCE)
def test_matches_js_calculator(d, p, c, s, r, q_js, proj_js, rating_js):
    q = calcs.outlet_flow_gpm(p, d, c)
    assert q == pytest.approx(q_js, rel=1e-12)
    assert calcs.rating_pressure_psi(s) == rating_js
    proj = calcs.projected_flow_gpm(q, s, r, calcs.rating_pressure_psi(s))
    assert proj == pytest.approx(proj_js, rel=1e-12)


def test_total_flow_sums_outlets():
    assert calcs.total_flow_gpm([500.0, 600.0, 0.0]) == 1100.0


def test_invalid_tests_return_zero():
    assert calcs.outlet_flow_gpm(0, 2.5) == 0.0
    assert calcs.projected_flow_gpm(1000, 60, 60, 20) == 0.0   # no drop
    assert calcs.projected_flow_gpm(1000, 60, 65, 20) == 0.0   # residual above static
    assert calcs.projected_flow_gpm(0, 60, 50, 20) == 0.0      # no flow


def test_compute_test_two_outlets():
    res = calcs.compute_test(80, 60, [calcs.OutletInput(2.5, 16), calcs.OutletInput(2.5, 14)])
    assert res.total_flow_gpm == pytest.approx(sum(res.outlet_flows_gpm))
    assert res.pressure_drop_psi == 20
    assert res.pressure_drop_pct == pytest.approx(25.0)
    assert res.rating_psi == 20
    assert res.flow_at_rating_gpm > res.total_flow_gpm


def test_curve_starts_at_static_with_zero_flow_and_passes_test_point():
    q = 1000.0
    pts = calcs.flow_pressure_curve(q, 80, 60)
    assert pts[0] == {"residual_psi": 80, "flow_gpm": 0.0}
    test_pt = next(p for p in pts if p["residual_psi"] == 60)
    assert test_pt["flow_gpm"] == pytest.approx(q)


def test_change_from_prior():
    ch = calcs.change_from_prior(
        {"static_psi": 70, "flow_at_rating_gpm": 1800},
        {"static_psi": 82, "flow_at_rating_gpm": 2000, "test_date": "2025-04-10"},
    )
    assert ch["static_change_psi"] == -12
    assert ch["flow_at_rating_change_pct"] == pytest.approx(-10.0)


def test_reported_flow_used_when_pitot_or_size_missing():
    res = calcs.compute_test(46, 36, [calcs.OutletInput(None, 20, 0.9, reported_flow_gpm=750)])
    assert res.outlet_flow_basis == ["reported"] and res.total_flow_gpm == 750
    assert res.flow_at_rating_gpm == pytest.approx(750 * (26 / 10) ** 0.54)


def test_computed_flow_preferred_when_both_given():
    res = calcs.compute_test(46, 36, [calcs.OutletInput(2.5, 20, 0.9, reported_flow_gpm=750)])
    assert res.outlet_flow_basis == ["computed"]
    assert calcs.pct_difference(res.outlet_flows_gpm[0], 750) == pytest.approx(0.05, abs=0.01)


def test_nfpa291_rounding():
    assert calcs.round_nfpa291(2243.0) == 2200      # 1,000 gpm or more: nearest 100
    assert calcs.round_nfpa291(1257.1) == 1300
    assert calcs.round_nfpa291(980.0) == 1000       # below 1,000: nearest 50
    assert calcs.round_nfpa291(912.0) == 900
    assert calcs.compute_test(46, 36, [calcs.OutletInput(2.5, 20, 0.9)]).flow_at_rating_rounded_gpm == 1300
