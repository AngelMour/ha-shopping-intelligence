"""Local exporter enrollment protocol. No network or retailer credentials.

A proof verifies possession of an enrollment secret, not retailer access.
Caller must authenticate the HA user and resolve the account before calling.
"""
import hashlib
import hmac
import secrets
import time
import sqlite3
from pathlib import Path
from contextlib import closing, contextmanager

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
                verified REAL,
                PRIMARY KEY(retailer, account_key),
                FOREIGN KEY(retailer, account_key) REFERENCES accounts ON DELETE CASCADE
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
            db.execute("INSERT OR REPLACE INTO exporter_pairing(retailer,account_key,secret) VALUES(?,?,?)",
                       (account.retailer,account.account_key,secret))
        return secret

    def challenge(self, account):
        nonce=secrets.token_hex(32)
        with self.db() as db:
            self.require(db,account)
            cursor=db.execute("UPDATE exporter_pairing SET challenge=?,expires=? WHERE retailer=? AND account_key=?",
                              (nonce,time.time()+300,account.retailer,account.account_key))
            if cursor.rowcount!=1:
                raise ValueError("Not enrolled")
        return nonce

    def verify(self, account, response):
        if not isinstance(response,str) or len(response)!=64 or any(c not in "0123456789abcdef" for c in response):
            return False
        with self.db() as db:
            self.require(db,account)
            row=db.execute("SELECT * FROM exporter_pairing WHERE retailer=? AND account_key=?",
                           (account.retailer,account.account_key)).fetchone()
            if not row or not row["challenge"] or row["expires"]<time.time():
                return False
            valid=hmac.compare_digest(proof(row["secret"],account.account_key,row["challenge"]),response)
            db.execute("UPDATE exporter_pairing SET challenge=NULL,expires=NULL WHERE retailer=? AND account_key=?",
                       (account.retailer,account.account_key))
            if valid:
                db.execute("UPDATE exporter_pairing SET verified=? WHERE retailer=? AND account_key=?",
                           (time.time(),account.retailer,account.account_key))
            return valid

    def status(self, account):
        with self.db() as db:
            self.require(db,account)
            row=db.execute("SELECT verified FROM exporter_pairing WHERE retailer=? AND account_key=?",
                           (account.retailer,account.account_key)).fetchone()
            return {"enrolled":row is not None,"last_verified":row["verified"] if row else None}

    def revoke(self, account):
        with self.db() as db:
            self.require(db,account)
            db.execute("DELETE FROM exporter_pairing WHERE retailer=? AND account_key=?",
                       (account.retailer,account.account_key))
