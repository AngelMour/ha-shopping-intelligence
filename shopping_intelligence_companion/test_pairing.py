import tempfile
import unittest
from unittest.mock import patch
from connector_lab.state_store import StateStore
from pairing import Pairing, proof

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
