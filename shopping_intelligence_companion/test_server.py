import http.client
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlencode
from unittest.mock import patch
import server

class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data=patch.object(server,"DATA",Path(self.tmp.name))
        self.data.start()
        self.addCleanup(self.data.stop)
        self.proxy=patch.object(server,"SUPERVISOR","127.0.0.1")
        self.proxy.start()
        self.addCleanup(self.proxy.stop)
        self.http=server.ThreadingHTTPServer(("127.0.0.1",0),server.Handler)
        self.thread=threading.Thread(target=self.http.serve_forever,daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)
    def stop(self):
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(timeout=2)
    def request(self,method="GET",user="fixture-a",fields=None):
        conn=http.client.HTTPConnection("127.0.0.1",self.http.server_port,timeout=3)
        headers={"X-Remote-User-Id":user} if user else {}
        body=None
        if fields is not None:
            body=urlencode(fields)
            headers["Content-Type"]="application/x-www-form-urlencoded"
        try:
            conn.request(method,"/",body=body,headers=headers)
            r=conn.getresponse()
            return r.status,r.read().decode()
        finally:
            conn.close()
    def add(self,user="fixture-a",label="Synthetic"):
        return self.request("POST",user,{"csrf":server.csrf(user),"action":"add","retailer":"walmart","household":"tulsa","label":label})
    def test_no_user_denied(self):
        self.assertEqual(self.request(user=None)[0],403)
    def test_non_supervisor_denied(self):
        with patch.object(server,"SUPERVISOR","172.30.32.2"):
            self.assertEqual(self.request()[0],403)
    def test_invalid_csrf(self):
        self.assertEqual(self.request("POST",fields={"csrf":"bad","action":"add"})[0],403)
    def test_add_and_user_isolation(self):
        self.assertEqual(self.add()[0],303)
        self.assertIn("Synthetic",self.request()[1])
        self.assertNotIn("Synthetic",self.request(user="fixture-b")[1])
    def test_escaped_label(self):
        self.assertEqual(self.add(label="<script>alert(1)</script>")[0],303)
        self.assertIn("&lt;script&gt;",self.request()[1])
        self.assertNotIn("<script>",self.request()[1])
    def test_confirmed_removal(self):
        self.add()
        row=server.Handler.store(None,"fixture-a").list_accounts()[0]
        fields={"csrf":server.csrf("fixture-a"),"action":"remove","key":row["account_key"]}
        self.assertEqual(self.request("POST",fields=fields)[0],400)
        fields["confirm"]="yes"
        self.assertEqual(self.request("POST",fields=fields)[0],303)
        self.assertNotIn("Synthetic",self.request()[1])
