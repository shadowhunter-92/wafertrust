"""Minimal independently deployable witness API for WaferTrust checkpoints.

Run in a separate trust domain. The service validates an operator-signed checkpoint
and complete audit chain, enforces monotonic per-stream sequence/head continuity,
and retains append-only receipts. It is a reference service, not a managed WORM
archive or HSM deployment.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

_HERE = Path(__file__).resolve().parent
_AGENTBRIDGE = _HERE.parent / "agentbridge"
import sys
if str(_AGENTBRIDGE) not in sys.path:
    sys.path.insert(0, str(_AGENTBRIDGE))

from src.governance import AgentIdentity, AuditLog
from src.governance.external_anchor import create_witness_statement, checkpoint_digest


class CheckpointRequest(BaseModel):
    stream_id: str = Field(min_length=1, max_length=128)
    records: list[dict[str, Any]]
    checkpoint: dict[str, Any]


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def create_app(*, db_path: str | None = None, bearer_token: str | None = None,
               operator_public_key_hex: str | None = None,
               witness_private_key_hex: str | None = None) -> FastAPI:
    token = bearer_token if bearer_token is not None else os.getenv("WAFERTRUST_WITNESS_TOKEN")
    operator_key = operator_public_key_hex or os.getenv("WAFERTRUST_OPERATOR_PUBLIC_KEY")
    private_hex = witness_private_key_hex or os.getenv("WAFERTRUST_WITNESS_PRIVATE_KEY")
    if not token or len(token) < 32:
        raise ValueError("WAFERTRUST_WITNESS_TOKEN must be at least 32 characters")
    if not operator_key or len(operator_key) != 64:
        raise ValueError("pinned WAFERTRUST_OPERATOR_PUBLIC_KEY is required")
    if not private_hex:
        raise ValueError("WAFERTRUST_WITNESS_PRIVATE_KEY is required")
    witness = AgentIdentity.from_private_hex("wafertrust-external-witness", private_hex)
    if witness.public_key_hex == operator_key:
        raise ValueError("witness and operator keys must be distinct")
    path = db_path or os.getenv("WAFERTRUST_WITNESS_DB", "witness-receipts.sqlite3")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""CREATE TABLE IF NOT EXISTS witness_receipts (
        stream_id TEXT NOT NULL, seq INTEGER NOT NULL, head_hash TEXT NOT NULL,
        checkpoint_sha256 TEXT NOT NULL, witness_json TEXT NOT NULL,
        created_at TEXT NOT NULL, PRIMARY KEY(stream_id, seq),
        UNIQUE(stream_id, head_hash))""")
    conn.executescript("""
        CREATE TRIGGER IF NOT EXISTS witness_receipts_no_update
        BEFORE UPDATE ON witness_receipts BEGIN SELECT RAISE(ABORT,'append-only witness receipts'); END;
        CREATE TRIGGER IF NOT EXISTS witness_receipts_no_delete
        BEFORE DELETE ON witness_receipts BEGIN SELECT RAISE(ABORT,'append-only witness receipts'); END;
    """)
    conn.commit()
    app = FastAPI(title="WaferTrust External Witness", version="0.1.0")
    app.state.witness_db = conn
    app.state.witness_identity = witness

    def authenticate(authorization: str | None):
        expected = "Bearer " + token
        if authorization is None or not hmac.compare_digest(authorization, expected):
            raise HTTPException(status_code=401, detail="unauthorized")

    @app.get("/v1/health")
    def health():
        return {"status": "ok", "service": "wafertrust-external-witness"}

    @app.get("/v1/streams/{stream_id}/latest")
    def latest(stream_id: str, authorization: str | None = Header(default=None)):
        authenticate(authorization)
        row = conn.execute("SELECT * FROM witness_receipts WHERE stream_id=? ORDER BY seq DESC LIMIT 1",
                           (stream_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="no witness receipt")
        return json.loads(row["witness_json"])

    @app.post("/v1/checkpoints")
    def submit(request: CheckpointRequest, authorization: str | None = Header(default=None)):
        authenticate(authorization)
        conn.execute("BEGIN IMMEDIATE")
        cp = request.checkpoint
        if cp.get("public_key_hex") != operator_key or not AuditLog.verify_checkpoint(cp):
            conn.rollback()
            raise HTTPException(status_code=422, detail="invalid operator checkpoint signature")
        records = request.records
        if not AuditLog.verify_chain(records, require_genesis=True):
            conn.rollback()
            raise HTTPException(status_code=422, detail="audit chain invalid or incomplete")
        seq = cp.get("seq")
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 0 or seq > len(records):
            conn.rollback()
            raise HTTPException(status_code=422, detail="checkpoint sequence invalid")
        expected_head = AuditLog.GENESIS if seq == 0 else records[seq - 1]["entry_hash"]
        if cp.get("head_hash") != expected_head:
            conn.rollback()
            raise HTTPException(status_code=422, detail="checkpoint does not match supplied chain")
        digest = checkpoint_digest(cp)
        old = conn.execute("SELECT * FROM witness_receipts WHERE stream_id=? ORDER BY seq DESC LIMIT 1",
                           (request.stream_id,)).fetchone()
        if old:
            if seq < old["seq"]:
                conn.rollback()
                raise HTTPException(status_code=409, detail="checkpoint rollback rejected")
            if seq == old["seq"]:
                if digest != old["checkpoint_sha256"]:
                    conn.rollback()
                    raise HTTPException(status_code=409, detail="same sequence has a different checkpoint")
                conn.rollback()
                return json.loads(old["witness_json"])
            old_head = AuditLog.GENESIS if old["seq"] == 0 else records[old["seq"] - 1]["entry_hash"]
            if old_head != old["head_hash"]:
                conn.rollback()
                raise HTTPException(status_code=409, detail="audit history forked from last witnessed head")
        witnessed_at = datetime.now(timezone.utc).isoformat()
        receipt = create_witness_statement(
            cp, witness_id=witness.did, witnessed_at=witnessed_at,
            anchor_reference=f"sqlite-append-only:{request.stream_id}:{seq}",
            sign=witness.sign)
        try:
            conn.execute("INSERT INTO witness_receipts VALUES (?,?,?,?,?,?)",
                         (request.stream_id, seq, expected_head, digest,
                          json.dumps(receipt, sort_keys=True), witnessed_at))
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            raise HTTPException(status_code=409, detail="checkpoint already witnessed")
        return receipt

    return app


app = None
try:
    app = create_app()
except ValueError:
    # Import remains safe for tests/tools; production startup must call create_app
    # with explicit settings. Uvicorn app deployment requires environment config.
    pass
