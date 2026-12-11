"""Local exporter enrollment protocol. No network or retailer credentials.

A proof verifies possession of an enrollment secret, not retailer access.
Caller must authenticate the HA user and resolve the account before calling.
"""
import hashlib
import hmac
import secrets
import time
import sqlite3
import json
import re
from pathlib import Path
from contextlib import closing, contextmanager

ENROLLMENT_TTL = 900
CHALLENGE_TTL = 300

def proof(secret, account_key, challenge):
    return hmac.new(bytes.fromhex(secret),
                    ("shopping-intelligence:v1:"+account_key+":"+challenge).encode(),
                    hashlib.sha256).hexdigest()

class Pairing:
    def __init__(self, store):
        self.path = Path(store.path)
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS exporter_pairing (
                retailer TEXT NOT NULL, account_key TEXT NOT NULL,
                secret TEXT NOT NULL, challenge TEXT, expires REAL,
                verified REAL, enrollment_expires REAL,
                PRIMARY KEY(retailer, account_key),
                FOREIGN KEY(retailer, account_key) REFERENCES accounts ON DELETE CASCADE
            )""")

            columns = {row["name"] for row in db.execute("PRAGMA table_info(exporter_pairing)")}
            if "enrollment_expires" not in columns:
                db.execute("ALTER TABLE exporter_pairing ADD COLUMN enrollment_expires REAL")

        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS exporter_reports (
                retailer TEXT NOT NULL, account_key TEXT NOT NULL,
                sequence INTEGER NOT NULL, received REAL NOT NULL,
                payload TEXT NOT NULL,
                PRIMARY KEY(retailer, account_key),
                FOREIGN KEY(retailer, account_key) REFERENCES exporter_pairing ON DELETE CASCADE
            )""")

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.row_factory=sqlite3.Row
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db

    def require(self, db, account):
        row=db.execute("SELECT household FROM accounts WHERE retailer=? AND account_key=?",
                       (account.retailer,account.account_key)).fetchone()
        if not row or row["household"]!=account.household or account.retailer!="walmart":
            raise ValueError("Invalid pairing account")

    def enroll(self, account):
        secret=secrets.token_hex(32)
        with self.db() as db:
            self.require(db,account)
            db.execute("INSERT OR REPLACE INTO exporter_pairing(retailer,account_key,secret,enrollment_expires) VALUES(?,?,?,?)",
                       (account.retailer,account.account_key,secret,time.time()+ENROLLMENT_TTL))
        return secret

    def challenge(self, account):
        nonce=secrets.token_hex(32)
        with self.db() as db:
            self.require(db,account)
            now = time.time()
            cursor = db.execute(
                """UPDATE exporter_pairing SET challenge=?, expires=?
                   WHERE retailer=? AND account_key=?
                   AND (verified IS NOT NULL OR enrollment_expires>?)""",
                (nonce, now+CHALLENGE_TTL, account.retailer, account.account_key, now),
            )
            if cursor.rowcount != 1:
                raise ValueError("Enrollment missing or expired")
        return nonce

    def verify(self, account, response):
        if not isinstance(response,str) or len(response)!=64 or any(c not in "0123456789abcdef" for c in response):
            return False
        with self.db() as db:
            self.require(db,account)
            row=db.execute("SELECT * FROM exporter_pairing WHERE retailer=? AND account_key=?",
                           (account.retailer,account.account_key)).fetchone()
            now = time.time()
            if not row or not row["challenge"] or row["expires"] <= now:
                return False
            if row["verified"] is None and (row["enrollment_expires"] is None or row["enrollment_expires"] <= now):
                return False
            valid=hmac.compare_digest(proof(row["secret"],account.account_key,row["challenge"]),response)
            db.execute("UPDATE exporter_pairing SET challenge=NULL,expires=NULL WHERE retailer=? AND account_key=?",
                       (account.retailer,account.account_key))
            if valid:
                db.execute("UPDATE exporter_pairing SET verified=?,enrollment_expires=NULL WHERE retailer=? AND account_key=?",
                           (now,account.retailer,account.account_key))
            return valid

    def status(self, account):
        with self.db() as db:
            self.require(db,account)
            row=db.execute("SELECT verified,enrollment_expires FROM exporter_pairing WHERE retailer=? AND account_key=?",
                           (account.retailer,account.account_key)).fetchone()
            verified = row["verified"] if row else None
            expires = row["enrollment_expires"] if row else None
            expired = row is not None and verified is None and (expires is None or expires <= time.time())
            return {"enrolled": row is not None and not expired, "expired": expired, "last_verified": verified}

    def revoke(self, account):
        with self.db() as db:
            self.require(db,account)
            db.execute("DELETE FROM exporter_pairing WHERE retailer=? AND account_key=?",
                       (account.retailer,account.account_key))

    def accept_report(self, account, payload, signature):
        """Accept signed exporter telemetry, never a receipt import acknowledgment."""
        if not isinstance(payload,str) or len(payload)>2048 or not isinstance(signature,str) or not re.fullmatch("[0-9a-f]{64}",signature):
            return False
        try:
            report=json.loads(payload)
            if not isinstance(report,dict) or set(report)!={"sequence","sent_at","outcome","discovered","accepted","unchanged","failed"}:
                return False
            if any(type(report[k]) is not int or not 0<=report[k]<=1000000 for k in ("discovered","accepted","unchanged","failed")):
                return False
            if type(report["sequence"]) is not int or not 1<=report["sequence"]<2**63:
                return False
            if type(report["sent_at"]) is not int or abs(time.time()-report["sent_at"])>300:
                return False
            if report["outcome"] not in ("complete","partial","reconnect_required","transient_error","unsupported"):
                return False
            if report["accepted"]+report["unchanged"]+report["failed"]>report["discovered"]:
                return False
            if report["outcome"]=="complete" and (report["failed"] or report["accepted"]+report["unchanged"]!=report["discovered"]):
                return False
        except (ValueError,TypeError,KeyError,OverflowError):
            return False
        with self.db() as db:
            self.require(db,account)
            row=db.execute("SELECT secret,verified FROM exporter_pairing WHERE retailer=? AND account_key=?",(account.retailer,account.account_key)).fetchone()
            if not row or row["verified"] is None:
                return False
            expected=hmac.new(bytes.fromhex(row["secret"]),("shopping-intelligence:report:v1:"+account.account_key+":"+payload).encode(),hashlib.sha256).hexdigest()
            if not hmac.compare_digest(expected,signature):
                return False
            previous=db.execute("SELECT sequence FROM exporter_reports WHERE retailer=? AND account_key=?",(account.retailer,account.account_key)).fetchone()
            if previous and report["sequence"]<=previous["sequence"]:
                return False
            db.execute("""INSERT INTO exporter_reports VALUES(?,?,?,?,?)
                ON CONFLICT(retailer,account_key) DO UPDATE SET sequence=excluded.sequence,received=excluded.received,payload=excluded.payload""",
                (account.retailer,account.account_key,report["sequence"],time.time(),payload))
            return True

    def latest_report(self, account):
        with self.db() as db:
            self.require(db,account)
            row=db.execute("SELECT received,payload FROM exporter_reports WHERE retailer=? AND account_key=?",(account.retailer,account.account_key)).fetchone()
            return {"received":row["received"],"report":json.loads(row["payload"])} if row else None
