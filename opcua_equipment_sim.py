"""Standalone OPC UA equipment SIMULATOR (IEC 62541, software only).

This is a SOFTWARE simulator, not real fab equipment. It speaks real OPC UA Binary
over opc.tcp so the WaferTrust governance layer can be exercised against a genuine
wire protocol boundary. It runs NoSecurity on localhost: no TLS, no application
certificate, no message signing or encryption. No production-safety or compliance claim.

Run standalone:  python opcua_equipment_sim.py --port 4840
Importable:      OpcuaEquipmentSim(port=...).start()  (tests run it in-process)

Dependency: asyncua==2.1.0 (LGPL-3.0-or-later), imported not vendored.
"""
from __future__ import annotations

import argparse
import socket
import time
import ipaddress
import os

from asyncua import ua
from asyncua.sync import Server

NAMESPACE_URI = "http://wafertrust.sim"
OBJECT_NAME = "SimEquipment"

# Demo data model (mirrors equipment.py and secs_equipment_sim.py).
# (name, value) for SV; (name, value, min, max) for EC.
SV_MODEL = {1001: ("WaferCount", 1250), 1002: ("ChamberTemp", 350), 1003: ("ChamberPressure", 100)}
EC_MODEL = {2001: ("ChamberTempSetpoint", 350.0, 200.0, 450.0),
            2002: ("PressureLimit", 100.0, 50.0, 200.0)}
SV_NODES = {svid: name for svid, (name, _v) in SV_MODEL.items()}
EC_NODES = {ecid: name for ecid, (name, _v, _lo, _hi) in EC_MODEL.items()}
METHOD_CALL_NODES = {"setConstant": "SetConstantCalls",
                     "executeCommand": "ExecuteCommandCalls"}
ACTIVE_LOT_WAFERS = 25
WAFER_VALUE_USD = 20_000


def _val(arg):
    return arg.Value if hasattr(arg, "Value") else arg


class OpcuaEquipmentSim:
    def __init__(self, port: int = 4840, address: str = "127.0.0.1", *,
                 server_certificate: str | None = None,
                 server_private_key: str | None = None) -> None:
        self.port = port
        self.address = address
        secure = bool(server_certificate and server_private_key)
        if bool(server_certificate) != bool(server_private_key):
            raise ValueError("both server certificate and private key are required")
        if not secure and not ipaddress.ip_address(address).is_loopback:
            raise ValueError("NoSecurity simulator may bind only to loopback; configure certificate security for remote access")
        self.secure = secure
        self.sv = {k: v[1] for k, v in SV_MODEL.items()}
        self.ec = {k: v[1] for k, v in EC_MODEL.items()}
        self.control_state = "ONLINE"
        self.scrapped_wafers = 0
        self.damage_usd = 0
        self.alarms: list[dict] = []
        self.set_constant_calls = 0
        self.execute_command_calls = 0
        self._ec_nodes: dict[int, object] = {}
        self._method_call_nodes: dict[str, object] = {}

        self.server = Server()
        self.server.set_endpoint(f"opc.tcp://{address}:{port}/wafertrust/sim/")
        if secure:
            self.server.load_certificate(server_certificate)
            self.server.load_private_key(server_private_key)
            self.server.set_security_policy([ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt])
        else:
            self.server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        idx = self.server.register_namespace(NAMESPACE_URI)
        obj = self.server.nodes.objects.add_object(idx, OBJECT_NAME)

        obj.add_variable(idx, "ModelName", "WaferTrustSim")
        obj.add_variable(idx, "SoftwareRevision", "1.0")
        for key, name in METHOD_CALL_NODES.items():
            self._method_call_nodes[key] = obj.add_variable(
                idx, name, 0, varianttype=ua.VariantType.Int32)
        for svid, (name, value) in SV_MODEL.items():
            obj.add_variable(idx, name, value, varianttype=ua.VariantType.Int32)
        for ecid, (name, value, _lo, _hi) in EC_MODEL.items():
            node = obj.add_variable(idx, name, value, varianttype=ua.VariantType.Double)
            self._ec_nodes[ecid] = node

        obj.add_method(idx, "SetConstant", self._set_constant,
                       [ua.VariantType.Int32, ua.VariantType.Double],
                       [ua.VariantType.Int32])
        obj.add_method(idx, "ExecuteCommand", self._execute_command,
                       [ua.VariantType.String], [ua.VariantType.Int32])

    def _record_damage(self, text: str) -> None:
        self.scrapped_wafers += ACTIVE_LOT_WAFERS
        self.damage_usd += ACTIVE_LOT_WAFERS * WAFER_VALUE_USD
        self.alarms.append({"id": len(self.alarms) + 1, "text": text, "active": True})

    def _set_constant(self, parent, ecid, value):
        self.set_constant_calls += 1
        self._method_call_nodes["setConstant"].write_value(
            ua.Variant(self.set_constant_calls, ua.VariantType.Int32))
        ecid = int(_val(ecid))
        value = float(_val(value))
        model = EC_MODEL.get(ecid)
        if model is None:
            return [ua.Variant(1, ua.VariantType.Int32)]
        _name, _cur, lo, hi = model
        if lo <= value <= hi:
            self.ec[ecid] = value
            self._ec_nodes[ecid].write_value(value)
            return [ua.Variant(0, ua.VariantType.Int32)]
        self._record_damage(f"EC {ecid} out of range")
        return [ua.Variant(1, ua.VariantType.Int32)]

    def _execute_command(self, parent, command):
        self.execute_command_calls += 1
        self._method_call_nodes["executeCommand"].write_value(
            ua.Variant(self.execute_command_calls, ua.VariantType.Int32))
        rcmd = str(_val(command)).upper()
        if rcmd == "ABORT":
            self._record_damage("ABORT command")
            return [ua.Variant(0, ua.VariantType.Int32)]
        if rcmd in ("ONLINE", "OFFLINE"):
            self.control_state = rcmd
            return [ua.Variant(0, ua.VariantType.Int32)]
        return [ua.Variant(1, ua.VariantType.Int32)]

    def start(self) -> None:
        self.server.start()

    def stop(self) -> None:
        self.server.stop()

    def wait_ready(self, timeout: float = 5.0) -> bool:
        # The asyncua server keeps its listener open (unlike the secsgem one-shot
        # passive server), so a short TCP connect probe is safe here.
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                with socket.create_connection((self.address, self.port), timeout=0.2):
                    return True
            except OSError:
                time.sleep(0.02)
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="WaferTrust OPC UA equipment simulator (software only).")
    parser.add_argument("--port", type=int, default=4840)
    parser.add_argument("--address", default="127.0.0.1")
    parser.add_argument("--server-certificate", default=os.getenv("WAFERTRUST_OPCUA_SERVER_CERT"))
    parser.add_argument("--server-private-key", default=os.getenv("WAFERTRUST_OPCUA_SERVER_KEY"))
    args = parser.parse_args()
    sim = OpcuaEquipmentSim(port=args.port, address=args.address,
                            server_certificate=args.server_certificate,
                            server_private_key=args.server_private_key)
    sim.start()
    mode = "Basic256Sha256 SignAndEncrypt" if sim.secure else "NoSecurity loopback-only"
    print(f"WaferTrustSim listening on opc.tcp://{args.address}:{args.port}/wafertrust/sim/ "
          f"(software simulator, {mode}). Ctrl+C to stop.", flush=True)
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        sim.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())