"""Real OPC UA governed-call demo (IEC 62541).

Starts the software equipment simulator as a SEPARATE PROCESS, then drives the real
AgentBridge governance gateway over a genuine opc.tcp wire. The endpoint is a SOFTWARE
SIMULATOR running NoSecurity on localhost, not real fab equipment. No production-safety
or compliance claim.

Run:  python opcua_demo.py
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid

from fab_gateway import FabGovernanceGateway, AgentIdentity, GovernanceError, canonical_payload
from opcua_equipment import OpcuaEquipment, OpcuaError
import verify_export

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(HERE, "opcua-governance.sqlite3")


def hr(title=""):
    print("\n" + "=" * 72)
    if title:
        print(title)
        print("=" * 72)


def show(tag, outcome):
    if outcome["allowed"]:
        print(f"  [{tag}] ALLOWED  cost=${outcome['cost']:,.0f}  -> {outcome['result']}")
    else:
        print(f"  [{tag}] BLOCKED  {outcome['reason']}")
        if outcome.get("approval_id"):
            print(f"           pending human approval: {outcome['approval_id']}")


def free_port() -> int:
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def start_sim(port: int):
    proc = subprocess.Popen([sys.executable, os.path.join(HERE, "opcua_equipment_sim.py"),
                             "--port", str(port)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    t0 = time.time()
    while time.time() - t0 < 15.0:
        if proc.poll() is not None:
            raise RuntimeError("simulator exited early:\n" + (proc.stdout.read() or ""))
        line = proc.stdout.readline()
        if line and "listening" in line:
            return proc
    proc.terminate()
    raise RuntimeError("simulator did not become ready")


def journal_link(record):
    return {"operation_id": record["operation_id"],
            "journal_seq": record["seq"],
            "audit_seq": record["seq"],
            "entry_hash": record["entry_hash"]}


def status_observation(outcome, link):
    return {"counts": outcome["result"]["methodCalls"], "link": link}


def make_wire_case(case_id, link, queued, outcome, tool, service, counter,
                   before, after, readback=None):
    allowed = bool(outcome.get("allowed"))
    case = {
        "case_id": case_id,
        **link,
        "gateway": {"queued": queued, "final": "ALLOW" if allowed else "DENY",
                    "executed": allowed, "reason": outcome.get("reason")},
        "bridge": {"tool": tool, "opcua": service,
                   "decision": "allowed" if allowed else "not_dispatched",
                   "result": outcome.get("result")},
        "simulator": {"method": counter, "before": before["counts"],
                      "after": after["counts"],
                      "before_observation": before["link"],
                      "after_observation": after["link"],
                      "method_calls_for_operation":
                          after["counts"][counter] - before["counts"][counter]},
        "refusal_location": None if allowed else "gateway",
    }
    if readback is not None:
        case["readback"] = readback
    return case


def write_wire_evidence(out_dir, paths, cases):
    sources = {}
    for key in ("jsonl", "checkpoint", "journal", "journal_checkpoint", "witness", "anchor"):
        with open(paths[key], "rb") as fh:
            sources[key] = {"file": os.path.basename(paths[key]),
                            "sha256": hashlib.sha256(fh.read()).hexdigest()}
    evidence = {
        "schema": "wafertrust.opcua-wire-evidence.v1",
        "scope": verify_export.OPCUA_EVIDENCE_SCOPE,
        "derived_summary": True,
        "limitations": list(verify_export.OPCUA_EVIDENCE_LIMITATIONS),
        "source_files": sources,
        "cases": cases,
    }
    path = os.path.join(out_dir, "opcua-wire-evidence.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(evidence, fh, indent=2)
        fh.write("\n")
    return path


async def main() -> int:
    hr("Real OPC UA wire path: SOFTWARE SIMULATOR (NoSecurity localhost), not real equipment")
    port = free_port()
    proc = start_sim(port)
    print(f"  Simulator subprocess started on opc.tcp://127.0.0.1:{port}/wafertrust/sim/ (IEC 62541).")
    try:
        eq = OpcuaEquipment(port=port)
    except OpcuaError as exc:
        print(f"  FAIL: {exc}")
        proc.terminate()
        return 1
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    gw = FabGovernanceGateway(eq, budget_limit=600_000, approval_threshold=100_000,
                              max_cost=750_000, db_path=DB_PATH)
    print(f"  Agent identity: {gw.agent_id} (Ed25519 DID); fail-closed production admission.")

    hr("SCENE 1: Governed reads over the wire (OPC UA Read)")
    initial_status = await gw.governed_call("get_equipment_status", {})
    initial_link = journal_link(gw.journal[-1])
    show("read", initial_status)
    show("read", await gw.governed_call("get_status_variable", {"svid": 1002}))

    hr("SCENE 2: EC write BLOCKED pending approval (MethodCall SetConstant)")
    approval_denial = await gw.governed_call(
        "set_equipment_constant", {"ecid": 2001, "value": 400})
    approval_link = journal_link(gw.journal[-1])
    show("write", approval_denial)
    after_approval_status = await gw.governed_call("get_equipment_status", {})
    after_approval_link = journal_link(gw.journal[-1])
    show("sim", after_approval_status)
    approval_id = approval_denial.get("approval_id")

    hr("SCENE 3: Human approves; write executes and reads back over the wire")
    if approval_id:
        print(f"  Operator approves {approval_id}: {gw.approve(approval_id)}")
    allowed = await gw.governed_call(
        "set_equipment_constant", {"ecid": 2001, "value": 400},
        operation_id=approval_denial["operation_id"])
    allowed_link = journal_link(gw.journal[-1])
    show("write", allowed)
    after_write_status = await gw.governed_call("get_equipment_status", {})
    after_write_link = journal_link(gw.journal[-1])
    show("sim", after_write_status)
    readback = await gw.governed_call("list_equipment_constants", {})
    readback_link = journal_link(gw.journal[-1])
    show("readback", readback)
    readback_matches = any(item["ecid"] == 2001 and item["value"] == 400.0
                           for item in readback["result"]["equipmentConstants"])
    print(f"  Separate governed readback matches: {readback_matches}")
    b = gw.budget()
    print(f"  Budget spent ${b.spent:,.0f} / ${b.spend_limit:,.0f}; remaining ${b.remaining():,.0f}")

    hr("SCENE 4: Wafer-dollar circuit breaker (MethodCall ExecuteCommand ABORT)")
    command = await gw.governed_call("execute_command", {"command": "ABORT"})
    command_link = journal_link(gw.journal[-1])
    show("write", command)
    after_command_status = await gw.governed_call("get_equipment_status", {})
    after_command_link = journal_link(gw.journal[-1])
    show("sim", after_command_status)
    if command.get("approval_id"):
        gw.approve(command["approval_id"])
    budget_denial = await gw.governed_call(
        "execute_command", {"command": "ABORT"}, operation_id=command["operation_id"])
    budget_link = journal_link(gw.journal[-1])
    show("write", budget_denial)
    after_budget_status = await gw.governed_call("get_equipment_status", {})
    after_budget_link = journal_link(gw.journal[-1])
    show("sim", after_budget_status)
    print("  >> Denied: would risk more wafer-dollars than the shift budget allows.")

    hr("SCENE 5: Impersonation denied fail-closed")
    impostor = AgentIdentity.generate("impostor-agent")
    wire = {"jsonrpc": "2.0", "id": "execute_command", "method": "tools/call",
            "params": {"name": "execute_command", "arguments": {"command": "ABORT"}}}
    op = uuid.uuid4().hex
    body = json.dumps({"src": "mcp", "dst": "mcp", "wire": wire, "target_id": None,
                       "operation_id": op}, sort_keys=True, separators=(",", ":")).encode()
    nonce = uuid.uuid4().hex
    signed_data = canonical_payload(gw.agent_id, nonce, body)
    forgery = {"allowed": False, "result": None}
    try:
        forgery["result"] = await gw.gw.route_call(
            agent_id=gw.agent_id, src_proto="mcp", dst_proto="mcp",
            src_wire=wire, invoke=gw._invoke, cost=500_000, operation_id=op,
            signed_body=body, signed_nonce=nonce, signed_data=signed_data,
            signature=impostor.sign(signed_data))
        forgery["allowed"] = True
        print("  [forged] ALLOWED, this must never happen")
    except GovernanceError as exc:
        forgery["reason"] = str(exc)
        print(f"  [forged] BLOCKED  {exc}")
    forgery_record = gw.record_journal(wire, op, 500_000, forgery)
    forgery_link = journal_link(forgery_record)
    after_forgery_status = await gw.governed_call("get_equipment_status", {})
    after_forgery_link = journal_link(gw.journal[-1])
    show("sim", after_forgery_status)

    cases = [
        make_wire_case("approval-denial", approval_link, "ASK", approval_denial,
                       "set_equipment_constant", "MethodCall:SetConstant", "setConstant",
                       status_observation(initial_status, initial_link),
                       status_observation(after_approval_status, after_approval_link)),
        make_wire_case("allowed-write", allowed_link, "ASK", allowed,
                       "set_equipment_constant", "MethodCall:SetConstant", "setConstant",
                       status_observation(after_approval_status, after_approval_link),
                       status_observation(after_write_status, after_write_link),
                       {**readback_link, "tool": "list_equipment_constants",
                        "ecid": 2001, "value": 400.0, "matches": readback_matches}),
        make_wire_case("command-approval-denial", command_link, "ASK", command,
                       "execute_command", "MethodCall:ExecuteCommand", "executeCommand",
                       status_observation(after_write_status, after_write_link),
                       status_observation(after_command_status, after_command_link)),
        make_wire_case("gateway-denial", budget_link, "ASK", budget_denial,
                       "execute_command", "MethodCall:ExecuteCommand", "executeCommand",
                       status_observation(after_command_status, after_command_link),
                       status_observation(after_budget_status, after_budget_link)),
        make_wire_case("proof-denial", forgery_link, None, forgery,
                       "execute_command", "MethodCall:ExecuteCommand", "executeCommand",
                       status_observation(after_budget_status, after_budget_link),
                       status_observation(after_forgery_status, after_forgery_link)),
    ]

    hr("SCENE 6: Flight recorder and wire evidence independently re-verified")
    print(f"  Audit integrity verified: {gw.verify_integrity()}")
    paths = gw.export_flight_recorder(HERE, "opcua")
    evidence_path = write_wire_evidence(HERE, paths, cases)
    print(f"  Wire evidence: {os.path.basename(evidence_path)}")
    verified = verify_export.verify("opcua", HERE)
    print("  Check it yourself: python verify_export.py opcua")
    print("\n  Real OPC UA protocol to a software simulator; every action authenticated,")
    print("  authorized, budgeted, approved, and logged. Not real equipment.\n")

    eq.close()
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
    return 0 if verified else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))