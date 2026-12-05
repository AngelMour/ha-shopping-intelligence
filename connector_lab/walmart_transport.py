"""Read-only MCP stdio transport for an already installed Walmart exporter.

Windows only at this stage. No collection, login, HA calls, or receipt files.
Never log raw MCP messages; the subprocess receives only a minimal environment.
"""
import json
import os
import queue
import subprocess
import threading
from pathlib import Path
from .contracts import Connection

class WalmartTransport:
    def __init__(self, command_file):
        path = Path(command_file).resolve(strict=True)
        if os.name != "nt" or path.name.lower() != "walmart-invoice-mcp.cmd":
            raise ValueError("Use the installed Windows exporter command")
        # Avoid cmd metacharacters in the executable path.
        if any(c in str(path) for c in '%!&|<>^"\n\r'):
            raise ValueError("Unsupported command path")
        token = os.environ.get("WALMART_INVOICE_MCP_TOKEN")
        if not token:
            raise ValueError("Exporter pairing token is required")
        keys = {"PATH","PATHEXT","SYSTEMROOT","WINDIR","COMSPEC","TEMP","TMP",
                "USERPROFILE","APPDATA","LOCALAPPDATA","HOMEDRIVE","HOMEPATH"}
        env = {k:v for k,v in os.environ.items() if k.upper() in keys}
        env["WALMART_INVOICE_MCP_TOKEN"] = token
        self.proc = subprocess.Popen(
            f'cmd.exe /d /s /c ""{path}" --port 8924"',
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", env=env, creationflags=subprocess.CREATE_NO_WINDOW)
        self.messages = queue.Queue(maxsize=32)
        self.seq = 0
        self.closed = False
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        try:
            self._request("initialize",{"protocolVersion":"2024-11-05","capabilities":{},
                "clientInfo":{"name":"shopping-intelligence-lab","version":"0.3"}})
            self._write({"jsonrpc":"2.0","method":"notifications/initialized"})
        except Exception:
            self.close()
            raise
    def _read(self):
        try:
            for line in self.proc.stdout:
                try:
                    msg=json.loads(line)
                    if isinstance(msg,dict) and "id" in msg:
                        self.messages.put(msg,timeout=2)
                except (ValueError,queue.Full):
                    continue
        finally:
            try:
                self.messages.put(None,timeout=1)
            except queue.Full:
                pass
    def _write(self,msg):
        self.proc.stdin.write(json.dumps(msg)+"\n")
        self.proc.stdin.flush()
    def _request(self,method,params,timeout=60):
        self.seq+=1
        self._write({"jsonrpc":"2.0","id":self.seq,"method":method,"params":params})
        try:
            msg=self.messages.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError("Exporter request timed out") from None
        if not msg or msg.get("id")!=self.seq or "error" in msg:
            raise RuntimeError("Exporter response failed: "+method+"; "+("process exited or stdout closed" if not msg else "unexpected response ID" if msg.get("id")!=self.seq else "JSON-RPC error"))
        return msg["result"]
    def _call(self,name,args,timeout=60):
        if name not in {"get_status","export_orders"}:
            raise ValueError("Read-only transport")
        result=self._request("tools/call",{"name":name,"arguments":args},timeout)
        if result.get("isError"):
            raise RuntimeError("Exporter rejected request: "+name)
        if "structuredContent" in result:
            return result["structuredContent"]
        for part in result.get("content",[]):
            if part.get("type")=="text":
                try:
                    return json.loads(part["text"])
                except (ValueError,KeyError):
                    pass
        raise ValueError("Missing structured export")
    def connection(self):
        status=self._call("get_status",{},5)
        return Connection.CONNECTED if status.get("connected") is True else Connection.RECONNECT_REQUIRED
    def export_page(self,offset,limit):
        result=self._call("export_orders",{"provider":"WALMART_US","includeInvoices":True,"offset":offset,"limit":limit})
        return find_records(result)
    def close(self):
        if self.closed:
            return
        self.closed=True
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=3)
        except (OSError,subprocess.TimeoutExpired):
            self.proc.terminate()
            self.proc.wait(timeout=5)
        finally:
            self.proc.stdout.close()
    def __enter__(self):
        return self
    def __exit__(self,*args):
        self.close()

def find_records(value):
    """Reject ambiguous or unrecognized payloads instead of assuming empty page."""
    found=[]
    def visit(x):
        if isinstance(x,list):
            if x and all(isinstance(v,dict) and ("invoice" in v or "summary" in v) for v in x):
                found.append(x)
        elif isinstance(x,dict):
            for k,v in x.items():
                if isinstance(v,list) and not v and k in {"orders","records"}:
                    found.append(v)
                else:
                    visit(v)
    if isinstance(value,list) and not value:
        return []
    visit(value)
    if len(found)!=1:
        raise ValueError("Ambiguous export page")
    return found[0]
