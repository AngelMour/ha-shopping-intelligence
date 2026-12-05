"""Local companion state prototype: account metadata, job status, checkpoints.

No passwords, cookies, tokens, raw receipt contents, or retailer login capability.
Use a dedicated private data directory; never point at the production HA database.
"""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
from uuid import uuid4
from .contracts import Account, Outcome

def now():
    return datetime.now(timezone.utc).isoformat()

class StateStore:
    def __init__(self, directory):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = directory / "connector-state.sqlite3"
        if not self.path.exists():
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                os.close(fd)
            except FileExistsError:
                pass
        with self._db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS accounts (
                retailer TEXT NOT NULL, account_key TEXT NOT NULL,
                household TEXT NOT NULL, label TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 0,
                last_attempt TEXT, last_success TEXT, outcome TEXT,
                PRIMARY KEY (retailer, account_key)
            );
            CREATE TABLE IF NOT EXISTS checkpoints (
                retailer TEXT NOT NULL, account_key TEXT NOT NULL,
                receipt_hash TEXT NOT NULL, digest TEXT NOT NULL,
                PRIMARY KEY (retailer, account_key, receipt_hash),
                FOREIGN KEY (retailer, account_key) REFERENCES accounts ON DELETE CASCADE
            );
            """)
    @contextmanager
    def _db(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.row_factory=sqlite3.Row
            with db:
                yield db
    def add_account(self, retailer, household, label):
        retailer = retailer.strip().lower()
        label = label.strip()
        if retailer not in {"walmart","costco","sams_club"} or not 1 <= len(label) <= 80:
            raise ValueError("Invalid account configuration")
        account=Account(retailer,uuid4().hex,household)
        with self._db() as db:
            db.execute("INSERT INTO accounts(retailer,account_key,household,label) VALUES(?,?,?,?)",
                       (account.retailer,account.account_key,account.household,label))
        return account
    def _require(self, db, account):
        row=db.execute("SELECT * FROM accounts WHERE retailer=? AND account_key=?",
                       (account.retailer,account.account_key)).fetchone()
        if row is None or row["household"] != account.household:
            raise ValueError("Unknown or mismatched account")
        return row
    def list_accounts(self):
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM accounts ORDER BY retailer,label,account_key")]
    def set_enabled(self, account, enabled):
        if not isinstance(enabled,bool):
            raise ValueError("Expected boolean")
        with self._db() as db:
            self._require(db,account)
            db.execute("UPDATE accounts SET enabled=? WHERE retailer=? AND account_key=?",
                       (int(enabled),account.retailer,account.account_key))
    def record_attempt(self, account):
        with self._db() as db:
            self._require(db,account)
            db.execute("UPDATE accounts SET last_attempt=?,outcome='running' WHERE retailer=? AND account_key=?",
                       (now(),account.retailer,account.account_key))
    def record_result(self, account, outcome):
        outcome=Outcome(outcome)
        with self._db() as db:
            row=self._require(db,account)
            if row["outcome"]!="running":
                raise ValueError("No running attempt")
            success=now() if outcome==Outcome.COMPLETE else row["last_success"]
            db.execute("UPDATE accounts SET outcome=?,last_success=? WHERE retailer=? AND account_key=?",
                       (outcome.value,success,account.retailer,account.account_key))
    def remove_account(self, account):
        """Remove metadata and checkpoints only; not retailer revocation or receipt deletion."""
        with self._db() as db:
            self._require(db,account)
            db.execute("DELETE FROM accounts WHERE retailer=? AND account_key=?",
                       (account.retailer,account.account_key))
    @staticmethod
    def _receipt_hash(receipt_id):
        if not isinstance(receipt_id,str) or not receipt_id:
            raise ValueError("Invalid receipt ID")
        return sha256(receipt_id.encode()).hexdigest()
    def get(self, account, receipt_id):
        with self._db() as db:
            self._require(db,account)
            row=db.execute("SELECT digest FROM checkpoints WHERE retailer=? AND account_key=? AND receipt_hash=?",
                           (account.retailer,account.account_key,self._receipt_hash(receipt_id))).fetchone()
            return row["digest"] if row else None
    def put(self, account, receipt_id, digest):
        if not isinstance(digest,str) or not re.fullmatch(r"[0-9a-f]{64}",digest):
            raise ValueError("Invalid receipt digest")
        with self._db() as db:
            self._require(db,account)
            db.execute("""INSERT INTO checkpoints VALUES(?,?,?,?)
                       ON CONFLICT(retailer,account_key,receipt_hash) DO UPDATE SET digest=excluded.digest""",
                       (account.retailer,account.account_key,self._receipt_hash(receipt_id),digest))
