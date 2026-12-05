import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

spec=importlib.util.spec_from_file_location("provision",Path(__file__).with_name("provision-mqtt.py"))
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class ProvisionTests(unittest.TestCase):
    def test_material(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/"generated"
            key="a"*32
            module.provision(root,"localhost",key)
            broker=root/"broker"
            private=root/"private"
            self.assertEqual(set(p.name for p in broker.iterdir()),{"passwords","acl","server.crt","server.key"})
            a=json.loads((private/("exporter_"+key+".json")).read_text())
            b=json.loads((private/"companion.json").read_text())
            self.assertNotEqual(a["password"],b["password"])
            self.assertGreaterEqual(len(a["password"]),32)
            hashed=(broker/"passwords").read_text()
            self.assertNotIn(a["password"],hashed)
            self.assertNotIn(b["password"],hashed)
            self.assertEqual((broker/"acl").read_text(),"user exporter_"+key+"\ntopic write shopping-intelligence/v1/"+key+"/report\ntopic read shopping-intelligence/v1/"+key+"/ack\nuser companion\ntopic read shopping-intelligence/v1/"+key+"/report\ntopic write shopping-intelligence/v1/"+key+"/ack\n")
            subprocess.run(["openssl","verify","-CAfile",str(root/"ca.crt"),"-verify_hostname","localhost",str(broker/"server.crt")],check=True,capture_output=True)
            wrong=subprocess.run(["openssl","verify","-CAfile",str(root/"ca.crt"),"-verify_hostname","wrong.invalid",str(broker/"server.crt")],capture_output=True)
            self.assertNotEqual(wrong.returncode,0)
            for p in root.rglob("*"):
                if p.is_file():
                    self.assertEqual(p.stat().st_mode & 0o777,0o600)
            with self.assertRaises(FileExistsError):
                module.provision(root,"localhost",key)

if __name__=="__main__":
    unittest.main()
