# Design: Real OPC UA governed wire path

Date: 2026-11-21
Status: approved direction (user nod), pre-implementation
Scope: WaferTrust demo repo only (`fab-governance-demo`). No AgentBridge kernel changes.
Kernel: public `shadowhunter-92/agentbridge` @ `f309a35cb5c3ec4164acea5ba2622dc04be6807c`.

## Problem

WaferTrust already proves a governed call crossing a real wire protocol once: the #33
HSMS / SECS-II path (`secs_equipment_sim.py` + `hsms_equipment.py`) speaks SEMI E37/E5 to a
software simulator over TCP. Semiconductor fabs also run OPC UA (IEC 62541) on equipment and
sub-fab systems, and industrial / PLC peers (the Bibin block-diff thread) think in OPC UA and
PLC writes, not SECS. A second real transport makes the governance pattern legible to that
audience and shows the kernel is protocol-agnostic: the same identity, approval, budget, and
hash-chained audit sit above a different wire.

This design adds a **real OPC UA transport** for a bounded subset of tools. A governed call
crosses an `opc.tcp` connection speaking IEC 62541 (OPC UA Binary) to a software equipment
simulator running as a separate process. The governance layer is unchanged.

## Honesty boundary (non-negotiable)

- The endpoint is a **software simulator**, not real fab equipment. No hardware exists.
- This demonstrates the **wire protocol is real**, not that any real equipment is governed.
- The simulator runs **NoSecurity on localhost**: no TLS, no application certificate, no
  message signing or encryption. asyncua logs "No signing policy available" / "No encrypting
  policy available" by design. This is a deliberate bounded-slice limit, disclosed, not a
  production OPC UA security posture. Real deployments use SignAndEncrypt + certificates.
- No production-safety, compliance, certification, or process-physics claim. It governs
  whether a tool call is authorized, not whether a setpoint is physically safe.
- No full information model, no companion specification (e.g. OPC UA for Machinery), no
  subscriptions / monitored items, no historical access, no discovery / LDS. Bounded subset.
- The third-party dependency is disclosed (LGPL-3.0-or-later, below).

## Dependency

- `asyncua==2.1.0` (PyPI), license **LGPL-3.0-or-later** (verified from package metadata:
  "GNU Lesser General Public License v3 or later"). Used as a separable pip dependency
  (imported, not vendored); WaferTrust's own code stays Apache-2.0. Disclosed in README and
  `requirements.txt`, mirroring the secsgem LGPL-2.1 disclosure.
- Transitive runtime deps pulled by asyncua: `aiosqlite`, `anyio`, `python-dateutil`, `pytz`,
  `sortedcontainers`, `typing-extensions` (and `wait-for2` only on Python < 3.12). asyncua
  requires `cryptography>=45.0.0`; the repo already pins `cryptography==50.0.2`, which
  satisfies it. No version conflict.
- Feasibility proven by three throwaway spikes (2026-11-21, mirror venv, laptop-only):
  1. async asyncua `Server` simulator subprocess + async `Client`: read Temperature=350.0,
     write Setpoint=400.0, readback=400.0, call Abort method=True, clean shutdown EXIT=0.
  2. `asyncua.sync.Client` against the async sim: read=350.0, write/readback=400.0,
     method=True, clean EXIT=0. Confirms the synchronous adapter contract is viable.
  3. `asyncua.sync.Server` in-process with a plain (non-async) method callback: read=350,
     `SetConstant(2001,400)` ack=0 and setpoint updated, `SetConstant(2001,500)` ack=1 and
     internal scrap counter incremented, clean start/stop EXIT=0. Confirms server-side
     range validation + ack codes + damage accounting work without secsgem-style thread races.
- The sync wrappers (`asyncua.sync.Client` / `Server` / `SyncNode`) run a dedicated
  `ThreadLoop` internally and expose blocking methods. `Server.start()` / `Server.stop()` and
  `Client.connect()` / `Client.disconnect()` shut down cleanly. This avoids the secsgem
  Windows reconnect-thread hazard entirely; no excepthook filter is needed.

## Architecture

The gateway injects an equipment object and calls `.dispatch(tool, arguments) -> dict`
synchronously (`fab_gateway.py:135`). We add a third implementation of that contract that
speaks OPC UA. Nothing above the boundary changes.

```
demo agent -> GovernanceGateway (UNCHANGED) -> OpcuaEquipment.dispatch(tool, args)
                                                  |  asyncua.sync.Client, opc.tcp loopback
                                                  v
                                         opcua_equipment_sim.py (separate process)
                                         asyncua.sync.Server; holds SV/EC state + methods
```

Three transport modes, selected by which equipment object is injected:
- **in-process stub** (`equipment.SecsGemEquipment`) — default, zero new deps. Unchanged.
- **HSMS wire** (`hsms_equipment.HsmsEquipment`) — #33, real SECS-II. Unchanged.
- **OPC UA wire** (`opcua_equipment.OpcuaEquipment`) — new, optional, real IEC 62541.

## Components

### `opcua_equipment_sim.py` (new)

Standalone OPC UA equipment server (software simulator). Holds the same SV/EC data model as
`equipment.py` and `secs_equipment_sim.py` so the demo narrative is consistent across transports.

- Endpoint: `opc.tcp://127.0.0.1:<port>/wafertrust/sim/`, `SecurityPolicyType.NoSecurity`.
- Namespace URI: `http://wafertrust.sim`. Object: `SimEquipment` under `Objects`.
- State (mirrors SECS sim):
  - SV `{1001 WaferCount=1250, 1002 ChamberTemp=350, 1003 ChamberPressure=100}` (Int32).
  - EC `{2001 ChamberTempSetpoint=350.0 (min 200, max 450), 2002 PressureLimit=100.0
    (min 50, max 200)}` (Double).
  - Identity variables `ModelName="WaferTrustSim"`, `SoftwareRevision="1.0"` (String).
  - `control_state="ONLINE"`, `scrapped_wafers=0`, `damage_usd=0`, `alarms=[]`.
  - `ACTIVE_LOT_WAFERS=25`, `WAFER_VALUE_USD=20_000` (same blast-radius constants as SECS sim).
- Variables are added read-only for queries; EC current values are exposed as read-only
  variables that the `SetConstant` method updates internally (the governed write path is the
  method, so range rejection and damage accounting stay server-side, mirroring EAC semantics).
- Methods (added via `obj.add_method`, plain callbacks receiving `ua.Variant` args):
  - **`SetConstant(ecid: Int32, value: Double) -> ack: Int32`** (mirrors S2F15/F16 EAC):
    if `ecid` known and `min <= value <= max`, update the EC variable + internal state, ack 0;
    else do not change the value, add an alarm, scrap `ACTIVE_LOT_WAFERS` and add
    `ACTIVE_LOT_WAFERS * WAFER_VALUE_USD` damage, ack 1. Unknown ecid -> ack 1.
  - **`ExecuteCommand(command: String) -> ack: Int32`** (mirrors S2F41/F42 HCACK):
    `ABORT` records scrap + damage, ack 0; `ONLINE`/`OFFLINE` set control state, ack 0;
    unknown command ack 1. Command is upper-cased server-side.
  - Callbacks normalize `ua.Variant` inputs via `.Value` and return `[ua.Variant(ack,
    ua.VariantType.Int32)]` (verified in spike 3).
- API:
  - `OpcuaEquipmentSim(port=4840, address="127.0.0.1")` — construct (builds server + nodes).
  - `.start()` — `server.start()`. `.stop()` — `server.stop()`.
  - `.wait_ready(timeout)` — block until the endpoint is accepting connections. Unlike the
    secsgem passive server (one-shot listener), the asyncua server keeps listening, so a
    short TCP connect probe to `(address, port)` is safe and is used to confirm readiness.
  - Runnable as `python opcua_equipment_sim.py [--port N] [--address A]` (separate process);
    prints a `listening on opc.tcp://...` ready line for the demo to wait on.
  - Importable so tests run it in-process via the sync `ThreadLoop`.
- svid/ecid -> node-name maps are module constants shared with the adapter:
  `SV_NODES = {1001:"WaferCount", 1002:"ChamberTemp", 1003:"ChamberPressure"}`,
  `EC_NODES = {2001:"ChamberTempSetpoint", 2002:"PressureLimit"}`.

### `opcua_equipment.py` (new)

Client-side adapter implementing the same synchronous `.dispatch(tool, args) -> dict` contract
as the stub and `HsmsEquipment`, using `asyncua.sync.Client`.

- `OpcuaEquipment(port=4840, address="127.0.0.1", connect_timeout=10.0)`:
  - On construction, connect the sync client (retry until `connect_timeout`), resolve the
    namespace index for `http://wafertrust.sim`, and cache the `SimEquipment` object node and
    the SV/EC variable nodes. On timeout/failure raise `OpcuaError` (fail-closed; never
    silently fall back to the stub).
  - `.close()` / context-manager (`__enter__`/`__exit__`) disconnect the client.
- `.dispatch(tool, arguments) -> dict` maps the supported subset to OPC UA services and back:
  - `get_equipment_status` -> **Read** `ModelName` + `SoftwareRevision` ->
    `{communicationState:"COMMUNICATING", mdlrn, softrev}`. `communicationState` reflects a
    live session (connected => COMMUNICATING). Same shape as the HSMS adapter; differs from
    the stub's `{communicationState, controlState, transportState}` (documented, not hidden).
  - `get_status_variable(svid)` -> **Read** the mapped SV node -> `{svid, value}`.
  - `list_status_variables()` -> **Read** all SV nodes -> `{statusVariables:[{svid, value}, ...]}`.
  - `list_equipment_constants()` -> **Read** all EC nodes -> `{equipmentConstants:[{ecid, value}, ...]}`.
  - `set_equipment_constant(ecid, value)` -> **MethodCall** `SetConstant(ecid, value)` ->
    ack 0 => `{ok:True, ecid, value}`; ack != 0 => `{ok:False, ecid, reason:"equipment rejected (ack=N)"}`.
  - `execute_command(command)` -> **MethodCall** `ExecuteCommand(command)` ->
    ack 0 => `{ok:True, command}`; else `{ok:False, command, reason:"equipment rejected (ack=N)"}`.
  - `manage_process_job`, `manage_carrier`, `get_security_status`, `list_alarms` -> **not wired**:
    raise `OpcuaError("tool not supported over OPC UA: ...")`. Documented bounded scope.
- `SUPPORTED_TOOLS` is the same six-tool subset as `hsms_equipment.py`.
- Node resolution uses browse paths `0:Objects/{ns}:SimEquipment/{ns}:<Name>`; method calls use
  `{ns}:SetConstant` / `{ns}:ExecuteCommand` on the object node (verified in spikes).
- Read values come back as native Python scalars from `SyncNode.read_value()`; writes pass
  `ua.Variant(value, ua.VariantType.Double)` where a typed write is needed. Method args are
  passed as native scalars (the sync wrapper wraps them); ack returned as a native int.
- Small private helpers (`_read_sv`, `_read_ec`, `_call_ack`) keep the mapping unit-testable.

### Data mapping note (standard OPC UA services)

Queries use the standard **Read** service on Variable nodes; governed writes/commands use the
standard **MethodCall** service so the simulator can return an ack code and enforce range +
damage accounting server-side, exactly mirroring the SECS EAC/HCACK semantics. The OPC UA
**Write** service on a writable variable was proven in spike 1 but is not used for the governed
write path here, because a bare Write carries no application ack and cannot express the
simulator's range rejection / blast-radius accounting. This is a deliberate, documented mapping
choice, not a protocol limitation. No private wire extensions; standard OPC UA Binary only.
The wafer-dollar blast-radius narrative lives in the governance budget and the in-process stub
demo; the OPC UA slice proves protocol + governance, and governance blocks out-of-range /
over-budget writes (approval + budget) before they reach the wire anyway.

### `opcua_demo.py` (new)

Demonstrates a governed call crossing the real OPC UA wire. Mirrors `secs_demo.py`.

1. Start `opcua_equipment_sim.py` as a **subprocess** on a free port; wait for the ready line.
2. Build the real `FabGovernanceGateway` (`require_verified=True`) with `OpcuaEquipment` as the
   equipment object; same budget/threshold constants as `secs_demo.py`
   (`budget_limit=600_000`, `approval_threshold=100_000`, `max_cost=750_000`).
3. Scenes (mirror `secs_demo.py`, over OPC UA): governed read logged (Read) -> approval-gated
   EC write BLOCKED -> human approves -> `SetConstant` MethodCall executes within budget ->
   budget circuit breaker denies an approved `ExecuteCommand(ABORT)` -> impostor forged call
   denied fail-closed -> export flight recorder + signed checkpoint + witness anchor
   (reuse `export_flight_recorder(HERE, "opcua")`).
4. Print the OPC UA service actually used per call (e.g. `Read ChamberTemp`,
   `MethodCall SetConstant ack=0`) so the wire path is visible. Stop the sim subprocess.
5. Honest banner: "Real OPC UA (IEC 62541) to a software simulator, NoSecurity localhost,
   not real equipment."

### Tests (`test_opcua_transport.py`, new)

- **Mapping unit tests** (no network): `SV_NODES`/`EC_NODES` cover the demo IDs; ack->result
  shaping for `set_equipment_constant` / `execute_command` (ack 0 => ok True, ack 1 => ok False);
  unsupported tool raises `OpcuaError`.
- **Loopback integration tests** (sim in-process via sync `Server` + `OpcuaEquipment` adapter on
  a free port):
  - `get_equipment_status` returns `mdlrn="WaferTrustSim"` over the wire;
  - `get_status_variable(1002)` returns 350;
  - `list_equipment_constants` returns the EC values;
  - in-range `set_equipment_constant(2001,400)` acks 0 and changes sim state to 400.0;
  - out-of-range `set_equipment_constant(2001,500)` acks 1, state unchanged, scrap incremented;
  - `execute_command("ONLINE")` acks 0; unknown command acks 1;
  - connection failure (no sim) raises `OpcuaError` fail-closed.
- **Gateway-over-wire** (reuse kernel): a governed read is audited; a write is BLOCKED pending
  approval, then approved and executes over the wire (sim EC state changes), integrity verified.
- Existing tests (`test_hardening`, `test_custody_anchor`, `test_secs_transport`) stay green and
  unchanged. `run_tests.py` MODULES gains `test_opcua_transport`.
- Tests pick a free TCP port to avoid collisions; CI runs on Ubuntu. asyncua sync `ThreadLoop`
  stops cleanly, so no reconnect-thread suppression or excepthook filter is required.

## Files touched

- Create: `opcua_equipment_sim.py`, `opcua_equipment.py`, `opcua_demo.py`,
  `test_opcua_transport.py`.
- Modify: `requirements.txt` (add `asyncua==2.1.0` + LGPL-3.0 license comment + transitive note),
  `run_tests.py` (add `test_opcua_transport` to MODULES), `README.md` (new "Real OPC UA wire
  path (optional)" section + demos table row + honesty note + `verify_export.py opcua`),
  `THREAT_MODEL.md` (OPC UA simulator endpoint + NoSecurity localhost limit + LGPL-3.0
  dependency + non-goals), `.github/workflows/tests.yml` (add an `opcua_demo.py` run step and
  `python verify_export.py opcua`).
- Unchanged: `fab_gateway.py` governance logic, kernel, `equipment.py`, `hsms_equipment.py`,
  `secs_equipment_sim.py`, `secs_demo.py`, existing demos' default behavior, `keystore.py`,
  `anchor.py`, `tsa.py`, `verify_export.py`.

## Testing / verification plan

- `python run_tests.py` all green (hardening + custody/anchor + secs + opcua).
- `python demo.py`, `python maintenance_demo.py`, `python secs_demo.py` exit 0 (unchanged).
- `python opcua_demo.py` exit 0; prints real Read / MethodCall exchanges; exports re-verify.
- `python verify_export.py audit` / `maintenance` / `secs` / `opcua` PASS.
- Verify in the isolated temp mirror against the pinned kernel before any push (local-first).

## Non-goals

No real equipment; no OPC UA security hardening (SignAndEncrypt / certificates / TLS); no
companion information model; no subscriptions / monitored items / historical access; no
discovery; no full tool mapping; no production-safety or compliance claim; no certification;
no change to the governance/trust kernel. The wire path proves the OPC UA protocol boundary is
real to a software simulator on localhost, nothing more.