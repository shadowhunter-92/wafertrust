"""OPC UA client adapter (IEC 62541) implementing the equipment dispatch contract.

Speaks real OPC UA Binary over opc.tcp to opcua_equipment_sim.py (a SOFTWARE simulator,
not real equipment, running NoSecurity on localhost). Same `.dispatch(tool, arguments)
-> dict` contract as equipment.SecsGemEquipment and hsms_equipment.HsmsEquipment, so the
governance gateway is unchanged. Bounded tool subset; unsupported tools raise OpcuaError.
No production-safety claim.

Queries use the OPC UA Read service; governed writes/commands use MethodCall with ack
codes mirroring SECS EAC/HCACK. Dependency: asyncua==2.1.0 (LGPL-3.0-or-later).
"""
from __future__ import annotations

import time
import os

from asyncua.sync import Client
from asyncua import ua
from asyncua.crypto.security_policies import SecurityPolicyBasic256Sha256

from opcua_equipment_sim import (NAMESPACE_URI, OBJECT_NAME, SV_NODES, EC_NODES,
                                 METHOD_CALL_NODES)

SUPPORTED_TOOLS = {
    "get_equipment_status", "get_status_variable", "list_status_variables",
    "list_equipment_constants", "set_equipment_constant", "execute_command",
}


class OpcuaError(RuntimeError):
    """OPC UA connection or unsupported-tool failure (fail-closed)."""


class OpcuaEquipment:
    def __init__(self, port: int = 4840, address: str = "127.0.0.1",
                 connect_timeout: float = 10.0, *,
                 client_certificate: str | None = None,
                 client_private_key: str | None = None,
                 server_certificate: str | None = None) -> None:
        url = f"opc.tcp://{address}:{port}/wafertrust/sim/"
        client_certificate = client_certificate or os.getenv("WAFERTRUST_OPCUA_CLIENT_CERT")
        client_private_key = client_private_key or os.getenv("WAFERTRUST_OPCUA_CLIENT_KEY")
        server_certificate = server_certificate or os.getenv("WAFERTRUST_OPCUA_SERVER_CERT")
        secure = bool(client_certificate and client_private_key and server_certificate)
        if any((client_certificate, client_private_key, server_certificate)) and not secure:
            raise OpcuaError("secure OPC UA requires client certificate, client private key, and pinned server certificate")
        if not secure and address not in {"127.0.0.1", "::1", "localhost"}:
            raise OpcuaError("NoSecurity OPC UA client is restricted to loopback")
        self._client = Client(url)
        # The sync Client starts a non-daemon ThreadLoop at construction; only
        # disconnect() stops it. On any construction failure we must disconnect,
        # otherwise the leaked loop thread hangs interpreter shutdown.
        try:
            if secure:
                self._client.set_security(
                    SecurityPolicyBasic256Sha256,
                    client_certificate,
                    client_private_key,
                    server_certificate=server_certificate,
                    mode=ua.MessageSecurityMode.SignAndEncrypt,
                )
            if not self._connect(connect_timeout):
                raise OpcuaError(f"OPC UA session not established within {connect_timeout}s ({url})")
            self._idx = self._client.get_namespace_index(NAMESPACE_URI)
            self._obj = self._client.nodes.root.get_child(
                f"0:Objects/{self._idx}:{OBJECT_NAME}")
            self._model = self._obj.get_child(f"{self._idx}:ModelName")
            self._softrev = self._obj.get_child(f"{self._idx}:SoftwareRevision")
            self._sv_nodes = {s: self._obj.get_child(f"{self._idx}:{n}") for s, n in SV_NODES.items()}
            self._ec_nodes = {e: self._obj.get_child(f"{self._idx}:{n}") for e, n in EC_NODES.items()}
            self._method_call_nodes = {
                key: self._obj.get_child(f"{self._idx}:{name}")
                for key, name in METHOD_CALL_NODES.items()
            }
        except Exception:
            try:
                self._client.disconnect()
            except Exception:
                pass
            raise

    def _connect(self, timeout: float) -> bool:
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                self._client.connect()
                return True
            except Exception:
                time.sleep(0.1)
        return False

    def dispatch(self, tool: str, arguments: dict) -> dict:
        if tool not in SUPPORTED_TOOLS:
            raise OpcuaError(f"tool not supported over OPC UA: {tool}")
        return getattr(self, "_t_" + tool)(arguments)

    def _t_get_equipment_status(self, args):
        return {"communicationState": "COMMUNICATING",
                "mdlrn": self._model.read_value(),
                "softrev": self._softrev.read_value(),
                "methodCalls": {key: int(node.read_value())
                                for key, node in self._method_call_nodes.items()}}

    def _t_get_status_variable(self, args):
        svid = int(args["svid"])
        if svid not in self._sv_nodes:
            raise OpcuaError(f"unknown svid: {svid}")
        return {"svid": svid, "value": self._sv_nodes[svid].read_value()}

    def _t_list_status_variables(self, args):
        return {"statusVariables": [{"svid": s, "value": self._sv_nodes[s].read_value()}
                                    for s in sorted(SV_NODES)]}

    def _t_list_equipment_constants(self, args):
        return {"equipmentConstants": [{"ecid": e, "value": self._ec_nodes[e].read_value()}
                                       for e in sorted(EC_NODES)]}

    def _t_set_equipment_constant(self, args):
        ecid = int(args["ecid"])
        value = float(args["value"])
        ack = int(self._obj.call_method(f"{self._idx}:SetConstant", ecid, value))
        if ack == 0:
            return {"ok": True, "ecid": ecid, "value": value}
        return {"ok": False, "ecid": ecid, "reason": f"equipment rejected (ack={ack})"}

    def _t_execute_command(self, args):
        command = str(args["command"]).upper()
        ack = int(self._obj.call_method(f"{self._idx}:ExecuteCommand", command))
        if ack == 0:
            return {"ok": True, "command": command}
        return {"ok": False, "command": command, "reason": f"equipment rejected (ack={ack})"}

    def close(self) -> None:
        self._client.disconnect()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()