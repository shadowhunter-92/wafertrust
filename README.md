# WaferTrust

[![tests](https://github.com/shadowhunter-92/wafertrust/actions/workflows/tests.yml/badge.svg)](https://github.com/shadowhunter-92/wafertrust/actions/workflows/tests.yml)

**The trust layer for every wafer.** A neutral governance prototype for AI agents that act on
semiconductor fab equipment — fail-closed Ed25519 caller authentication, a read-only "flight
recorder" with a signed checkpoint, approval-gated writes, and illustrative wafer-dollar risk
budgets. Built on the [AgentBridge](https://github.com/shadowhunter-92/agentbridge) trust kernel.

## The gap

A device-status report is not an agent-action audit trail. SEMI E191 reports
computing-device status, rather than authorizing or recording AI-agent tool calls.
In our simulator, one direct out-of-range setpoint change scraps a 25-wafer lot
(**~$500,000**, assuming $20,000 per wafer). The simulated E191-style report includes
an illustrative `agentAudit = 'none'` extension; this is not a real E191 field.

WaferTrust demonstrates a gateway between an agent and a simulated SECS/GEM equipment
boundary: read calls are logged, and writes require approval and sufficient configured budget.

## What the prototype demonstrates

- **Fail-closed caller authentication.** Every call must carry an Ed25519 signature over a
  canonical payload binding agent ID, nonce and exact request. An operator-owned capability
  allowlist applies on top of registered identity.
- **Wafer-dollar risk budgets.** Writes carry fixed illustrative costs; cumulative budget and
  per-call cap apply even after approval. These are not live lot-value estimates.
- **Hash-chained flight recorder.** Audit entries, signed checkpoints and exported evidence can
  be re-verified. A checkpoint authenticates its signer's statement, not independent custody or
  the equipment's actual outcome.
- **Call journal.** Exact arguments/outcomes are bound to audit entries and operator-signed journal checkpoint.
- **Optional durable keys and anchors.** Encrypted local keystore, separate witness key and optional
  RFC 3161 timestamp are stepping stones, not HSM custody or qualified independent anchoring.
- **Fab-first MCP-wire integration.** Optional HSMS/SECS-II and OPC UA paths connect to software
  equipment simulators, not production fab equipment.
- **Real AgentBridge governance kernel.** Policy, budgets, approvals and audit are enforced through
  the actual GovernanceGateway.

The focus is semiconductor workflows and wafer-dollar cost accounting, not a claim that
SECS/GEM governance is otherwise absent. It governs tool access, not process physics: there is
no live interlock, rate-of-change or cross-tag safety-envelope model.

## What it shows

Same simulated equipment, same demo agent — two outcomes:

- **Ungoverned:** a direct out-of-range simulator call causes a simulated lot loss.
- **Governed:** reads are logged; a setpoint write waits for human approval; a budget is enforced;
  impostor identity is denied; exported evidence re-verifies.

This demonstrates authentication, approval and budget enforcement, not detection of unsafe
setpoints or a guarantee of preventing real wafer losses.

## Architecture

The gateway is a thin fab-semantics wrapper; trust decisions are made by AgentBridge's real kernel.
Every call — allowed or denied — is appended to the hash-chained audit.

```mermaid
flowchart TD
    A["Demo agent"] --> G["WaferTrust governed call"]
    G --> K["AgentBridge GovernanceGateway"]
    K --> ID["Identity and Ed25519 verification"]
    ID --> POL["Policy and capability checks"]
    POL --> BUD["Budget enforcement"]
    BUD --> APP["Human approval"]
    APP --> EQ["Equipment simulator"]
    APP --> DENY["Denied / approval required"]
    EQ --> AUD["Audit and evidence export"]
    AUD --> VER["Standalone verifier"]
```

## Durable keys and anchored checkpoints

The demos generate fresh keys by default. Optional encrypted keystore persists keys on the same host;
this is not an HSM or remote key manager. The independent witness key is also local in the demo;
this is not independent custody. Optional FreeTSA is not a qualified timestamp authority.
Never commit keystores or private keys.

Verify exports with independently pinned trust roots:

```bash
python verify_export.py audit --operator-key "$OPERATOR_PUB_HEX" --witness-key "$WITNESS_PUB_HEX"
```

## SEMI alignment

Conceptual alignment only, not compliance or certification. Simulator demonstrations do not establish
conformance with SEMI standards or production security.

## Status and non-claims

Engineering alpha. The equipment/maintenance systems are laptop-only simulator stubs, with no real fab
hardware. OPC UA simulator security configuration is not production hardened. No process safety,
physical interlock, HSM-grade custody, independent witness custody, production key lifecycle,
multi-tenant isolation, hardware qualification or standards certification is claimed.

A real integration requires an actual equipment connector, secure transport and endpoint identity,
independently administered evidence anchoring, device-owner-approved safety constraints, key custody,
resilience testing and deployment-specific risk policies.

## Expanded product and engineering plans

The following documents define target requirements and evidence gates. They do not mean the controls
are already implemented.

- [Product Scope and Industrial Pilot Plan](docs/PRODUCT_SCOPE_AND_PILOT.md)
- [Production Gap Closure Plan](docs/PRODUCTION_GAP_CLOSURE_PLAN.md)
- [Safety Boundary and Threat Model Addendum](docs/SAFETY_BOUNDARY_AND_THREAT_MODEL_ADDENDUM.md)
- [Existing Threat Model](THREAT_MODEL.md)

## Looking for

Independent critique and design partners — fab automation / OT-security practitioners and maintainers
of SECS/GEM and OPC UA agent bridges — to pressure-test the risk model and integration boundary.

## License

WaferTrust is licensed under the [Apache License 2.0](LICENSE).
Copyright 2026 Haider Ali. Built on AgentBridge (Apache-2.0).
