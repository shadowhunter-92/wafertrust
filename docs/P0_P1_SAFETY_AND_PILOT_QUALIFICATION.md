# WaferTrust — P0/P1 Safety and Pilot Qualification

Status: engineering and acceptance plan. Existing equipment transports are simulators/lab-facing adapters, not qualified fab control.

## Mission and non-goals

WaferTrust is an independent governance/evidence layer for AI agents operating through industrial equipment interfaces. It does not replace equipment controllers, safety PLCs, MES, EAP, fab automation or device-owner safety systems. It must never be the sole safety control.

## P0 — Destination-enforced fencing

Gateway checks are insufficient. The final command receiver/equipment adapter must atomically validate authority and fencing token with the effect.

Required protocol:
- Bind principal, site, tool, target, exact parameters, approval and unique operation ID.
- Use a monotonic fencing epoch from an authority service.
- Enforce lease expiry with bounded clock assumptions and fail-closed behavior.
- Bind request hash to command, parameters, operation, agent, tenant and approval.
- Atomically compare epoch, claim operation and record effect/result at destination.
- Reject stale epoch, replay, payload mismatch, revoked authority, duplicate ID and unauthorized tenant.
- Preserve UNKNOWN on lost ACK; resolve by authoritative readback, never retry ambiguous physical action.

If equipment cannot implement atomic fencing, do not expose autonomous writes. Keep read-only or require OEM-provided interlock/adapter with independently validated semantics. Gateway token or database lock is not destination fencing.

## P0 — Independent witness custody

The repository witness API is a reference implementation. Deploy outside the application operator's administrative domain.

Production requirements:
- Dedicated cloud account/project and separate identity administrators.
- KMS/HSM-generated witness key; non-exportable where supported.
- Independent pinned operator/witness keys, rotation/revocation ceremony and emergency revocation.
- WORM/object-lock storage with retention/legal hold and independent backup.
- TLS/mTLS, workload identity, network allowlist, rate limits and monitoring.
- Signed receipt binds stream, sequence, head, prior witnessed head, timestamp, witness key ID and schema.
- Independent verifier retrieves latest receipt directly and validates continuity.
- Monitor gaps, stale heartbeat, forks, sequence rollback and key changes.
- Restore/key-loss drills. SQLite triggers are not WORM or independent custody.

## P0 — Secure OPC UA

Require SignAndEncrypt and certificate authentication remotely. Validate application URI, hostname/SAN, issuer chain, validity, trust list and revocation. Never silently downgrade. Pin server identity; use least-privilege client identity. Rotate certs and test expiry, revocation, wrong cert, MITM and trust-service outage. Keep NoSecurity loopback-only for simulator tests. Qualify OEM server compatibility before lab pilot.

## P0 — Process safety envelope

The equipment owner/OEM must provide and approve the safety model. Per command/equipment model define:
- Allowlisted commands and equipment states.
- Per-tag min/max, units and precision.
- Rate-of-change/ramp constraints and dwell times.
- Cross-variable constraints and recipe dependencies.
- Lot/wafer/carrier context and authorization.
- Controller/PLC interlocks and safe-state behavior.
- Preconditions, postconditions, readback and timeout semantics.
- Human approval and dual control for critical actions.
- Safe compensating action only where OEM approves.
- Missing, stale or contradictory state blocks writes.

## P1 — Multi-tenant and operational hardening

Site/fab/equipment namespace isolation; separate identities and credentials per site; per-site policy/budgets/approvals/audit/witness streams; least privilege and egress allowlists; bounded queues/backpressure; durable operation state and UNKNOWN recovery; backups, measured RPO/RTO, monitoring, alerting and incident response; independent evidence verification.

## Protocol qualification

SECS/GEM/HSMS tests: session/reconnect, timeout, SxFy sequencing, alarms/events, remote command response, malformed messages, session loss, duplicates/reordering and offline transitions. Confirm vendor-specific GEM behavior and relevant E30/E37/E5/E87/E90/E94 mappings. Protocol ACK is not process outcome.

OPC UA tests: secure endpoint discovery, certs/trust, user identity, read/write permissions, method calls, session renewal, subscription loss, reconnect, endpoint restart, NodeIds, data types, engineering units, status codes and OEM method semantics.

A simulator pass does not establish equipment interoperability or process safety.

## Vendor-controlled lab pilot

1. Read-only connection to vendor test system.
2. Map equipment identity, tags, units, commands, alarms and state model.
3. Validate policy mapping and audit completeness.
4. Exercise denied, stale, revoked, malformed and duplicate requests.
5. Test destination fencing or disable writes.
6. Test secure transport and certificate lifecycle.
7. Only after OEM/site safety approval, test bounded non-production writes under operator supervision.
8. Collect independent readback, witness receipts and signed report.

No production wafer lots or real equipment writes until written owner approval, safety review, rollback plan and independent qualification.

## Acceptance evidence

Every item needs requirement ID/owner, exact commit/build/config, test environment and protocol version, raw logs and inputs, independent readback, reviewer/sign-off, deviations and revalidation date. CI only qualifies tested software behavior.

## WaferTrust–AgentBridge boundary

AgentBridge owns identity, policy, approval, budgets, operation state and reusable evidence contracts. WaferTrust owns equipment semantics, site/equipment mapping, protocol adapters and OEM-approved safety envelope. Fencing must be enforced at final equipment boundary, not assumed from gateway. Do not fork the AgentBridge kernel.

## Open gates

- [ ] Separate witness deployment with KMS/HSM and WORM.
- [ ] Independent remote latest-receipt verification.
- [ ] Destination fencing at final equipment boundary.
- [ ] OEM-approved process safety envelope/interlocks.
- [ ] Secure OPC UA certificate lifecycle and OEM interoperability.
- [ ] Multi-tenant/site isolation and identity lifecycle.
- [ ] Vendor lab qualification for SECS/GEM and OPC UA.
- [ ] Fault, partition, restart, lost-ACK and RPO/RTO tests.
- [ ] Independent OT security and functional safety review.
- [ ] Design partner and signed pilot acceptance.

## No-go conditions

No writes if destination fencing is absent; equipment state is stale; certificate validation fails; process envelope is missing; approval is absent/stale; required witness is unavailable; readback is ambiguous; tenant/site identity is uncertain; or device owner has not approved the test.

No production control claim is made by this repository.
