"""Independently verify an exported WaferTrust flight recorder.

No simulator, no gateway, no private keys — just the exported files and the
public AgentBridge kernel:

    python verify_export.py audit          # or: maintenance
    python verify_export.py audit /path/to/exported/files
    python verify_export.py audit --operator-key HEX --witness-key HEX

Checks the hash chain from genesis, the Ed25519 checkpoint signature, that the
checkpoint matches the chain head, that the operator signed journal checkpoint
matches the exact journal bytes and audit head, and that every call-journal
record is bound to a real audit entry. When a witness envelope is present it also verifies the
independent-witness anchor, and when a TSA token is present it verifies the
RFC 3161 time anchor (locally, no network).

Trust roots: pass --operator-key and --witness-key to pin the expected public
keys for genuinely independent verification. Without them the witness check
falls back to the keys carried in the export itself — that is self-consistency
only, not independent pinning, and a WARNING is printed. Exits 0 on PASS, 1 on FAIL.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_AGENTBRIDGE = os.path.join(os.path.dirname(_HERE), "agentbridge")
if _AGENTBRIDGE not in sys.path:
    sys.path.insert(0, _AGENTBRIDGE)

from src.governance import AgentIdentity, AuditLog  # noqa: E402
import anchor  # noqa: E402
from tsa import TsaClient, TSA_AVAILABLE, TsaError  # noqa: E402


OPCUA_EVIDENCE_SCOPE = (
    "Real OPC UA Binary to a localhost software simulator running NoSecurity."
)
OPCUA_EVIDENCE_LIMITATIONS = (
    "This summary is not a signed audit entry. Verify the linked export and journal.",
    "Method counters are client writable simulator diagnostics read through governed "
    "OPC UA Read calls, not attestation.",
    "The simulator is not real equipment and this is not a production safety claim.",
    "The witness runs on the same host and is not independent custody.",
)


def _sha256(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def _counter_map(value):
    return (isinstance(value, dict)
            and set(value) == {"setConstant", "executeCommand"}
            and all(isinstance(item, int) and not isinstance(item, bool) and item >= 0
                    for item in value.values()))


def _sequence_number(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _verify_journal_checkpoint(path, journal_path, checkpoint, operator_key):
    with open(path, encoding="utf-8") as fh:
        manifest = json.load(fh)
    fields = {"schema", "journal_file", "journal_sha256", "journal_entries",
              "audit_seq", "head_hash", "algo", "public_key_hex", "signature_hex"}
    if not isinstance(manifest, dict) or set(manifest) != fields:
        raise ValueError("journal checkpoint field mismatch")
    if manifest["schema"] != "wafertrust.journal-checkpoint.v1":
        raise ValueError("unknown journal checkpoint schema")
    if manifest["journal_file"] != os.path.basename(journal_path):
        raise ValueError("journal checkpoint filename mismatch")
    if manifest["journal_sha256"] != _sha256(journal_path):
        raise ValueError("journal checkpoint hash mismatch")
    if (not _sequence_number(manifest["journal_entries"])
            or not _sequence_number(manifest["audit_seq"])
            or manifest["audit_seq"] != checkpoint["seq"]
            or manifest["head_hash"] != checkpoint["head_hash"]):
        raise ValueError("journal checkpoint audit head mismatch")
    expected_key = operator_key if operator_key is not None else checkpoint["public_key_hex"]
    if manifest["algo"] != "ed25519" or manifest["public_key_hex"] != expected_key:
        raise ValueError("journal checkpoint operator key mismatch")
    signature = bytes.fromhex(manifest["signature_hex"])
    if len(signature) != 64:
        raise ValueError("journal checkpoint signature length mismatch")
    return AgentIdentity("operator", expected_key).verify(
        anchor.journal_checkpoint_payload(manifest), signature)


def _verify_journal_link(link, by_seq, by_journal_seq, label):
    if not isinstance(link, dict):
        raise ValueError(f"{label} is missing")
    seq = link.get("audit_seq")
    journal_seq = link.get("journal_seq")
    if not _sequence_number(seq) or not _sequence_number(journal_seq) or seq != journal_seq:
        raise ValueError(f"{label} sequence mismatch")
    operation_id = link.get("operation_id")
    entry_hash = link.get("entry_hash")
    if not isinstance(operation_id, str) or not operation_id or not isinstance(entry_hash, str):
        raise ValueError(f"{label} identity mismatch")
    audit = by_seq.get(seq)
    journal_record = by_journal_seq.get(journal_seq)
    if (audit is None or journal_record is None
            or audit["entry_hash"] != entry_hash
            or journal_record["entry_hash"] != entry_hash
            or journal_record["operation_id"] != operation_id):
        raise ValueError(f"{label} does not match the audit and journal")
    return journal_record, audit


def _verify_observation(link, counts, by_seq, by_journal_seq, label):
    journal_record, audit = _verify_journal_link(link, by_seq, by_journal_seq, label)
    if (journal_record["wire"]["params"]["name"] != "get_equipment_status"
            or journal_record["allowed"] is not True
            or audit["capability"] != "get_equipment_status"
            or audit["decision"] != "allow"
            or not _counter_map(counts)
            or journal_record["result"].get("methodCalls") != counts):
        raise ValueError(f"{label} is not the linked governed status observation")
    return journal_record, audit, audit["seq"]


def verify_wire_evidence(stem, directory, records, journal):
    path = os.path.join(directory, f"{stem}-wire-evidence.json")
    if not os.path.exists(path):
        if stem == "opcua":
            print("  OPC UA wire evidence: False (required evidence file missing)")
            return False
        return True
    try:
        with open(path, encoding="utf-8") as fh:
            evidence = json.load(fh)
        if evidence.get("schema") != "wafertrust.opcua-wire-evidence.v1":
            raise ValueError("unknown evidence schema")
        if evidence.get("derived_summary") is not True:
            raise ValueError("evidence is not marked as a derived summary")
        if evidence.get("scope") != OPCUA_EVIDENCE_SCOPE:
            raise ValueError("evidence scope mismatch")
        if evidence.get("limitations") != list(OPCUA_EVIDENCE_LIMITATIONS):
            raise ValueError("evidence limitations mismatch")

        source_names = {
            "jsonl": f"{stem}-flight-recorder.jsonl",
            "checkpoint": f"{stem}-checkpoint.json",
            "journal": f"{stem}-call-journal.jsonl",
            "journal_checkpoint": f"{stem}-journal-checkpoint.json",
            "witness": f"{stem}-witness.json",
            "anchor": f"{stem}-anchor.json",
        }
        sources = evidence.get("source_files")
        if not isinstance(sources, dict) or set(sources) != set(source_names):
            raise ValueError("source file set mismatch")
        for key, filename in source_names.items():
            source = sources[key]
            if not isinstance(source, dict) or source.get("file") != filename:
                raise ValueError(f"source filename mismatch: {key}")
            if source.get("sha256") != _sha256(os.path.join(directory, filename)):
                raise ValueError(f"source hash mismatch: {key}")

        by_seq = {record["seq"]: record for record in records}
        by_journal_seq = {record["seq"]: record for record in journal}
        if len(by_seq) != len(records) or len(by_journal_seq) != len(journal):
            raise ValueError("duplicate audit or journal sequence")
        services = {"set_equipment_constant": ("MethodCall:SetConstant", "setConstant"),
                    "execute_command": ("MethodCall:ExecuteCommand", "executeCommand")}
        cases = evidence.get("cases")
        if not isinstance(cases, list) or not cases:
            raise ValueError("no evidence cases")
        case_ids = set()
        action_sequences = set()
        case_operations = {}
        previous_after = None
        previous_case = None
        previous_journal = None
        last_action_seq = -1
        for case in cases:
            case_id = case["case_id"]
            if case_id in case_ids:
                raise ValueError("duplicate case id")
            case_ids.add(case_id)
            journal_record, audit = _verify_journal_link(
                case, by_seq, by_journal_seq, f"action link: {case_id}")
            seq = audit["seq"]
            if seq in action_sequences:
                raise ValueError(f"reused action sequence: {case_id}")
            if seq <= last_action_seq:
                raise ValueError(f"cases are not in action order: {case_id}")
            action_sequences.add(seq)
            last_action_seq = seq
            tool = case["bridge"]["tool"]
            service, counter = services[tool]
            if (audit["capability"] != tool
                    or journal_record["wire"]["params"]["name"] != tool
                    or case["bridge"]["opcua"] != service):
                raise ValueError(f"tool mapping mismatch: {case_id}")
            if (journal_record["allowed"] != case["gateway"]["executed"]
                    or journal_record["reason"] != case["gateway"]["reason"]
                    or journal_record["result"] != case["bridge"]["result"]):
                raise ValueError(f"journal outcome mismatch: {case_id}")

            simulator = case["simulator"]
            before = simulator["before"]
            after = simulator["after"]
            before_link = simulator["before_observation"]
            after_link = simulator["after_observation"]
            _, _, before_seq = _verify_observation(
                before_link, before, by_seq, by_journal_seq,
                f"before observation: {case_id}")
            _, _, after_seq = _verify_observation(
                after_link, after, by_seq, by_journal_seq,
                f"after observation: {case_id}")
            if not before_seq < seq < after_seq:
                raise ValueError(f"observation chronology mismatch: {case_id}")
            if previous_after is not None and previous_after != (before_link, before):
                raise ValueError(f"observation continuity mismatch: {case_id}")
            for middle_seq in range(before_seq + 1, after_seq):
                middle_journal = by_journal_seq.get(middle_seq)
                middle_audit = by_seq.get(middle_seq)
                if middle_journal is None or middle_audit is None:
                    raise ValueError(f"unlinked call inside case interval: {case_id}")
                if (middle_audit["decision"] == "allow"
                        and middle_audit["capability"] in services
                        and middle_seq != seq):
                    raise ValueError(f"unrelated method dispatch inside case: {case_id}")

            if (simulator["method"] != counter
                    or not _counter_map(before) or not _counter_map(after)):
                raise ValueError(f"counter shape mismatch: {case_id}")
            delta = simulator["method_calls_for_operation"]
            if (not isinstance(delta, int) or isinstance(delta, bool) or delta < 0
                    or delta != after[counter] - before[counter]):
                raise ValueError(f"counter delta mismatch: {case_id}")

            final = case["gateway"]["final"]
            prior_operation = case_operations.get(case["operation_id"])
            if prior_operation is not None:
                prior_case, prior_journal = prior_operation
                if prior_case is not previous_case:
                    raise ValueError(f"operation id reuse is not adjacent: {case_id}")
                if (prior_case["gateway"]["final"] != "DENY"
                        or final not in {"DENY", "ALLOW"}):
                    raise ValueError(f"operation id reused after allow or invalid decision: {case_id}")
                if (prior_journal["wire"] != journal_record["wire"]
                        or prior_journal["cost"] != journal_record["cost"]):
                    raise ValueError(f"operation id reuse changed the request: {case_id}")
            if final == "DENY":
                if (case["gateway"]["executed"] is not False
                        or case["bridge"]["decision"] != "not_dispatched"
                        or case["bridge"]["result"] is not None
                        or case["refusal_location"] != "gateway"
                        or delta != 0 or audit["decision"] != "deny"
                        or case["gateway"]["reason"] != audit["reason"]):
                    raise ValueError(f"denial evidence mismatch: {case_id}")
            elif final == "ALLOW":
                if (case["gateway"]["executed"] is not True
                        or case["bridge"]["decision"] != "allowed"
                        or case["bridge"]["result"] is None
                        or case["refusal_location"] is not None
                        or delta != 1 or audit["decision"] != "allow"
                        or tool != "set_equipment_constant"):
                    raise ValueError(f"allowed evidence mismatch: {case_id}")
                if (previous_case is None
                        or previous_case["operation_id"] != case["operation_id"]
                        or previous_case["gateway"]["final"] != "DENY"
                        or previous_journal["wire"] != journal_record["wire"]):
                    raise ValueError(f"allowed write has no preceding denial: {case_id}")
                readback = case.get("readback")
                if not isinstance(readback, dict) or readback.get("matches") is not True:
                    raise ValueError(f"readback missing: {case_id}")
                readback_record, readback_audit = _verify_journal_link(
                    readback, by_seq, by_journal_seq, f"readback link: {case_id}")
                readback_seq = readback_audit["seq"]
                if (readback_record["wire"]["params"]["name"] != "list_equipment_constants"
                        or readback["tool"] != "list_equipment_constants"
                        or readback_record["allowed"] is not True
                        or readback_audit["capability"] != "list_equipment_constants"
                        or readback_audit["decision"] != "allow"
                        or readback_seq <= after_seq
                        or readback_record["operation_id"] == journal_record["operation_id"]):
                    raise ValueError(f"readback chronology or decision mismatch: {case_id}")
                arguments = journal_record["wire"]["params"]["arguments"]
                write_result = journal_record["result"]
                if (write_result.get("ok") is not True
                        or arguments["value"] != write_result.get("value")
                        or write_result.get("ecid") != arguments["ecid"]):
                    raise ValueError(f"write result mismatch: {case_id}")
                if (readback["ecid"] != arguments["ecid"]
                        or readback["value"] != write_result["value"]):
                    raise ValueError(f"readback does not match the approved write: {case_id}")
                values = readback_record["result"]["equipmentConstants"]
                if not any(item["ecid"] == readback["ecid"]
                           and item["value"] == readback["value"] for item in values):
                    raise ValueError(f"readback value mismatch: {case_id}")
            else:
                raise ValueError(f"unknown gateway decision: {case_id}")
            case_operations[case["operation_id"]] = (case, journal_record)
            previous_after = (after_link, after)
            previous_case = case
            previous_journal = journal_record
        print(f"  OPC UA wire evidence ({len(cases)} cases): True")
        return True
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"  OPC UA wire evidence: False ({exc})")
        return False


def verify(stem: str, directory: str = _HERE, operator_key: str | None = None,
           witness_key: str | None = None) -> bool:
    with open(os.path.join(directory, f"{stem}-flight-recorder.jsonl"), encoding="utf-8") as fh:
        records = [json.loads(line) for line in fh if line.strip()]
    with open(os.path.join(directory, f"{stem}-checkpoint.json"), encoding="utf-8") as fh:
        checkpoint = json.load(fh)
    journal_path = os.path.join(directory, f"{stem}-call-journal.jsonl")
    with open(journal_path, encoding="utf-8") as fh:
        journal = [json.loads(line) for line in fh if line.strip()]

    chain_ok = AuditLog.verify_chain(records, require_genesis=True)
    print(f"  hash chain from genesis ({len(records)} entries): {chain_ok}")
    sig_ok = AuditLog.verify_checkpoint(checkpoint)
    print(f"  checkpoint Ed25519 signature: {sig_ok}")
    head_ok = (bool(records)
               and checkpoint["head_hash"] == records[-1]["entry_hash"]
               and checkpoint["seq"] == len(records))
    print(f"  checkpoint matches chain head: {head_ok}")
    by_seq = {r["seq"]: r["entry_hash"] for r in records}
    journal_links_ok = all(j["seq"] in by_seq and by_seq[j["seq"]] == j["entry_hash"]
                           for j in journal)
    try:
        manifest_path = os.path.join(directory, f"{stem}-journal-checkpoint.json")
        journal_authenticated = _verify_journal_checkpoint(
            manifest_path, journal_path, checkpoint, operator_key)
        with open(manifest_path, encoding="utf-8") as fh:
            manifest = json.load(fh)
        journal_authenticated = (journal_authenticated
                                 and manifest["journal_entries"] == len(journal))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        journal_authenticated = False
        print(f"  journal checkpoint: False ({exc})")
    journal_ok = journal_links_ok and journal_authenticated
    print(f"  journal authenticated and bound to chain ({len(journal)} calls): {journal_ok}")
    wire_evidence_ok = verify_wire_evidence(stem, directory, records, journal)

    # Independent-witness anchor (present on anchored exports). Pinned trust roots
    # make this independent verification; without them it is self-consistency only.
    wpath = os.path.join(directory, f"{stem}-witness.json")
    witness_ok = True
    if os.path.exists(wpath):
        with open(wpath, encoding="utf-8") as fh:
            witness = json.load(fh)
        pinned = operator_key is not None and witness_key is not None
        op_hex = operator_key if pinned else checkpoint["public_key_hex"]
        wit_hex = witness_key if pinned else anchor.witness_key_from_did(witness["witness_id"])
        if not pinned:
            print("  WARNING: self-consistency only — trust roots not independently pinned")
        try:
            res = anchor.verify_anchor(records, checkpoint, witness,
                                       operator_key_hex=op_hex, witness_key_hex=wit_hex)
            witness_ok = bool(res.get("verified", False))
            print(f"  independent witness verified: {witness_ok}")
        except Exception as exc:
            witness_ok = False
            print(f"  independent witness verified: False ({exc})")

    # Optional RFC 3161 time anchor. Verification is local cryptography (no network).
    tpath = os.path.join(directory, f"{stem}-tsa-token.der")
    tsa_ok = True
    if os.path.exists(tpath):
        cert_path = os.path.join(_HERE, "tsa", "freetsa.pem")
        if TSA_AVAILABLE and os.path.exists(cert_path):
            with open(tpath, "rb") as fh:
                token = fh.read()
            with open(cert_path, "rb") as fh:
                cert = fh.read()
            digest = anchor.checkpoint_digest(checkpoint).encode("utf-8")
            try:
                tsa_ok = TsaClient("https://freetsa.org/tsr", cert).verify(token, digest)
            except TsaError:
                tsa_ok = False
            print(f"  independently time-anchored (TSA): {tsa_ok}")
        else:
            tsa_ok = False
            print("  independently time-anchored (TSA): token present, not verifiable here "
                  "(rfc3161ng/cert missing)")
    else:
        print("  independently time-anchored (TSA): False (witness-only)")

    ok = (chain_ok and sig_ok and head_ok and journal_ok and wire_evidence_ok
          and witness_ok and tsa_ok)
    print(f"  RESULT: {'PASS' if ok else 'FAIL'}")
    return ok


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Independently verify an exported WaferTrust flight recorder.")
    parser.add_argument("stem", nargs="?", default="audit",
                        help="export stem, e.g. audit or maintenance (default: audit)")
    parser.add_argument("directory", nargs="?", default=_HERE,
                        help="directory holding the exported files (default: this folder)")
    parser.add_argument("--operator-key", dest="operator_key", default=None,
                        help="pinned operator public key hex (independent trust root)")
    parser.add_argument("--witness-key", dest="witness_key", default=None,
                        help="pinned witness public key hex (independent trust root)")
    args = parser.parse_args()
    sys.exit(0 if verify(args.stem, args.directory,
                         operator_key=args.operator_key, witness_key=args.witness_key) else 1)