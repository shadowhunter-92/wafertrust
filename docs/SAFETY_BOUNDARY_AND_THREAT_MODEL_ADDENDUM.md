# WaferTrust — Safety Boundary and Threat Model Addendum

This document supplements THREAT_MODEL.md. It does not claim missing controls have been implemented.

## Authorization is not process safety

WaferTrust may decide whether a caller is authorized to request a tool operation. That does not establish whether a process setpoint is safe for wafer, equipment, operator or facility.

Responsibilities remain distinct:
- Agent authorization: who may request an operation?
- Operational policy: is this tool/action/parameter allowed under approved policy?
- Equipment interlocks: will equipment reject unsafe state or command?
- Process safety: does the action satisfy process-specific constraints and hazard controls?
- Physical outcome: what did equipment actually do, independently observed?
- Evidence custody: can an external reviewer trust the record was not rewritten?

A passing authorization decision is not a safety approval.

## Threat scenarios

- Compromised agent, operator, administrator or witness key.
- Witness service compromise or collusion.
- Stale policy or equipment state.
- Duplicate operation after timeout.
- Delayed/reordered HSMS or OPC UA responses.
- Network partition while write is in flight.
- Gateway failover with old leader still able to dispatch.
- Malformed tool arguments or capability escalation.
- Cross-tenant/site identifier substitution.
- Evidence truncation, rollback or anchor withholding.
- Clock drift and timestamp ambiguity.
- Simulator-to-device semantic mismatch.
- Firmware/equipment profile drift.
- Unsafe but authorized parameter values.
- Operator approval fatigue or phishing.

## Required controls

- Deny by default; exact capability and parameter schemas.
- Bind approvals to immutable operation digest, destination, tool, arguments, agent, policy version and expiry.
- Enforce fencing at destination, not only gateway.
- Keep independent trust roots outside execution host.
- Reconcile uncertain writes through destination readback before retry.
- Require device-owner safety envelope and interlock ownership.
- Use secure transport with verified endpoint identity.
- Record policy/configuration version with each decision.
- Two-person approval for high-impact actions where customer policy requires it.
- Preserve original events; add correction events rather than rewriting history.

## Lab validation sequence

1. Run simulator tests and independently verify exports.
2. Connect to vendor-provided non-production endpoint in read-only mode.
3. Validate device identity, protocol lifecycle, event ordering and evidence capture.
4. Test expired credentials, wrong certificates, replayed IDs and unavailable witness service.
5. Obtain device-owner review of command semantics and safety constraints.
6. Only then consider one low-risk write under explicit lab procedure and direct operator observation.
7. Compare WaferTrust evidence to endpoint logs and independent measurements.
8. Document deviations and stop conditions.

## Mandatory stop conditions

Deny writes if device identity/certificate validation fails; policy is unknown/stale; approval is absent, expired or mismatched; destination state/readback is unavailable or contradictory; operation ID/fencing epoch is stale or duplicated; budget or device-owner safety constraints are exceeded; evidence integrity cannot be met; or equipment leaves the approved pilot envelope.

## Non-claims

This is a threat-analysis and test-planning document. It does not add process interlocks, secure transport, independent custody, production key management, multi-tenancy, hardware qualification or standards certification to code.
