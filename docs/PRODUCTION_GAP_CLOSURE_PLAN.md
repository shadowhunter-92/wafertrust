# WaferTrust — Production Gap Closure Plan

Baseline: engineering alpha using local software simulators. This plan defines evidence required before external or real-equipment pilot.

## P0 — Close before production equipment connection

### P0.1 Destination-enforced fencing
- Define operation identity and fencing-token semantics at final dispatch boundary.
- Destination rejects stale epochs, duplicate operation IDs and unauthorized retries.
- Prove stale gateway cannot dispatch after lease expiry or leadership change.
- Test timeout-after-acceptance and lost acknowledgement without duplicate physical effect.

Evidence: destination-side simulator counters/readback, then OEM lab endpoint with vendor approval.

### P0.2 Independent trust-root custody
- Move witness signing and checkpoint anchoring to independently administered service.
- Pin operator and witness public keys outside execution host.
- Define rotation, revocation, recovery and compromise response.
- Publish immutable evidence to separately controlled append-only storage.
- Document TSA assumptions; do not call a service qualified without evidence.

Evidence: host-compromise simulation cannot silently rewrite accepted history.

### P0.3 Production transport and endpoint identity
- HSMS/SECS-II: network segmentation, authenticated endpoint identity, secure tunnel or compensating controls, timeout/reconnect behavior and session-state tests.
- OPC UA: secure application certificates, signed/encrypted message security policy, trust-list lifecycle and rejection of NoSecurity in production configuration.
- Verify endpoint identity and certificate rotation.
- Ensure simulator-only insecure profiles cannot be enabled in production mode.

Evidence: negative tests for untrusted, expired, wrong-host and revoked certificates; packet/config review.

### P0.4 Safety boundary and command constraints
- Establish device-owner command allowlist and per-tool schema.
- Define hard range limits, rate-of-change constraints, inter-variable dependencies and equipment-state preconditions where applicable.
- Keep safety interlocks and certified safety functions in equipment/control system; WaferTrust is not a replacement.
- Deny writes if safety data is stale, unavailable or inconsistent.
- Define safe fallback and emergency-stop ownership.

Evidence: reviewed safety requirements and fault-injection tests with equipment owner. Unit tests alone cannot establish safety.

### P0.5 Tenant/site isolation and service boundary
- Define tenant, site, tool and agent ownership.
- Authenticate every external request and authorize all reads/writes.
- Separate key material, audit stores, configuration and export permissions by tenant.
- Audit administrative actions.

Evidence: cross-tenant/site denial tests and independent architecture review.

## P1 — Operational qualification

- Durable operation state and crash recovery.
- Backpressure, queue limits, rate limiting and load shedding.
- HA/failover with fencing, measured RPO/RTO and no duplicate dispatch.
- Backup/restore and disaster recovery drills.
- Metrics, alerts and incident response.
- Signed reproducible release artifacts, SBOM and dependency scanning.
- Key lifecycle automation.
- Long-duration soak, latency and load testing.
- Support/maintenance process.
- Vendor-approved integration matrix across equipment models and firmware.

## P2 — Interoperability and scale

- Additional SECS/GEM and OPC UA profiles.
- EDA/Interface A data integration where useful.
- MCP and A2A framework interoperability.
- Policy portability and version migration.
- Multi-site evidence aggregation with site-local control.
- Independent verifier tooling and customer export APIs.
- Production-shaped performance qualification.

## Evidence matrix

| Capability | Current evidence | Required next evidence |
|---|---|---|
| Caller proof | Ed25519 request-bound proof in simulator | External identity lifecycle and revocation |
| Policy/approval | AgentBridge gateway tests | Operator roles, policy governance and audited changes |
| Budgets | Illustrative wafer-dollar budgets | Device-owner risk model, lifecycle and reset semantics |
| Audit | Hash-chain and signed checkpoints | Independent custody and external append-only anchor |
| Witness | Separate key in same-host demo | Independently administered witness service |
| HSMS | Protocol to localhost simulator | Vendor lab device, secure network and recovery tests |
| OPC UA | Protocol to localhost simulator using NoSecurity | Secure certificates, signing/encryption and rejection of insecure mode |
| Safety | Explicitly absent | Device-owner safety envelope and separate safety-case review |
| Multi-tenancy | Not provided | Tenant/site isolation tests |
| Physical effect | Simulator readback | Independent destination evidence on approved lab hardware |

## Release gates

- Engineering alpha: simulator demonstrations and tests; no production claims.
- Partner lab pilot: P0 controls appropriate to lab endpoint, vendor permission, written scope and independent review.
- Production candidate: P0/P1 evidence, security assessment, resilience qualification and device-owner acceptance.
- Production deployment: customer-specific safety, cybersecurity, integration and contractual approvals. CI passing is not deployment qualification.
