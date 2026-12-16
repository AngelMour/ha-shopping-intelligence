import tempfile
import unittest
from unittest.mock import patch
from connector_lab.state_store import StateStore
from pairing import ENROLLMENT_TTL, Pairing, proof

class PairingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store=StateStore(self.tmp.name)
        self.account=self.store.add_account("walmart","tulsa","Synthetic")
        self.p=Pairing(self.store)

    def test_valid_and_replay(self):
        secret=self.p.enroll(self.account)
        nonce=self.p.challenge(self.account)
        response=proof(secret,self.account.account_key,nonce)
        self.assertTrue(self.p.verify(self.account,response))
        self.assertFalse(self.p.verify(self.account,response))
        self.assertIsNotNone(Pairing(self.store).status(self.account)["last_verified"])
        self.assertIsNone(self.store.list_accounts()[0]["last_success"])

    def test_expiration(self):
        secret=self.p.enroll(self.account)
        with patch("pairing.time.time",return_value=1000):
            nonce=self.p.challenge(self.account)
        with patch("pairing.time.time",return_value=1301):
            self.assertFalse(self.p.verify(self.account,proof(secret,self.account.account_key,nonce)))

    def test_pending_enrollment_expires_even_with_fresh_challenge(self):
        start = 1000
        deadline = start + ENROLLMENT_TTL
        with patch("pairing.time.time", return_value=start):
            secret = self.p.enroll(self.account)
        with patch("pairing.time.time", return_value=deadline - 1):
            nonce = self.p.challenge(self.account)
        with patch("pairing.time.time", return_value=deadline):
            self.assertTrue(self.p.status(self.account)["expired"])
            self.assertFalse(self.p.verify(self.account, proof(secret, self.account.account_key, nonce)))
            with self.assertRaisesRegex(ValueError, "expired"):
                self.p.challenge(self.account)
            replacement = self.p.enroll(self.account)
            nonce = self.p.challenge(self.account)
            self.assertTrue(self.p.verify(self.account, proof(replacement, self.account.account_key, nonce)))
        with patch("pairing.time.time", return_value=deadline + ENROLLMENT_TTL):
            self.assertFalse(self.p.status(self.account)["expired"])
            nonce = self.p.challenge(self.account)
            self.assertTrue(self.p.verify(self.account, proof(replacement, self.account.account_key, nonce)))

    def test_legacy_migration_preserves_verified_pairing_only(self):
        verified_secret = self.verified_secret()
        pending = self.store.add_account("walmart", "rexburg", "Legacy pending")
        pending_secret = self.p.enroll(pending)
        nonce = self.p.challenge(pending)
        with self.p.db() as db:
            db.execute("ALTER TABLE exporter_pairing DROP COLUMN enrollment_expires")
        migrated = Pairing(self.store)
        self.assertTrue(migrated.status(self.account)["enrolled"])
        self.assertTrue(migrated.accept_report(self.account, *self.report(verified_secret)))
        self.assertTrue(migrated.status(pending)["expired"])
        self.assertFalse(migrated.verify(pending, proof(pending_secret, pending.account_key, nonce)))
        with self.assertRaisesRegex(ValueError, "expired"):
            migrated.challenge(pending)

    def test_wrong_proof_consumes_challenge(self):
        secret=self.p.enroll(self.account)
        nonce=self.p.challenge(self.account)
        self.assertFalse(self.p.verify(self.account,"0"*64))
        self.assertFalse(self.p.verify(self.account,proof(secret,self.account.account_key,nonce)))

    def test_account_scope(self):
        other=self.store.add_account("walmart","rexburg","Other")
        secret=self.p.enroll(self.account)
        self.p.enroll(other)
        nonce=self.p.challenge(other)
        self.assertFalse(self.p.verify(other,proof(secret,other.account_key,nonce)))
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                Pairing(StateStore(folder)).status(self.account)

    def test_revocation_and_rotation(self):
        old=self.p.enroll(self.account)
        nonce=self.p.challenge(self.account)
        new=self.p.enroll(self.account)
        self.assertNotEqual(old,new)
        self.assertFalse(self.p.verify(self.account,proof(old,self.account.account_key,nonce)))
        self.p.revoke(self.account)
        self.assertFalse(self.p.status(self.account)["enrolled"])
        self.assertEqual(len(self.store.list_accounts()),1)

    def test_account_removal_cascades(self):
        self.p.enroll(self.account)
        self.store.remove_account(self.account)
        with self.p.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM exporter_pairing").fetchone()[0],0)

    def test_unsupported_retailer(self):
        other=self.store.add_account("costco","tulsa","Other")
        with self.assertRaises(ValueError):
            self.p.enroll(other)

    def report(self, secret, account=None, **changes):
        import json, hmac, hashlib, time
        account=account or self.account
        data={"sequence":1,"sent_at":int(time.time()),"outcome":"complete","discovered":5,"accepted":2,"unchanged":3,"failed":0}
        data.update(changes)
        payload=json.dumps(data,separators=(",",":"))
        signature=hmac.new(bytes.fromhex(secret),("shopping-intelligence:report:v1:"+account.account_key+":"+payload).encode(),hashlib.sha256).hexdigest()
        return payload,signature

    def verified_secret(self, account=None):
        account=account or self.account
        secret=self.p.enroll(account)
        nonce=self.p.challenge(account)
        self.assertTrue(self.p.verify(account,proof(secret,account.account_key,nonce)))
        return secret

    def test_report_persistence_and_replay(self):
        secret=self.verified_secret()
        args=self.report(secret)
        self.assertTrue(self.p.accept_report(self.account,*args))
        fresh=Pairing(self.store)
        self.assertFalse(fresh.accept_report(self.account,*args))
        self.assertEqual(fresh.latest_report(self.account)["report"]["accepted"],2)
        self.assertTrue(fresh.accept_report(self.account,*self.report(secret,sequence=2,outcome="partial",failed=1,accepted=1)))
        self.assertFalse(fresh.accept_report(self.account,*args))
        self.assertIsNone(self.store.list_accounts()[0]["last_success"])

    def test_report_tamper_and_cross_account(self):
        secret=self.verified_secret()
        payload,signature=self.report(secret)
        self.assertFalse(self.p.accept_report(self.account,payload.replace('"accepted":2','"accepted":1'),signature))
        other=self.store.add_account("walmart","rexburg","Other")
        self.verified_secret(other)
        self.assertFalse(self.p.accept_report(other,payload,signature))
        self.assertIsNone(self.p.latest_report(other))

    def test_report_invalid_counts_and_time(self):
        import time
        secret=self.verified_secret()
        for change in ({"sent_at":int(time.time())-301},{"sent_at":int(time.time())+301},{"accepted":-1},{"accepted":True},{"accepted":6},{"failed":1},{"sequence":0},{"outcome":"unknown"},{"extra":1}):
            with self.subTest(change=change):
                self.assertFalse(self.p.accept_report(self.account,*self.report(secret,**change)))
        self.assertIsNone(self.p.latest_report(self.account))

    def test_report_requires_verified_pairing_and_revokes(self):
        secret=self.p.enroll(self.account)
        self.assertFalse(self.p.accept_report(self.account,*self.report(secret)))
        nonce=self.p.challenge(self.account)
        self.assertTrue(self.p.verify(self.account,proof(secret,self.account.account_key,nonce)))
        self.assertTrue(self.p.accept_report(self.account,*self.report(secret)))
        self.p.revoke(self.account)
        self.assertIsNone(self.p.latest_report(self.account))
        self.assertFalse(self.p.accept_report(self.account,*self.report(secret,sequence=2)))

    def test_report_rotation_clears_old_telemetry(self):
        secret=self.verified_secret()
        self.assertTrue(self.p.accept_report(self.account,*self.report(secret)))
        new=self.verified_secret()
        self.assertIsNone(self.p.latest_report(self.account))
        self.assertFalse(self.p.accept_report(self.account,*self.report(secret,sequence=2)))
        self.assertTrue(self.p.accept_report(self.account,*self.report(new)))
