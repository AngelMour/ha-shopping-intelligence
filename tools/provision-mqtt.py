"""Offline provisioning of a dedicated report broker. Requires OpenSSL and mosquitto_passwd.

Run on a trusted local machine; never upload output to GitHub or chat.
Creates a new private directory; refuses to overwrite existing material.
The CA signing key is kept separately from the broker files.
"""
import argparse
import ipaddress
import os
from pathlib import Path
import re
import secrets
import subprocess
import json

def provision(destination, hostname, account_key):
    if not re.fullmatch(r"[0-9a-f]{32}",account_key):
        raise ValueError("Invalid account key")
    try:
        ipaddress.ip_address(hostname)
        san="IP:"+hostname
    except ValueError:
        if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?",hostname):
            raise ValueError("Invalid hostname")
        san="DNS:"+hostname
    os.umask(0o077)
    root=Path(destination).resolve()
    root.mkdir(mode=0o700,parents=False,exist_ok=False)
    broker=root/"broker"
    private=root/"private"
    broker.mkdir(mode=0o700)
    private.mkdir(mode=0o700)
    def run(*args):
        subprocess.run(args,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    run("openssl","req","-x509","-newkey","rsa:3072","-nodes","-days","3650","-subj","/CN=Shopping Intelligence Local CA","-addext","basicConstraints=critical,CA:TRUE","-addext","keyUsage=critical,keyCertSign,cRLSign","-keyout",str(private/"ca.key"),"-out",str(root/"ca.crt"))
    run("openssl","req","-newkey","rsa:2048","-nodes","-subj","/CN=Shopping Intelligence MQTT","-keyout",str(broker/"server.key"),"-out",str(private/"server.csr"))
    ext=private/"extensions"
    ext.write_text("subjectAltName="+san+"\nextendedKeyUsage=serverAuth\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n")
    run("openssl","x509","-req","-days","365","-in",str(private/"server.csr"),"-CA",str(root/"ca.crt"),"-CAkey",str(private/"ca.key"),"-CAserial",str(private/"ca.srl"),"-CAcreateserial","-extfile",str(ext),"-out",str(broker/"server.crt"))
    users={"exporter_"+account_key:secrets.token_urlsafe(32),"companion":secrets.token_urlsafe(32)}
    # Hash a temporary plaintext password file in place. No secrets in command arguments.
    password_file=broker/"passwords"
    password_file.write_text("".join(name+":"+password+"\n" for name,password in users.items()))
    try:
        run("mosquitto_passwd","-U",str(password_file))
    except BaseException:
        password_file.unlink(missing_ok=True)
        raise
    (broker/"acl").write_text("user exporter_"+account_key+"\ntopic write shopping-intelligence/v1/"+account_key+"/report\ntopic read shopping-intelligence/v1/"+account_key+"/ack\nuser companion\ntopic read shopping-intelligence/v1/"+account_key+"/report\ntopic write shopping-intelligence/v1/"+account_key+"/ack\n")
    for name,password in users.items():
        (private/(name+".json")).write_text(json.dumps({"username":name,"password":password}))
    for path in root.rglob("*"):
        if path.is_file():
            path.chmod(0o600)
    print("Provisioned private material locally. Transfer only the required files through trusted local channels.")
    print("Broker: broker/ ; public trust certificate: ca.crt ; private credentials and CA key: private/")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination",required=True)
    parser.add_argument("--hostname",required=True)
    parser.add_argument("--account-key",required=True)
    args=parser.parse_args()
    if os.name!="posix":
        parser.error("Provision on a trusted POSIX host with private filesystem permissions")
    provision(args.destination,args.hostname,args.account_key)
