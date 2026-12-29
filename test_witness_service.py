from __future__ import annotations

import tempfile
import unittest

from fastapi.testclient import TestClient

from src.governance import AgentIdentity, AuditLog
from witness_service import create_app


class WitnessServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.operator = AgentIdentity.generate("operator")
        self.witness = AgentIdentity.generate("external-witness")
        self.audit = AuditLog()
        self.audit.record(actor="agent-1", action="tool_call", source_protocol="mcp",
                          target_protocol="opcua", capability="read", decision="allow")
        self.records = [entry.__dict__ for entry in self.audit.entries()]
        self.checkpoint = self.audit.checkpoint(self.operator.sign, self.operator.public_key_hex)
        self.token = "test-token-that-is-long-enough-123456789"
        app = create_app(db_path=self.tmp.name + "/witness.sqlite3",
                         bearer_token=self.token,
                         operator_public_key_hex=self.operator.public_key_hex,
                         witness_private_key_hex=self.witness.private_key_hex)
        self.client = TestClient(app)
        self.headers = {"Authorization": "Bearer " + self.token}

    def tearDown(self):
        self.tmp.cleanup()

    def submit(self, checkpoint=None, records=None, headers=None):
        return self.client.post("/v1/checkpoints", headers=headers or self.headers,
                                json={"stream_id": "site-a/agent-a",
                                      "records": records if records is not None else self.records,
                                      "checkpoint": checkpoint if checkpoint is not None else self.checkpoint})

    def test_valid_checkpoint_is_witnessed_and_retrievable(self):
        response = self.submit()
        self.assertEqual(response.status_code, 200)
        receipt = response.json()
        self.assertEqual(receipt["seq"], self.checkpoint["seq"])
        latest = self.client.get("/v1/streams/site-a/agent-a/latest", headers=self.headers)
        self.assertEqual(latest.status_code, 200)
        self.assertEqual(latest.json(), receipt)

    def test_unauthorized_submission_rejected(self):
        self.assertEqual(self.submit(headers={"Authorization": "Bearer wrong"}).status_code, 401)

    def test_invalid_operator_signature_rejected(self):
        cp = dict(self.checkpoint)
        cp["head_hash"] = "f" * 64
        self.assertEqual(self.submit(checkpoint=cp).status_code, 422)

    def test_broken_audit_chain_rejected(self):
        records = [dict(self.records[0])]
        records[0]["reason"] = "tampered"
        self.assertEqual(self.submit(records=records).status_code, 422)

    def test_duplicate_checkpoint_is_idempotent(self):
        first = self.submit()
        second = self.submit()
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json(), second.json())

    def test_same_sequence_different_checkpoint_rejected(self):
        self.assertEqual(self.submit().status_code, 200)
        cp = dict(self.checkpoint)
        cp["created_at"] = "2099-01-01T00:00:00+00:00"
        cp["signature_hex"] = self.operator.sign(
            AuditLog._checkpoint_payload(cp["seq"], cp["head_hash"])).hex()
        self.assertEqual(self.submit(checkpoint=cp).status_code, 409)


    def test_stale_checkpoint_rejected_after_newer_checkpoint(self):
        self.assertEqual(self.submit().status_code, 200)
        self.audit.record(actor="agent-1", action="second_call", source_protocol="mcp",
                          target_protocol="opcua", capability="read", decision="allow")
        newer_records = [entry.__dict__ for entry in self.audit.entries()]
        newer_checkpoint = self.audit.checkpoint(self.operator.sign, self.operator.public_key_hex)
        self.assertEqual(self.submit(checkpoint=newer_checkpoint, records=newer_records).status_code, 200)
        self.assertEqual(self.submit().status_code, 409)

    def test_same_sequence_fork_rejected(self):
        self.assertEqual(self.submit().status_code, 200)
        fork_audit = AuditLog()
        fork_audit.record(actor="other-agent", action="different_call", source_protocol="mcp",
                          target_protocol="opcua", capability="read", decision="allow")
        fork_records = [entry.__dict__ for entry in fork_audit.entries()]
        fork_checkpoint = fork_audit.checkpoint(self.operator.sign, self.operator.public_key_hex)
        self.assertEqual(self.submit(checkpoint=fork_checkpoint, records=fork_records).status_code, 409)

if __name__ == "__main__":
    unittest.main()
