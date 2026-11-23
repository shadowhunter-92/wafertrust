"""Tests for the real OPC UA wire path (IEC 62541).

Loopback integration tests (sim in-process via asyncua.sync.Server + a raw sync
Client, then the OpcuaEquipment adapter) on a free TCP port. The endpoint is a
SOFTWARE SIMULATOR running NoSecurity on localhost, not real equipment.
"""
from __future__ import annotations

import os
import socket
import tempfile
import unittest

from asyncua.sync import Client
from asyncua import ua

from opcua_equipment_sim import (OpcuaEquipmentSim, SV_MODEL, EC_MODEL,
                                 SV_NODES, EC_NODES, NAMESPACE_URI, OBJECT_NAME)
from opcua_equipment import OpcuaEquipment, OpcuaError, SUPPORTED_TOOLS
from fab_gateway import FabGovernanceGateway


def free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def endpoint(port: int) -> str:
    return f"opc.tcp://127.0.0.1:{port}/wafertrust/sim/"


class SimLoopback(unittest.TestCase):
    def setUp(self):
        self.port = free_port()
        self.sim = OpcuaEquipmentSim(port=self.port)
        self.sim.start()
        self.assertTrue(self.sim.wait_ready(5.0), "OPC UA server not ready")
        self.client = Client(endpoint(self.port))
        self.client.connect()
        self.idx = self.client.get_namespace_index(NAMESPACE_URI)
        self.obj = self.client.nodes.root.get_child(
            f"0:Objects/{self.idx}:{OBJECT_NAME}")

    def tearDown(self):
        self.client.disconnect()
        self.sim.stop()

    def _read(self, name):
        return self.obj.get_child(f"{self.idx}:{name}").read_value()

    def test_read_status_variable(self):
        self.assertEqual(self._read("ChamberTemp"), SV_MODEL[1002][1])

    def test_read_model_name(self):
        self.assertEqual(self._read("ModelName"), "WaferTrustSim")

    def test_in_range_set_constant_acks_and_changes_state(self):
        ack = self.obj.call_method(f"{self.idx}:SetConstant", 2001, 400.0)
        self.assertEqual(ack, 0)
        self.assertEqual(self.sim.ec[2001], 400.0)
        self.assertEqual(self._read("ChamberTempSetpoint"), 400.0)

    def test_out_of_range_set_constant_rejects_and_keeps_state(self):
        before = self.sim.ec[2001]
        ack = self.obj.call_method(f"{self.idx}:SetConstant", 2001, 500.0)
        self.assertEqual(ack, 1)
        self.assertEqual(self.sim.ec[2001], before)
        self.assertGreater(self.sim.scrapped_wafers, 0)

    def test_unknown_ecid_rejected(self):
        ack = self.obj.call_method(f"{self.idx}:SetConstant", 9999, 300.0)
        self.assertEqual(ack, 1)

    def test_command_online_acks(self):
        ack = self.obj.call_method(f"{self.idx}:ExecuteCommand", "ONLINE")
        self.assertEqual(ack, 0)
        self.assertEqual(self.sim.control_state, "ONLINE")

    def test_command_abort_acks_and_records_damage(self):
        ack = self.obj.call_method(f"{self.idx}:ExecuteCommand", "ABORT")
        self.assertEqual(ack, 0)
        self.assertGreater(self.sim.scrapped_wafers, 0)

    def test_unknown_command_rejected(self):
        ack = self.obj.call_method(f"{self.idx}:ExecuteCommand", "BOGUS")
        self.assertEqual(ack, 1)


class AdapterLoopback(unittest.TestCase):
    def setUp(self):
        self.port = free_port()
        self.sim = OpcuaEquipmentSim(port=self.port)
        self.sim.start()
        self.assertTrue(self.sim.wait_ready(5.0))
        self.eq = OpcuaEquipment(port=self.port)

    def tearDown(self):
        self.eq.close()
        self.sim.stop()

    def test_get_equipment_status(self):
        res = self.eq.dispatch("get_equipment_status", {})
        self.assertEqual(res["communicationState"], "COMMUNICATING")
        self.assertEqual(res["mdlrn"], "WaferTrustSim")
        self.assertEqual(res["softrev"], "1.0")

    def test_get_status_variable(self):
        res = self.eq.dispatch("get_status_variable", {"svid": 1002})
        self.assertEqual(res, {"svid": 1002, "value": 350})

    def test_list_status_variables(self):
        res = self.eq.dispatch("list_status_variables", {})
        self.assertEqual(res["statusVariables"],
                         [{"svid": s, "value": self.sim.sv[s]} for s in sorted(SV_NODES)])

    def test_list_equipment_constants(self):
        res = self.eq.dispatch("list_equipment_constants", {})
        self.assertEqual(res["equipmentConstants"],
                         [{"ecid": e, "value": self.sim.ec[e]} for e in sorted(EC_NODES)])

    def test_set_equipment_constant_in_range(self):
        res = self.eq.dispatch("set_equipment_constant", {"ecid": 2001, "value": 400})
        self.assertEqual(res, {"ok": True, "ecid": 2001, "value": 400.0})
        self.assertEqual(self.sim.ec[2001], 400.0)

    def test_set_equipment_constant_out_of_range(self):
        res = self.eq.dispatch("set_equipment_constant", {"ecid": 2001, "value": 500})
        self.assertFalse(res["ok"])
        self.assertEqual(res["ecid"], 2001)

    def test_execute_command(self):
        res = self.eq.dispatch("execute_command", {"command": "ONLINE"})
        self.assertEqual(res, {"ok": True, "command": "ONLINE"})

    def test_unsupported_tool_raises(self):
        with self.assertRaises(OpcuaError):
            self.eq.dispatch("manage_carrier", {"action": "load", "carrier_id": "C1"})


class AdapterFailClosed(unittest.TestCase):
    def test_connect_failure_raises(self):
        port = free_port()  # nothing listening
        with self.assertRaises(OpcuaError):
            OpcuaEquipment(port=port, connect_timeout=1.0)


class GatewayOverWire(unittest.TestCase):
    def setUp(self):
        self.port = free_port()
        self.sim = OpcuaEquipmentSim(port=self.port)
        self.sim.start()
        self.assertTrue(self.sim.wait_ready(5.0))
        self.eq = OpcuaEquipment(port=self.port)
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "gw.sqlite3")
        self.gw = FabGovernanceGateway(self.eq, db_path=self.db)

    def tearDown(self):
        self.eq.close()
        self.sim.stop()
        store = self.gw.gw.identities.store
        close = getattr(store, "close", None)
        if close:
            close()
        self.tmp.cleanup()

    def test_governed_read_is_audited(self):
        import asyncio
        out = asyncio.run(self.gw.governed_call("get_equipment_status", {}))
        self.assertTrue(out["allowed"])
        self.assertEqual(out["result"]["mdlrn"], "WaferTrustSim")
        self.assertTrue(self.gw.verify_integrity())
        self.assertGreaterEqual(len(self.gw.audit_entries()), 1)

    def test_write_blocked_then_approved_executes_over_wire(self):
        import asyncio
        out = asyncio.run(self.gw.governed_call("set_equipment_constant",
                                                {"ecid": 2001, "value": 400}))
        self.assertFalse(out["allowed"])
        self.assertTrue(out["needs_approval"])
        self.assertTrue(self.gw.approve(out["approval_id"]))
        out2 = asyncio.run(self.gw.governed_call("set_equipment_constant",
                                                 {"ecid": 2001, "value": 400},
                                                 operation_id=out["operation_id"]))
        self.assertTrue(out2["allowed"])
        self.assertTrue(out2["result"]["ok"])
        self.assertEqual(self.sim.ec[2001], 400.0)   # changed over the real wire
        self.assertTrue(self.gw.verify_integrity())


if __name__ == "__main__":
    unittest.main()