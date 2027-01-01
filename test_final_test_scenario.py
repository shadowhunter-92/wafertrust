import dataclasses
import unittest

from final_test_scenario import (
    SAFE_DEFAULT,
    approve,
    compare_sites,
    invented_snapshot,
    owner_for,
    record_outcome,
    resolve_views,
)


class FinalTestScenarioTests(unittest.TestCase):
    def test_drifting_site_is_found_by_site_comparison(self):
        proposal = compare_sites(invented_snapshot())
        self.assertEqual(proposal.drifting_sites, [3])
        self.assertFalse(proposal.executes)
        self.assertEqual(proposal.safe_default, SAFE_DEFAULT)

    def test_decision_ownership_by_type(self):
        self.assertEqual(owner_for("lot_disposition"), "quality")
        self.assertEqual(owner_for("cleaning"), "equipment")
        self.assertEqual(owner_for("program_change"), "test")
        with self.assertRaises(ValueError):
            owner_for("unknown")

    def test_views_differ_defaults_to_safe_hold(self):
        result = resolve_views(
            "cleaning",
            {"quality": "release", "equipment": "clean first", "test": "release"},
        )
        self.assertEqual(result["status"], "views_differ")
        self.assertEqual(result["owner_role"], "equipment")
        self.assertEqual(result["action"], SAFE_DEFAULT)

    def test_approval_expires_when_snapshot_changes_and_is_single_use(self):
        snapshot = invented_snapshot()
        approval = approve(snapshot, "cleaning", "SIMAPPROVER", "evidence reviewed", 42.0)
        self.assertTrue(approval.is_valid_for(snapshot))
        changed = dataclasses.replace(snapshot, kit="SIMKIT2")
        self.assertFalse(approval.is_valid_for(changed))
        self.assertFalse(approval.consume(changed))
        self.assertTrue(approval.consume(snapshot))
        self.assertFalse(approval.consume(snapshot))

    def test_outcome_record_keeps_root_cause_feedback(self):
        snapshot = invented_snapshot()
        approval = approve(snapshot, "cross_setup_check", "SIMAPPROVER", "separate program from hardware", 35.0)
        record = record_outcome(
            snapshot,
            approval,
            proposal_was_right=True,
            evidence_was_enough=False,
            outcome="weak result followed original socket path",
            root_cause="socket contact wear",
            change_before_pilot="add board relay history to snapshot",
        )
        self.assertEqual(record.snapshot_digest, snapshot.digest())
        self.assertEqual(record.root_cause, "socket contact wear")
        self.assertEqual(record.approval["owner_role"], "test")


if __name__ == "__main__":
    unittest.main()
