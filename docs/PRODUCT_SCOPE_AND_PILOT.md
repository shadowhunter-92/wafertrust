# WaferTrust — Product Scope and Industrial Pilot Plan

Status: Product hypothesis and pilot proposal; not deployment approval or safety certification.

## Product definition

WaferTrust is a governance and evidence layer for AI-agent access to semiconductor equipment interfaces. It sits between an agent and equipment-facing integration systems, enforcing identity, policy, budget and human approval while recording verifiable evidence of the governed software interaction.

It is not a fab equipment controller, process safety system, interlock, OT firewall, SEMI compliance product or guarantee against wafer loss.

## Target buyer and users

Buyer hypotheses:
- Fab automation / manufacturing IT leadership.
- OT cybersecurity and equipment integration teams.
- Semiconductor equipment OEMs.
- Factory automation and systems integrators.

Operational users: equipment engineers, process engineers, maintenance teams, OT security and audit teams.

The first partner should be an equipment OEM or systems integrator able to provide a controlled lab and real integration path. A fab-wide deployment is not an appropriate first pilot.

## First pilot use case

Start with read-only agent assistance and approval-gated, non-hazardous maintenance workflow actions in a controlled lab.

1. Reproduce current simulator baseline.
2. Connect to vendor-provided lab endpoint with read-only permissions.
3. Validate identity, policy decisions, evidence export and independent verification.
4. Add a single explicitly approved, low-risk write only after device-owner review.
5. Compare WaferTrust records with endpoint and operator records over a defined observation period.
6. Expand only after independent review and written acceptance.

No production setpoint change, process-job execution or safety-critical operation is in scope for the first pilot.

## Product requirements

- Distinct agent, operator, administrator and witness identities.
- Strong authentication, rotation and revocation.
- Equipment/tool capability allowlists.
- Policy decision bound to exact request, equipment, operation and policy version.
- Human approval bound to exact request digest and expiry.
- Per-operation and cumulative risk budgets with explicit reset semantics.
- Destination-enforced operation IDs and replay protection.
- Independent destination readback after allowed action.
- Evidence export with independently pinned trust roots.
- Durable external witness/anchor service administered separately from execution host.
- Tenant/site/equipment isolation.
- Production-grade secure transport and certificate lifecycle.
- Deny writes when policy or device state is uncertain.
- Process safety constraints supplied and enforced by equipment owner or certified safety system, never inferred from WaferTrust authorization.

## Pilot acceptance criteria

A green unit-test suite is insufficient. Required evidence:
- Endpoint and equipment identity authenticated.
- Unauthorized, malformed, replayed, expired and over-budget actions denied before destination dispatch.
- Approval is one-time, request-bound, policy-version-bound and expires.
- Allowed actions produce independently observed destination readback.
- Duplicate requests cannot produce duplicate physical effects.
- Timeout/lost-ack recovery does not blindly replay writes.
- Audit and call journal verifiable using trust roots controlled outside execution host.
- Operator, witness and agent keys have separate custody and tested rotation/revocation.
- Transport encryption and endpoint identity verified.
- Tenant/site boundaries tested.
- Device owner signs off permitted command set and operational envelope.
- No process-safety or standards-certification claim without separate assessment.

## Commercial discovery

For each interview establish current workflow, equipment interfaces, existing access control/OT security/audit tools, owner of agent authorization and evidence, specific incident/audit/operational cost, procurement owner and budget, required standards/certifications, lab access, integration partner willingness and paid-pilot acceptance criteria.

## Positioning

WaferTrust provides agent-specific authorization, approval controls and independently verifiable action evidence across semiconductor equipment integration interfaces.

Differentiate on the combination of agent identity, delegated authority, destination enforcement and independently verifiable action evidence. Do not position as a generic OT cybersecurity replacement.
