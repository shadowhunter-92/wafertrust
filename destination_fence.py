"""Reference destination-atomic fencing store for software qualification only.

The committed effect and fencing state share one SQLite transaction here. A real
equipment destination must implement the same atomic contract at its own command
receiver; this module does not fence an external PLC or fab controller.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from typing import Callable, Any


class FenceError(RuntimeError):
    pass


class StaleFence(FenceError):
    pass


class OperationConflict(FenceError):
    pass


class FencedDestination:
    def __init__(self, path: str = ":memory:") -> None:
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.conn.execute("""CREATE TABLE IF NOT EXISTS destination_fences (
            target TEXT PRIMARY KEY, epoch INTEGER NOT NULL)""")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS destination_operations (
            target TEXT NOT NULL, operation_id TEXT NOT NULL, epoch INTEGER NOT NULL,
            request_sha256 TEXT NOT NULL, result_json TEXT NOT NULL,
            PRIMARY KEY(target, operation_id))""")

    @staticmethod
    def digest(command: dict[str, Any]) -> str:
        raw = json.dumps(command, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        return hashlib.sha256(raw).hexdigest()

    def advance_epoch(self, target: str, epoch: int) -> None:
        if not target or type(epoch) is not int or epoch < 1:
            raise FenceError("target and positive integer epoch are required")
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                row = self.conn.execute("SELECT epoch FROM destination_fences WHERE target=?", (target,)).fetchone()
                if row and epoch <= row["epoch"]:
                    raise StaleFence("new fencing epoch must be strictly greater")
                self.conn.execute(
                    "INSERT INTO destination_fences(target,epoch) VALUES(?,?) "
                    "ON CONFLICT(target) DO UPDATE SET epoch=excluded.epoch", (target, epoch))
                self.conn.execute("COMMIT")
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise

    def execute(self, *, target: str, epoch: int, operation_id: str,
                command: dict[str, Any], effect: Callable[[sqlite3.Connection], dict[str, Any]]) -> dict[str, Any]:
        if not target or not operation_id or type(epoch) is not int or epoch < 1:
            raise FenceError("target, operation ID and positive epoch are required")
        digest = self.digest(command)
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                current = self.conn.execute("SELECT epoch FROM destination_fences WHERE target=?", (target,)).fetchone()
                if current is None or epoch != current["epoch"]:
                    raise StaleFence("request does not carry the current destination fencing epoch")
                old = self.conn.execute(
                    "SELECT * FROM destination_operations WHERE target=? AND operation_id=?",
                    (target, operation_id)).fetchone()
                if old:
                    if old["request_sha256"] != digest or old["epoch"] != epoch:
                        raise OperationConflict("operation ID reused with different command or epoch")
                    result = json.loads(old["result_json"])
                    self.conn.execute("COMMIT")
                    return result
                result = effect(self.conn)
                encoded = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False)
                self.conn.execute(
                    "INSERT INTO destination_operations VALUES(?,?,?,?,?)",
                    (target, operation_id, epoch, digest, encoded))
                self.conn.execute("COMMIT")
                return result
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise

    def close(self) -> None:
        with self.lock:
            self.conn.close()
