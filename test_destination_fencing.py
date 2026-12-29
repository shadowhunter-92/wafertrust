import unittest
from destination_fencing import DestinationFenceError, SqliteReferenceDestination


class DestinationFenceTests(unittest.TestCase):
    def setUp(self):
        self.destination = SqliteReferenceDestination()
        self.destination.advance_epoch("sim-equipment-1", 1)

    def tearDown(self):
        self.destination.close()

    def test_accepts_current_epoch_and_deduplicates_same_operation(self):
        args = dict(target_id="sim-equipment-1", epoch=1, operation_id="op-1",
                    command="set_constant", parameters={"ecid": 2001, "value": 340})
        first = self.destination.execute(**args)
        self.assertEqual(first, self.destination.execute(**args))

    def test_rejects_stale_epoch(self):
        self.destination.advance_epoch("sim-equipment-1", 2)
        with self.assertRaises(DestinationFenceError):
            self.destination.execute(target_id="sim-equipment-1", epoch=1,
                                     operation_id="old", command="set_constant",
                                     parameters={"ecid": 2001, "value": 340})

    def test_rejects_operation_id_payload_collision(self):
        args = dict(target_id="sim-equipment-1", epoch=1, operation_id="op-2",
                    command="set_constant", parameters={"ecid": 2001, "value": 340})
        self.destination.execute(**args)
        args["parameters"] = {"ecid": 2001, "value": 410}
        with self.assertRaises(DestinationFenceError):
            self.destination.execute(**args)

    def test_epoch_cannot_be_reused_or_rolled_back(self):
        with self.assertRaises(DestinationFenceError):
            self.destination.advance_epoch("sim-equipment-1", 1)


if __name__ == "__main__":
    unittest.main()
