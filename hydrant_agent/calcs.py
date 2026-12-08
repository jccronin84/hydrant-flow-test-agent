"""Deterministic hydrant flow test calculations.

This module is the ONLY place in the project where numbers that reach a
deliverable are produced. The language model never computes a quantity.

Ported from the author's published calculator
(jccronin84/hydrant-flow-test-calculator, src/lib/hydrantFlowFormulas.js)
and unit-tested against values from that implementation.

Units: pressures in psi, diameters in inches, flows in US gpm.
Clause IDs refer to registry/clauses.yaml.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, asdict

# Registry-backed constants (see registry/clauses.yaml)
OUTLET_FLOW_CONSTANT = 29.83          # M17-PITOT-FLOW
PROJECTION_EXPONENT = 0.54            # NFPA291-PROJECTION
RATING_RESIDUAL_PSI = 20.0            # NFPA291-RATING-PRESSURE
LOW_STATIC_THRESHOLD_PSI = 40.0       # NFPA291-RATING-PRESSURE (half-static rule, as in the source calculator)
DEFAULT_OUTLET_COEFFICIENT = 0.9      # M17-OUTLET-COEFFICIENT
ALLOWED_COEFFICIENTS = (0.9, 0.8, 0.7)  # M17-OUTLET-COEFFICIENT


def outlet_flow_gpm(pitot_psi: float, diameter_in: float,
                    coefficient: float = DEFAULT_OUTLET_COEFFICIENT) -> float:
    """Flow from one outlet: Q = 29.83 * C * d^2 * sqrt(P). Returns 0 for non-positive inputs."""
    if pitot_psi <= 0 or diameter_in <= 0:
        return 0.0
    return OUTLET_FLOW_CONSTANT * coefficient * diameter_in ** 2 * math.sqrt(pitot_psi)


def total_flow_gpm(outlet_flows: list[float]) -> float:
    """Total test flow = sum of all flowing outlets."""
    return float(sum(q for q in outlet_flows if q and q > 0))


def rating_pressure_psi(static_psi: float) -> float:
    """Residual pressure at which available flow is reported.

    20 psi, or half of static when static is below 40 psi (matches the source calculator).
    """
    return static_psi / 2 if static_psi < LOW_STATIC_THRESHOLD_PSI else RATING_RESIDUAL_PSI


def projected_flow_gpm(test_flow_gpm: float, static_psi: float,
                       residual_psi: float, target_residual_psi: float) -> float:
    """NFPA 291 projection: Q_R = Q_F * ((Ps - Pr_target) / (Ps - Pr_test)) ** 0.54.

    Returns 0 when the test is not physically valid (no flow, no drop, or target >= static).
    """
    if test_flow_gpm <= 0:
        return 0.0
    drop_test = static_psi - residual_psi
    drop_target = static_psi - target_residual_psi
    if drop_test <= 0 or drop_target <= 0:
        return 0.0
    return test_flow_gpm * (drop_target / drop_test) ** PROJECTION_EXPONENT


def round_nfpa291(q_gpm: float) -> float:
    """NFPA 291 4.10.2.3: nearest 100 gpm for 1,000 gpm or more, nearest 50 gpm below (registry NFPA291-ROUNDING)."""
    step = 100 if q_gpm >= 1000 else 50
    return float(round(q_gpm / step) * step)


def pressure_drop_psi(static_psi: float, residual_psi: float) -> float:
    return static_psi - residual_psi


def pressure_drop_pct(static_psi: float, residual_psi: float) -> float:
    if static_psi <= 0:
        return 0.0
    return (static_psi - residual_psi) / static_psi * 100.0


def flow_pressure_curve(test_flow_gpm: float, static_psi: float, residual_psi: float,
                        step_psi: float = 2.0) -> list[dict]:
    """Points (residual pressure, projected flow) from static down to 0 psi, for the chart.

    Includes the measured test point and the rating point.
    """
    pressures = set()
    p = static_psi
    while p > 0:
        pressures.add(round(p, 2))
        p -= step_psi
    pressures.update({0.0, round(static_psi, 2), round(residual_psi, 2),
                      round(rating_pressure_psi(static_psi), 2)})
    points = []
    for pr in sorted(pressures, reverse=True):
        q = 0.0 if pr >= static_psi else projected_flow_gpm(test_flow_gpm, static_psi, residual_psi, pr)
        points.append({"residual_psi": pr, "flow_gpm": q})
    return points


@dataclass
class OutletInput:
    diameter_in: float | None
    pitot_psi: float | None
    coefficient: float = DEFAULT_OUTLET_COEFFICIENT
    reported_flow_gpm: float | None = None

    @property
    def computable(self) -> bool:
        return bool(self.diameter_in and self.pitot_psi)


def outlet_flow_and_basis(o: OutletInput) -> tuple[float, str]:
    """Computed flow when pitot and diameter are known; otherwise the tester's reported flow."""
    if o.computable:
        return outlet_flow_gpm(o.pitot_psi, o.diameter_in, o.coefficient), "computed"
    if o.reported_flow_gpm and o.reported_flow_gpm > 0:
        return float(o.reported_flow_gpm), "reported"
    return 0.0, "none"


def pct_difference(a: float, b: float) -> float:
    """Percent difference of a from b."""
    return (a - b) / b * 100.0 if b else 0.0


@dataclass
class TestResult:
    outlet_flows_gpm: list[float]
    outlet_flow_basis: list[str]
    total_flow_gpm: float
    pressure_drop_psi: float
    pressure_drop_pct: float
    rating_psi: float
    flow_at_rating_gpm: float
    flow_at_rating_rounded_gpm: float = 0.0  # NFPA 291 4.10.2.3

    def as_dict(self) -> dict:
        return asdict(self)


def compute_test(static_psi: float, residual_psi: float, outlets: list[OutletInput]) -> TestResult:
    """Full calculation for one flow test. Every number in a report comes from here."""
    fb = [outlet_flow_and_basis(o) for o in outlets]
    flows = [f for f, _ in fb]
    q = total_flow_gpm(flows)
    rating = rating_pressure_psi(static_psi)
    return TestResult(
        outlet_flows_gpm=flows,
        outlet_flow_basis=[b for _, b in fb],
        total_flow_gpm=q,
        pressure_drop_psi=pressure_drop_psi(static_psi, residual_psi),
        pressure_drop_pct=pressure_drop_pct(static_psi, residual_psi),
        rating_psi=rating,
        flow_at_rating_gpm=(qr := projected_flow_gpm(q, static_psi, residual_psi, rating)),
        flow_at_rating_rounded_gpm=round_nfpa291(qr),
    )


def change_from_prior(current: dict, prior: dict) -> dict:
    """Differences between this test and the hydrant's previous approved test."""
    d_static = current["static_psi"] - prior["static_psi"]
    prior_q = prior.get("flow_at_rating_gpm") or 0.0
    d_q = current["flow_at_rating_gpm"] - prior_q
    return {
        "static_change_psi": d_static,
        "flow_at_rating_change_gpm": d_q,
        "flow_at_rating_change_pct": (d_q / prior_q * 100.0) if prior_q > 0 else None,
        "prior_test_date": prior.get("test_date"),
    }
