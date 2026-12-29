# External Witness Service and Secure OPC UA — Engineering Notes

## What is implemented in this branch

### External witness reference service
- `witness_service.py` exposes a FastAPI endpoint for operator-signed audit checkpoints.
- It validates the operator checkpoint signature against a pinned public key.
- It validates the complete audit chain from genesis and verifies that the checkpoint sequence/head match the supplied history.
- It enforces monotonic per-stream sequence and continuity with the last witnessed head.
- It stores receipts in SQLite with update/delete triggers to prevent ordinary application-level mutation.
- It requires a bearer token of at least 32 characters and distinct operator/witness Ed25519 keys.

This is a reference implementation, not a hosted or independently administered service. SQLite triggers are not WORM storage; a privileged host/database administrator can alter the file or remove triggers. Production requires deployment in a separate administrative/security domain, durable append-only or WORM storage, external backups, key custody in KMS/HSM, rotation/revocation, monitoring and an independently published latest-receipt endpoint.

Example configuration:
```bash
export WAFERTRUST_WITNESS_TOKEN='<random-32+-character-secret>'
export WAFERTRUST_OPERATOR_PUBLIC_KEY='<pinned-64-character-ed25519-public-key>'
export WAFERTRUST_WITNESS_PRIVATE_KEY='<witness-private-key-hex>'
export WAFERTRUST_WITNESS_DB='/var/lib/wafertrust-witness/receipts.sqlite3'
uvicorn witness_service:app --host 0.0.0.0 --port 8090
```
The witness must be deployed separately from the system producing the audit logs. Do not put the witness private key or bearer token in the application repository, CI logs, or the same host's environment in production.

### OPC UA transport hardening
- The simulator refuses to bind a non-loopback address in NoSecurity mode.
- A certificate and private key must be supplied together to enable the simulator's Basic256Sha256 SignAndEncrypt endpoint.
- The client permits NoSecurity only for loopback addresses.
- Remote client use requires a client certificate, client private key and pinned server certificate; it configures Basic256Sha256 SignAndEncrypt.
- Certificate generation, trust-list provisioning, revocation, hostname/SAN validation, certificate rotation and interoperability with actual vendor endpoints remain deployment tasks.

Environment settings:
- Simulator: `WAFERTRUST_OPCUA_SERVER_CERT`, `WAFERTRUST_OPCUA_SERVER_KEY`
- Client: `WAFERTRUST_OPCUA_CLIENT_CERT`, `WAFERTRUST_OPCUA_CLIENT_KEY`, `WAFERTRUST_OPCUA_SERVER_CERT`

The simulator remains a software simulator. Enabling OPC UA message security does not qualify process safety or real equipment integration.

## Required verification before merge
1. Run `python run_tests.py` with the pinned AgentBridge kernel and pinned dependencies.
2. Run the OPC UA demo and all existing demos.
3. Re-verify all audit exports.
4. Add witness-service integration tests covering valid receipt, invalid operator signature, broken chain, stale sequence, same-sequence fork, chain fork, duplicate submission, unauthorized caller and concurrent submissions.
5. Test secure OPC UA handshake using generated test PKI and verify that wrong server certificates, missing client certificates and NoSecurity remote binding fail closed.
6. Have a reviewer inspect trust-root pinning, database transaction behavior and concurrency. The current reference witness endpoint should not be treated as an independent trust anchor until deployed and operated separately.

## Remaining industrial P0/P1 gates
- Destination-enforced fencing must be implemented at the final equipment/driver boundary, not merely in the gateway.
- Independent witness latest-receipt retrieval must be performed by verifiers from a separately controlled endpoint.
- Define a device-owner-approved process safety envelope: permitted setpoints, ranges, rate-of-change, cross-variable dependencies, interlocks, command allowlists and safe-state behavior.
- Validate protocol behavior with the equipment OEM/integrator in a vendor-controlled lab.
- Qualify identity lifecycle, key custody, tenant/site isolation, secure transport and operational recovery.
- No live equipment writes until device-owner safety review, lab qualification, rollback plan and formal authorization.
