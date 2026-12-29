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

    def test_equipment_status_reports_simulator_method_calls(self):
        initial = self.eq.dispatch("get_equipment_status", {})
        self.assertEqual(initial.get("methodCalls"),
                         {"setConstant": 0, "executeCommand": 0})
        self.eq.dispatch("set_equipment_constant", {"ecid": 2001, "value": 400})
        self.eq.dispatch("set_equipment_constant", {"ecid": 2001, "value": 500})
        self.eq.dispatch("execute_command", {"command": "BOGUS"})
        final = self.eq.dispatch("get_equipment_status", {})
        self.assertEqual(final["methodCalls"],
                         {"setConstant": 2, "executeCommand": 1})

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

    def test_denials_never_dispatch_and_approved_write_has_governed_readback(self):
        import asyncio
        import json
        import uuid
        from fab_gateway import AgentIdentity, GovernanceError, canonical_payload

        async def scenario():
            before = await self.gw.governed_call("get_equipment_status", {})
            blocked = await self.gw.governed_call(
                "set_equipment_constant", {"ecid": 2001, "value": 400})
            after_block = await self.gw.governed_call("get_equipment_status", {})
            self.assertFalse(blocked["allowed"])
            self.assertEqual(before["result"].get("methodCalls"),
                             {"setConstant": 0, "executeCommand": 0})
            self.assertEqual(after_block["result"].get("methodCalls"),
                             before["result"].get("methodCalls"))

            self.assertTrue(self.gw.approve(blocked["approval_id"]))
            allowed = await self.gw.governed_call(
                "set_equipment_constant", {"ecid": 2001, "value": 400},
                operation_id=blocked["operation_id"])
            after_write = await self.gw.governed_call("get_equipment_status", {})
            readback = await self.gw.governed_call("list_equipment_constants", {})
            self.assertTrue(allowed["allowed"])
            self.assertEqual(after_write["result"]["methodCalls"],
                             {"setConstant": 1, "executeCommand": 0})
            self.assertEqual(readback["result"]["equipmentConstants"],
                             [{"ecid": 2001, "value": 400.0},
                              {"ecid": 2002, "value": 100.0}])

            command = await self.gw.governed_call(
                "execute_command", {"command": "ABORT"})
            self.assertTrue(self.gw.approve(command["approval_id"]))
            denied = await self.gw.governed_call(
                "execute_command", {"command": "ABORT"},
                operation_id=command["operation_id"])
            after_budget = await self.gw.governed_call("get_equipment_status", {})
            self.assertFalse(denied["allowed"])
            self.assertIn("spend cap exceeded", denied["reason"])
            self.assertEqual(after_budget["result"]["methodCalls"],
                             {"setConstant": 1, "executeCommand": 0})

            impostor = AgentIdentity.generate("impostor-agent")
            wire = {"jsonrpc": "2.0", "id": "execute_command", "method": "tools/call",
                    "params": {"name": "execute_command",
                               "arguments": {"command": "ABORT"}}}
            operation_id = uuid.uuid4().hex
            body = json.dumps({"src": "mcp", "dst": "mcp", "wire": wire,
                               "target_id": None, "operation_id": operation_id},
                              sort_keys=True, separators=(",", ":")).encode()
            nonce = uuid.uuid4().hex
            signed_data = canonical_payload(self.gw.agent_id, nonce, body)
            with self.assertRaises(GovernanceError):
                await self.gw.gw.route_call(
                    agent_id=self.gw.agent_id, src_proto="mcp", dst_proto="mcp",
                    src_wire=wire, invoke=self.gw._invoke, cost=500_000,
                    operation_id=operation_id, signed_body=body, signed_nonce=nonce,
                    signed_data=signed_data, signature=impostor.sign(signed_data))
            after_forgery = await self.gw.governed_call("get_equipment_status", {})
            self.assertEqual(after_forgery["result"]["methodCalls"],
                             {"setConstant": 1, "executeCommand": 0})

        asyncio.run(scenario())

    def test_direct_gateway_denial_is_journaled(self):
        import asyncio
        import json
        import uuid
        from fab_gateway import AgentIdentity, GovernanceError, canonical_payload

        async def scenario():
            impostor = AgentIdentity.generate("impostor-agent")
            wire = {"jsonrpc": "2.0", "id": "execute_command", "method": "tools/call",
                    "params": {"name": "execute_command",
                               "arguments": {"command": "ABORT"}}}
            operation_id = uuid.uuid4().hex
            body = json.dumps({"src": "mcp", "dst": "mcp", "wire": wire,
                               "target_id": None, "operation_id": operation_id},
                              sort_keys=True, separators=(",", ":")).encode()
            nonce = uuid.uuid4().hex
            signed_data = canonical_payload(self.gw.agent_id, nonce, body)
            try:
                await self.gw.gw.route_call(
                    agent_id=self.gw.agent_id, src_proto="mcp", dst_proto="mcp",
                    src_wire=wire, invoke=self.gw._invoke, cost=500_000,
                    operation_id=operation_id, signed_body=body, signed_nonce=nonce,
                    signed_data=signed_data, signature=impostor.sign(signed_data))
            except GovernanceError as exc:
                outcome = {"allowed": False, "result": None, "reason": str(exc)}
            else:
                self.fail("forged call unexpectedly executed")

            record = self.gw.record_journal(wire, operation_id, 500_000, outcome)
            head = self.gw.store.load_audit_head()
            self.assertIs(record, self.gw.journal[-1])
            self.assertEqual(record["operation_id"], operation_id)
            self.assertIsNotNone(head)
            self.assertEqual(record["seq"], head["seq"])
            self.assertEqual(record["entry_hash"], head["entry_hash"])
            audit = self.gw.gw.audit.entries()[-1]
            self.assertEqual(audit.seq, record["seq"])
            self.assertEqual(audit.entry_hash, record["entry_hash"])
            self.assertEqual(audit.capability, "execute_command")
            self.assertEqual(audit.decision, "deny")
            self.assertEqual(audit.reason, record["reason"])
            self.assertFalse(record["allowed"])
            self.assertEqual(record["reason"], outcome["reason"])

        asyncio.run(scenario())

    def test_wire_evidence_detects_tampering(self):
        import asyncio
        import copy
        import json
        import opcua_demo
        import verify_export

        writer = getattr(opcua_demo, "write_wire_evidence", None)
        self.assertTrue(callable(writer))

        def make_case(case_id, link, queued, outcome, before, before_link,
                      after, after_link, readback=None, tool="set_equipment_constant",
                      service="MethodCall:SetConstant", counter="setConstant"):
            allowed = outcome["allowed"]
            case = {
                "case_id": case_id,
                "operation_id": link["operation_id"],
                "journal_seq": link["journal_seq"],
                "audit_seq": link["audit_seq"],
                "entry_hash": link["entry_hash"],
                "gateway": {"queued": queued, "final": "ALLOW" if allowed else "DENY",
                            "executed": allowed, "reason": outcome.get("reason")},
                "bridge": {"tool": tool, "opcua": service,
                           "decision": "allowed" if allowed else "not_dispatched",
                           "result": outcome.get("result")},
                "simulator": {"method": counter,
                              "before": before["result"]["methodCalls"],
                              "after": after["result"]["methodCalls"],
                              "before_observation": before_link,
                              "after_observation": after_link,
                              "method_calls_for_operation":
                                  after["result"]["methodCalls"][counter]
                                  - before["result"]["methodCalls"][counter]},
                "refusal_location": None if allowed else "gateway",
            }
            if readback is not None:
                case["readback"] = readback
            return case

        async def scenario():
            before = await self.gw.governed_call("get_equipment_status", {})
            before_link = opcua_demo.journal_link(self.gw.journal[-1])
            blocked = await self.gw.governed_call(
                "set_equipment_constant", {"ecid": 2001, "value": 400})
            blocked_link = opcua_demo.journal_link(self.gw.journal[-1])
            after_blocked = await self.gw.governed_call("get_equipment_status", {})
            after_blocked_link = opcua_demo.journal_link(self.gw.journal[-1])
            self.assertTrue(self.gw.approve(blocked["approval_id"]))
            allowed = await self.gw.governed_call(
                "set_equipment_constant", {"ecid": 2001, "value": 400},
                operation_id=blocked["operation_id"])
            allowed_link = opcua_demo.journal_link(self.gw.journal[-1])
            after_write = await self.gw.governed_call("get_equipment_status", {})
            after_write_link = opcua_demo.journal_link(self.gw.journal[-1])
            readback = await self.gw.governed_call("list_equipment_constants", {})
            readback_link = opcua_demo.journal_link(self.gw.journal[-1])
            command = await self.gw.governed_call(
                "execute_command", {"command": "ABORT"})
            command_link = opcua_demo.journal_link(self.gw.journal[-1])
            after_approval_budget = await self.gw.governed_call("get_equipment_status", {})
            after_approval_budget_link = opcua_demo.journal_link(self.gw.journal[-1])
            self.assertTrue(self.gw.approve(command["approval_id"]))
            denied = await self.gw.governed_call(
                "execute_command", {"command": "ABORT"},
                operation_id=command["operation_id"])
            denied_link = opcua_demo.journal_link(self.gw.journal[-1])
            after_budget = await self.gw.governed_call("get_equipment_status", {})
            after_budget_link = opcua_demo.journal_link(self.gw.journal[-1])
            cases = [
                make_case("approval-denial", blocked_link, "ASK", blocked,
                          before, before_link, after_blocked, after_blocked_link),
                make_case("allowed-write", allowed_link, "ASK", allowed,
                          after_blocked, after_blocked_link, after_write, after_write_link,
                          {**readback_link, "tool": "list_equipment_constants",
                           "ecid": 2001, "value": 400.0, "matches": True}),
                make_case("command-approval-denial", command_link, "ASK", command,
                          after_write, after_write_link,
                          after_approval_budget, after_approval_budget_link,
                          tool="execute_command", service="MethodCall:ExecuteCommand",
                          counter="executeCommand"),
                make_case("command-budget-denial", denied_link, "ASK", denied,
                          after_approval_budget, after_approval_budget_link,
                          after_budget, after_budget_link,
                          tool="execute_command", service="MethodCall:ExecuteCommand",
                          counter="executeCommand"),
            ]
            paths = self.gw.export_flight_recorder(self.tmp.name, "opcua")
            return writer(self.tmp.name, paths, cases)

        evidence_path = asyncio.run(scenario())
        self.assertTrue(verify_export.verify("opcua", self.tmp.name))
        with open(evidence_path, encoding="utf-8") as fh:
            evidence = json.load(fh)

        def offset_counts(candidate):
            simulator = candidate["cases"][0]["simulator"]
            for key in ("before", "after"):
                simulator[key] = {name: value + 7
                                  for name, value in simulator[key].items()}

        def duplicate_action(candidate):
            duplicate = copy.deepcopy(candidate["cases"][0])
            duplicate["case_id"] = "reused-denial"
            candidate["cases"].append(duplicate)

        mutations = {
            "counter delta": lambda candidate: candidate["cases"][0]["simulator"].update(
                method_calls_for_operation=1),
            "missing counter observation": lambda candidate:
                candidate["cases"][0]["simulator"].pop("before_observation"),
            "equal counter offset": offset_counts,
            "missing action journal link": lambda candidate:
                candidate["cases"][0].update(journal_seq=None),
            "readback value and sequence": lambda candidate:
                candidate["cases"][1]["readback"].update(
                    ecid=2002, value=100.0, audit_seq=0),
            "readback value": lambda candidate:
                candidate["cases"][1]["readback"].update(value=100.0),
            "reused action": duplicate_action,
            "scope": lambda candidate: candidate.update(scope="Real equipment safety proof."),
            "limitations": lambda candidate: candidate.update(
                limitations=["This proves real equipment safety."]),
        }
        for name, mutate in mutations.items():
            with self.subTest(name=name):
                candidate = copy.deepcopy(evidence)
                mutate(candidate)
                with open(evidence_path, "w", encoding="utf-8") as fh:
                    json.dump(candidate, fh, indent=2)
                    fh.write("\n")
                self.assertFalse(verify_export.verify("opcua", self.tmp.name))

        allowed = evidence["cases"][1]
        journal_path = os.path.join(self.tmp.name, "opcua-call-journal.jsonl")
        with open(journal_path, encoding="utf-8") as fh:
            journal = [json.loads(line) for line in fh if line.strip()]
        by_seq = {record["seq"]: record for record in journal}
        for case in evidence["cases"][:2]:
            record = by_seq[case["journal_seq"]]
            record["wire"]["params"]["arguments"]["value"] = 350.0
            if record["allowed"]:
                record["result"]["value"] = 350.0
        readback = by_seq[allowed["readback"]["journal_seq"]]
        for item in readback["result"]["equipmentConstants"]:
            if item["ecid"] == 2001:
                item["value"] = 350.0
        allowed["bridge"]["result"]["value"] = 350.0
        allowed["readback"]["value"] = 350.0
        with open(journal_path, "w", encoding="utf-8") as fh:
            for record in journal:
                fh.write(json.dumps(record) + "\n")
        candidate = copy.deepcopy(evidence)
        candidate["source_files"]["journal"]["sha256"] = verify_export._sha256(journal_path)
        with open(evidence_path, "w", encoding="utf-8") as fh:
            json.dump(candidate, fh, indent=2)
            fh.write("\n")
        self.assertFalse(verify_export.verify(
            "opcua", self.tmp.name, operator_key=self.gw.operator.public_key_hex,
            witness_key=self.gw.witness.public_key_hex))

    def test_opcua_verification_requires_wire_evidence(self):
        import asyncio
        import verify_export

        async def scenario():
            await self.gw.governed_call("get_equipment_status", {})
            self.gw.export_flight_recorder(self.tmp.name, "opcua")

        asyncio.run(scenario())
        self.assertFalse(verify_export.verify("opcua", self.tmp.name))


if __name__ == "__main__":
    unittest.main()

    def test_opcua_simulator_refuses_remote_nosecurity_binding(self):
        from opcua_equipment_sim import OpcuaEquipmentSim
        with self.assertRaises(ValueError):
            OpcuaEquipmentSim(address="0.0.0.0")

    def test_opcua_simulator_requires_certificate_pair(self):
        from opcua_equipment_sim import OpcuaEquipmentSim
        with self.assertRaises(ValueError):
            OpcuaEquipmentSim(server_certificate="server.der")

    def test_opcua_client_refuses_remote_nosecurity(self):
        from opcua_equipment import OpcuaEquipment, OpcuaError
        with self.assertRaises(OpcuaError):
            OpcuaEquipment(address="0.0.0.0", connect_timeout=0.01)

    def test_opcua_client_requires_complete_trust_configuration(self):
        from opcua_equipment import OpcuaEquipment, OpcuaError
        with self.assertRaises(OpcuaError):
            OpcuaEquipment(client_certificate="client.der", connect_timeout=0.01)
