"""Final test site drift simulator scenario.

Simulator only. Invented data only. This module does not connect to real
equipment, does not execute actions, and makes no production or safety claim.
It shows how an agent proposal can carry an evidence snapshot, a named
decision owner by decision type, a safe default when views differ, approval
expiry when bound state changes, and outcome plus root cause feedback.
"""
from __future__ import annotations

import copy
import hashlib
import json
import statistics
from dataclasses import asdict, dataclass, field
from typing import Any


DECISION_OWNERS = {
    "lot_disposition": "quality",
    "hold_release": "quality",
    "hardware_change": "equipment",
    "cleaning": "equipment",
    "kit_swap": "equipment",
    "program_change": "test",
    "limits_change": "test",
    "cross_setup_check": "test",
}

SAFE_DEFAULT = "hold_for_named_owner_review"


@dataclass(frozen=True)
class SiteObservation:
    site: int
    yield_percent: float
    bin_pattern: str
    contact_resistance_trend: tuple[float, ...]
    socket_touchdowns: int
    lots_since_cleaning: int
    retest_yield_percent: float


@dataclass(frozen=True)
class EvidenceSnapshot:
    lot_id: str
    tester: str
    handler: str
    load_board: str
    kit: str
    rule_version: str
    threshold_version: str
    test_program_version: str
    sites: tuple[SiteObservation, ...]
    temperature_c: float
    humidity_percent: float
    uncertainty: str
    missing_evidence: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return copy.deepcopy(asdict(self))

    def digest(self) -> str:
        payload = json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class Proposal:
    snapshot_digest: str
    drifting_sites: list[int]
    median_yield_percent: float
    options: list[dict[str, str]]
    safe_default: str = SAFE_DEFAULT
    executes: bool = False


@dataclass
class Approval:
    snapshot_digest: str
    decision_type: str
    owner_role: str
    approver: str
    reason: str
    decision_seconds: float
    consumed: bool = False

    def is_valid_for(self, snapshot: EvidenceSnapshot) -> bool:
        return (not self.consumed) and self.snapshot_digest == snapshot.digest()

    def consume(self, snapshot: EvidenceSnapshot) -> bool:
        if not self.is_valid_for(snapshot):
            return False
        self.consumed = True
        return True


@dataclass
class OutcomeRecord:
    snapshot_digest: str
    proposal_was_right: bool
    evidence_was_enough: bool
    outcome: str
    root_cause: str
    change_before_pilot: str
    approval: dict[str, Any] = field(default_factory=dict)


def invented_snapshot() -> EvidenceSnapshot:
    """Return one invented multi site final test snapshot."""
    return EvidenceSnapshot(
        lot_id="SIMLOT001",
        tester="SIMTESTER1",
        handler="SIMHANDLER1",
        load_board="SIMBOARD1",
        kit="SIMKIT1",
        rule_version="rule1",
        threshold_version="threshold1",
        test_program_version="program1",
        sites=(
            SiteObservation(1, 96.1, "bin9rare", (0.20, 0.21, 0.20), 42000, 6, 96.0),
            SiteObservation(2, 95.8, "bin9rare", (0.21, 0.20, 0.22), 43000, 6, 95.9),
            SiteObservation(3, 88.4, "bin9repeat", (0.24, 0.31, 0.39), 118000, 31, 88.9),
            SiteObservation(4, 96.3, "bin9rare", (0.19, 0.20, 0.21), 41000, 5, 96.2),
        ),
        temperature_c=24.5,
        humidity_percent=41.0,
        uncertainty="Hardware cause is likely but not proven. Cross setup check can separate program from hardware.",
        missing_evidence=("recent board relay history",),
    )


def compare_sites(snapshot: EvidenceSnapshot, drop_points: float = 3.0) -> Proposal:
    yields = [site.yield_percent for site in snapshot.sites]
    median_yield = statistics.median(yields)
    drifting = [
        site.site
        for site in snapshot.sites
        if median_yield - site.yield_percent >= drop_points
    ]
    options: list[dict[str, str]] = []
    if drifting:
        options = [
            {"decision_type": "lot_disposition", "owner_role": DECISION_OWNERS["lot_disposition"], "action": "hold lot for quality review"},
            {"decision_type": "cleaning", "owner_role": DECISION_OWNERS["cleaning"], "action": "inspect and clean weak site socket path"},
            {"decision_type": "kit_swap", "owner_role": DECISION_OWNERS["kit_swap"], "action": "swap kit only with equipment owner approval"},
            {"decision_type": "program_change", "owner_role": DECISION_OWNERS["program_change"], "action": "review program and limits with test owner"},
            {"decision_type": "cross_setup_check", "owner_role": DECISION_OWNERS["cross_setup_check"], "action": "move simulated lot to a different setup and compare site number"},
        ]
    return Proposal(
        snapshot_digest=snapshot.digest(),
        drifting_sites=drifting,
        median_yield_percent=median_yield,
        options=options,
    )


def owner_for(decision_type: str) -> str:
    try:
        return DECISION_OWNERS[decision_type]
    except KeyError as exc:
        raise ValueError("unknown decision type") from exc


def approve(
    snapshot: EvidenceSnapshot,
    decision_type: str,
    approver: str,
    reason: str,
    decision_seconds: float,
) -> Approval:
    return Approval(
        snapshot_digest=snapshot.digest(),
        decision_type=decision_type,
        owner_role=owner_for(decision_type),
        approver=approver,
        reason=reason,
        decision_seconds=decision_seconds,
    )


def resolve_views(decision_type: str, views: dict[str, str]) -> dict[str, str]:
    """Return the safe default until the named owner decides.

    The agent never picks the owner. Ownership comes from the fixed map.
    """
    owner = owner_for(decision_type)
    unique_views = set(views.values())
    if len(unique_views) <= 1:
        return {"status": "aligned", "owner_role": owner, "action": next(iter(unique_views), SAFE_DEFAULT)}
    return {"status": "views_differ", "owner_role": owner, "action": SAFE_DEFAULT}


def record_outcome(
    snapshot: EvidenceSnapshot,
    approval: Approval,
    proposal_was_right: bool,
    evidence_was_enough: bool,
    outcome: str,
    root_cause: str,
    change_before_pilot: str,
) -> OutcomeRecord:
    return OutcomeRecord(
        snapshot_digest=snapshot.digest(),
        proposal_was_right=proposal_was_right,
        evidence_was_enough=evidence_was_enough,
        outcome=outcome,
        root_cause=root_cause,
        change_before_pilot=change_before_pilot,
        approval=asdict(approval),
    )
