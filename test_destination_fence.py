from __future__ import annotations

import unittest

from destination_fence import FencedDestination, OperationConflict, StaleFence


class DestinationFenceTests(unittest.TestCase):
    def setUp(self):
        self.dest = FencedDestination()
        self.dest.advance_epoch("fab-a/tool-7", 1)
        self.effects = 0

    def tearDown(self):
        self.dest.close()

    def effect(self, conn):
        self.effects += 1
        conn.execute("CREATE TABLE IF NOT EXISTS simulated_effects (id TEXT PRIMARY KEY, command TEXT)")
        conn.execute("INSERT INTO simulated_effects VALUES (?,?)", ("op-1", "setpoint=350"))
        return {"accepted": True, "operation_id": "op-1"}

    def test_current_epoch_commits_effect_and_receipt_once(self):
        first = self.dest.execute(target="fab-a/tool-7", epoch=1, operation_id="op-1",
                                  command={"setpoint": 350}, effect=self.effect)
        second = self.dest.execute(target="fab-a/tool-7", epoch=1, operation_id="op-1",
                                   command={"setpoint": 350}, effect=self.effect)
        self.assertEqual(first, second)
        self.assertEqual(self.effects, 1)

    def test_stale_epoch_rejected_after_leadership_change(self):
        self.dest.advance_epoch("fab-a/tool-7", 2)
        with self.assertRaises(StaleFence):
            self.dest.execute(target="fab-a/tool-7", epoch=1, operation_id="op-old",
                              command={"setpoint": 350}, effect=self.effect)
        self.assertEqual(self.effects, 0)

    def test_same_operation_different_command_rejected(self):
        self.dest.execute(target="fab-a/tool-7", epoch=1, operation_id="op-1",
                          command={"setpoint": 350}, effect=self.effect)
        with self.assertRaises(OperationConflict):
            self.dest.execute(target="fab-a/tool-7", epoch=1, operation_id="op-1",
                              command={"setpoint": 420}, effect=self.effect)
        self.assertEqual(self.effects, 1)

    def test_epoch_cannot_be_rolled_back_or_reused(self):
        self.dest.advance_epoch("fab-a/tool-7", 2)
        with self.assertRaises(StaleFence):
            self.dest.advance_epoch("fab-a/tool-7", 2)
        with self.assertRaises(StaleFence):
            self.dest.advance_epoch("fab-a/tool-7", 1)


if __name__ == "__main__":
    unittest.main()
