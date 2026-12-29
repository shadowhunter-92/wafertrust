"""SQLite reference destination fence for deterministic software tests only.

This module demonstrates atomic epoch + operation-claim + simulated-effect
commit in one destination database. It is NOT a physical equipment adapter and
cannot make a non-transactional external device effect atomic.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from typing import Any


class DestinationFenceError(RuntimeError):
    pass


class SqliteReferenceDestination:
    def __init__(self, path: str = ":memory:"):
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS destination_epochs (
            target_id TEXT PRIMARY KEY, epoch INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS destination_effects (
            target_id TEXT NOT NULL, operation_id TEXT NOT NULL,
            epoch INTEGER NOT NULL, request_sha256 TEXT NOT NULL,
            result_json TEXT NOT NULL,
            PRIMARY KEY(target_id, operation_id));
        """)

    def advance_epoch(self, target_id: str, epoch: int) -> None:
        if not target_id or type(epoch) is not int or epoch < 1:
            raise DestinationFenceError("target and positive integer epoch required")
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                row = self.conn.execute("SELECT epoch FROM destination_epochs WHERE target_id=?", (target_id,)).fetchone()
                if row and epoch <= row["epoch"]:
                    raise DestinationFenceError("epoch must increase monotonically")
                self.conn.execute("INSERT INTO destination_epochs VALUES (?,?) ON CONFLICT(target_id) DO UPDATE SET epoch=excluded.epoch", (target_id, epoch))
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    def execute(self, *, target_id: str, epoch: int, operation_id: str,
                command: str, parameters: dict[str, Any]) -> dict[str, Any]:
        if not target_id or not operation_id or not command:
            raise DestinationFenceError("target, operation ID and command are required")
        payload = json.dumps({"command": command, "parameters": parameters},
                             sort_keys=True, separators=(",", ":"), allow_nan=False)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                current = self.conn.execute("SELECT epoch FROM destination_epochs WHERE target_id=?", (target_id,)).fetchone()
                if current is None or current["epoch"] != epoch:
                    raise DestinationFenceError("stale or unregistered fencing epoch")
                prior = self.conn.execute("SELECT * FROM destination_effects WHERE target_id=? AND operation_id=?", (target_id, operation_id)).fetchone()
                if prior:
                    if prior["request_sha256"] != digest:
                        raise DestinationFenceError("operation ID reused with different command")
                    self.conn.execute("COMMIT")
                    return json.loads(prior["result_json"])
                # The result is a deterministic software receipt, not a device write.
                result = {"accepted": True, "target_id": target_id, "epoch": epoch,
                          "operation_id": operation_id, "command": command,
                          "parameters": parameters, "request_sha256": digest}
                self.conn.execute("INSERT INTO destination_effects VALUES (?,?,?,?,?)",
                                  (target_id, operation_id, epoch, digest,
                                   json.dumps(result, sort_keys=True)))
                self.conn.execute("COMMIT")
                return result
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    def close(self):
        with self.lock:
            self.conn.close()
