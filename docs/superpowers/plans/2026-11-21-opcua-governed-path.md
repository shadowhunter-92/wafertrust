# OPC UA Governed Wire Path Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task (subagents unavailable this session; execute inline). Steps use checkbox (`- [ ]`) syntax.

**Goal:** Add a real OPC UA (IEC 62541) transport for a bounded tool subset so a governed call crosses an `opc.tcp` wire to a software simulator, with the governance kernel unchanged.

**Architecture:** A third `.dispatch(tool, args) -> dict` equipment implementation (`OpcuaEquipment`, asyncua.sync.Client) plus a software simulator (`OpcuaEquipmentSim`, asyncua.sync.Server). Queries use the OPC UA Read service; governed writes/commands use MethodCall with server-side ack codes mirroring SECS EAC/HCACK.

**Tech Stack:** Python >= 3.11, asyncua==2.1.0 (LGPL-3.0-or-later), stdlib unittest. Kernel: public agentbridge @ f309a35.

**Spec:** `docs/superpowers/specs/2026-11-21-opcua-governed-path-design.md`

## Global Constraints

- Demo repo only (`fab-governance-demo`). No AgentBridge kernel changes. Never touch `D:\qoder\ASLM EUV\agentbridge`.
- Develop + verify in the isolated mirror `C:/Users/DELL/AppData/Local/Temp/wafertrust-fix-SDZNSF/demo` against the pinned kernel; sync verified files back to the repo; local-first, push only when green and cleared.
- The mirror venv (`.../wafertrust-fix-SDZNSF/venv`) is isolated and already has asyncua 2.1.0. Do NOT modify the shared `.venv`.
- Endpoint is a SOFTWARE SIMULATOR, NoSecurity localhost. No production-safety/compliance/certification claim. No real equipment.
- Existing tests (`test_hardening`, `test_custody_anchor`, `test_secs_transport`) and demos stay green and unchanged.
- All prose dash-free (no em/en dashes); legitimate technical hyphens (opc.tcp, LGPL-3.0, SECS-II) are fine. No AI tells.
- TDD: failing test first, watch it fail, minimal code, watch it pass.

---

### Task 1: Simulator (`opcua_equipment_sim.py`)

**Files:**
- Create: `opcua_equipment_sim.py`
- Test: `test_opcua_transport.py` (SimReadPath / SimWritePath classes)

**Interfaces:**
- Produces: `OpcuaEquipmentSim(port=4840, address="127.0.0.1")` with `.start()`, `.stop()`, `.wait_ready(timeout=5.0)`, attributes `.ec` (dict ecid->value), `.sv` (dict svid->value), `.scrapped_wafers`, `.control_state`. Module constants `SV_NODES`, `EC_NODES`, `SV_MODEL`, `EC_MODEL`, `NAMESPACE_URI="http://wafertrust.sim"`, `OBJECT_NAME="SimEquipment"`.
- Methods on the object: `SetConstant(ecid:Int32, value:Double)->Int32`, `ExecuteCommand(command:String)->Int32`.

- [ ] **Step 1: Write failing loopback tests** (sim in-process + raw asyncua.sync.Client). Assert: read ChamberTemp==350; read ModelName=="WaferTrustSim"; `SetConstant(2001,400.0)` ack==0 and `sim.ec[2001]==400.0`; `SetConstant(2001,500.0)` ack==1, state unchanged, `sim.scrapped_wafers>0`; `ExecuteCommand("ONLINE")` ack==0; `ExecuteCommand("BOGUS")` ack==1. Use a free TCP port; `sim.start()`; `assertTrue(sim.wait_ready(5.0))`; tearDown `sim.stop()`.

- [ ] **Step 2: Run tests, verify they fail** (module missing). Run: `python -m unittest test_opcua_transport -v` from mirror demo. Expected: ImportError / ModuleNotFoundError.

- [ ] **Step 3: Implement the simulator.** asyncua.sync.Server; set_endpoint `opc.tcp://{address}:{port}/wafertrust/sim/`; set_security_policy([ua.SecurityPolicyType.NoSecurity]); register_namespace(NAMESPACE_URI); add_object SimEquipment; add read-only variables (ModelName, SoftwareRevision, SV nodes Int32, EC nodes Double); add_method SetConstant/ExecuteCommand with plain callbacks normalizing `ua.Variant.Value`, range check against EC_MODEL, update EC variable + `.ec` on accept, scrap/damage/alarm on reject, return `[ua.Variant(ack, ua.VariantType.Int32)]`. `.start()`/`.stop()` wrap server.start/stop. `.wait_ready` TCP connect probe loop. `__main__` argparse runs standalone, prints `listening on opc.tcp://...` ready line, sleeps until KeyboardInterrupt.

- [ ] **Step 4: Run tests, verify pass.** Expected: SimReadPath/SimWritePath green, clean exit.

### Task 2: Adapter (`opcua_equipment.py`)

**Files:**
- Create: `opcua_equipment.py`
- Test: `test_opcua_transport.py` (AdapterLoopback / AdapterFailClosed / MappingUnits)

**Interfaces:**
- Consumes: `OpcuaEquipmentSim`, `SV_NODES`, `EC_NODES`, `NAMESPACE_URI`, `OBJECT_NAME`.
- Produces: `OpcuaEquipment(port=4840, address="127.0.0.1", connect_timeout=10.0)` with sync `.dispatch(tool, arguments)->dict`, `.close()`, context manager. `OpcuaError(RuntimeError)`. `SUPPORTED_TOOLS` (six-tool subset). Result shapes identical to `hsms_equipment.py`.

- [ ] **Step 1: Write failing adapter tests.** Loopback (sim in-process + adapter): `dispatch("get_equipment_status",{})["mdlrn"]=="WaferTrustSim"`; `dispatch("get_status_variable",{"svid":1002})=={"svid":1002,"value":350}`; `dispatch("list_equipment_constants",{})["equipmentConstants"]` matches sim.ec; in-range set returns `{"ok":True,"ecid":2001,"value":400.0}` and sim.ec changes; out-of-range set `ok False`; `execute_command("ONLINE")=={"ok":True,"command":"ONLINE"}`; unsupported tool raises OpcuaError. FailClosed: `OpcuaEquipment(port=free_port(), connect_timeout=1.0)` raises OpcuaError. MappingUnits: ack shaping helpers.

- [ ] **Step 2: Run, verify fail** (module missing).

- [ ] **Step 3: Implement adapter.** asyncua.sync.Client; connect retry loop until connect_timeout else OpcuaError; get_namespace_index; resolve object node via `client.nodes.root.get_child(f"0:Objects/{ns}:SimEquipment")`; cache SV/EC variable nodes via `obj.get_child(f"{ns}:{name}")`. `.dispatch` routes to `_t_*` methods: reads via `node.read_value()`; set/command via `obj.call_method(f"{ns}:SetConstant", ecid, value)` / `ExecuteCommand`, ack int -> ok/reason. Unsupported -> OpcuaError. `.close()` disconnect. Helpers `_read_sv`, `_read_ec`, `_ack_result`.

- [ ] **Step 4: Run, verify pass.**

### Task 3: Gateway over wire + demo (`opcua_demo.py`)

**Files:**
- Create: `opcua_demo.py`
- Test: `test_opcua_transport.py` (GatewayOverWire)

**Interfaces:**
- Consumes: `FabGovernanceGateway`, `OpcuaEquipment`, `OpcuaEquipmentSim`, `anchor`, `AuditLog`.
- Produces: `opcua_demo.py` runnable (`python opcua_demo.py`), exports flight recorder prefix `opcua`.

- [ ] **Step 1: Write failing GatewayOverWire tests** (mirror test_secs_transport): governed read audited (`verify_integrity()` True, result mdlrn WaferTrustSim); write BLOCKED needs_approval, approve, retry with operation_id executes over wire (sim.ec[2001]==400.0), integrity True. tearDown closes gw store + sim + adapter + tmpdir.

- [ ] **Step 2: Run, verify fail** (demo missing / gateway test red until adapter+sim wired — should already pass from Tasks 1-2; confirm).

- [ ] **Step 3: Implement `opcua_demo.py`** mirroring `secs_demo.py`: free_port, start_sim subprocess waiting for "listening" line, OpcuaEquipment, FabGovernanceGateway(budget_limit=600_000, approval_threshold=100_000, max_cost=750_000, db_path=opcua-governance.sqlite3), six scenes (read, blocked write, approve+execute, budget breaker on ABORT, impostor forged denied, export+verify), print OPC UA service per call, honest banner, terminate sim.

- [ ] **Step 4: Run demo + gateway tests, verify pass.** `python opcua_demo.py` exit 0; `python verify_export.py opcua` PASS.

### Task 4: Wiring (requirements, runner, CI, docs)

**Files:**
- Modify: `requirements.txt`, `run_tests.py`, `.github/workflows/tests.yml`, `README.md`, `THREAT_MODEL.md`

- [ ] **Step 1:** `requirements.txt`: add asyncua==2.1.0 block with LGPL-3.0-or-later disclosure + transitive deps note + cryptography>=45 satisfied by 50.0.2.
- [ ] **Step 2:** `run_tests.py`: MODULES += "test_opcua_transport".
- [ ] **Step 3:** CI `tests.yml`: add "Run real OPC UA demo" step (`python opcua_demo.py`) and `python verify_export.py opcua` to the re-verify block.
- [ ] **Step 4:** `README.md`: new "Real OPC UA wire path (optional)" section, demos table row, honesty note (NoSecurity localhost, software simulator), artifacts bullet for opcua export, `verify_export.py opcua` in verify block.
- [ ] **Step 5:** `THREAT_MODEL.md`: OPC UA simulator endpoint, NoSecurity localhost limit, LGPL-3.0 dependency, non-goals.
- [ ] **Step 6:** Run `python run_tests.py` full suite green; run all four demos exit 0; verify_export audit/maintenance/secs/opcua PASS.

### Task 5: Sync + verify + push

- [ ] **Step 1:** Confirm mirror full suite + demos + exports green against pinned kernel.
- [ ] **Step 2:** Sync verified new/modified files mirror -> repo. Review `git diff` (no secrets, no kernel/agentbridge changes, dash-free prose).
- [ ] **Step 3:** Generate fresh opcua export evidence in repo (run opcua_demo.py from repo with mirror venv python or repo venv) and commit opcua-flight-recorder.jsonl / opcua-checkpoint.json / opcua-witness.json / opcua-anchor.json / opcua-call-journal.jsonl alongside code, mirroring the secs evidence commit.
- [ ] **Step 4:** Commit (dash-free message), push when green and cleared, confirm CI run success.