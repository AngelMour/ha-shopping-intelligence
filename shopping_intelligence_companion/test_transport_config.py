import json
import ssl
import subprocess
import tempfile
import unittest
from pathlib import Path
from transport_config import save_credentials, build_subscriber

class CredentialTests(unittest.TestCase):
    def test_browser_form_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            cert=root/"fixture.crt"
            subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=Test CA","-keyout",str(root/"fixture.key"),"-out",str(cert)],check=True,capture_output=True)
            owner="a"*64
            key="b"*32
            (root/owner).mkdir()
            pem=cert.read_text()
            password="x"*43
            save_credentials(root,owner,key," "+password+" ","\r\n"+pem.replace("\n","\r\n")+"\r\n")
            target=root/owner/"mqtt"/key
            self.assertEqual((target/"ca.crt").read_text(),pem)
            self.assertEqual(json.loads((target/"credentials.json").read_text()),{"username":"companion","password":password})
            self.assertEqual((target/"credentials.json").stat().st_mode & 0o777,0o600)
            with self.assertRaisesRegex(ValueError,"already stored"):
                save_credentials(root,owner,key,password,pem)
            with self.assertRaisesRegex(ValueError,"Invalid password"):
                save_credentials(root,owner,"c"*32,"bad",pem)
            with self.assertRaisesRegex(ValueError,"Invalid CA certificate"):
                save_credentials(root,owner,"c"*32,password,"not a certificate")
            self.assertFalse((root/owner/"mqtt"/("c"*32)).exists())
            self.assertIsNone(build_subscriber(root,root/"missing.json"))

if __name__=="__main__":
    unittest.main()
