"""Synthetic Radio only. Container has no real credentials or storage."""
import tempfile, ssl, os, sys, json, hashlib
from pathlib import Path
assert os.getenv("LAB_REBIND")=="synthetic"
sys.path.insert(0,"/test/server")
from service import Local
from sender import Radio, Notice, ROOT, DEST, clean
cert=Path("/private/cert.pem")
pin=hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
r=Radio("radio",8443,pin,cert)
cookie=r.post("/auth/login",{"password":Path("/private/password").read_text().strip()})
def admin(action,**params):
    return r.post(ROOT,dict(action=action,**params),{"Cookie":cookie})
def invite():
    return dict(action="pair",target=DEST,pin=pin,confirm=True,code=admin("invite",name="虚构工作台")["pair"])
def reject(client,req,part):
    try:client.run(req)
    except Notice as e:assert part in str(e),str(e)
    else:raise AssertionError("accepted")
with tempfile.TemporaryDirectory() as td:
    folder=Path(td)
    a=Local(folder,None)
    req=invite()
    reject(a,dict(req,pin="0"*64),"指纹不符")
    reject(a,dict(req,code="123456"),"格式")
    reject(a,dict(req,code=req["code"][:-2]+"12" if not req["code"].endswith("12") else req["code"][:-2]+"34"),"不完整")
    assert not a.state.get("source")
    real=Radio.post
    def lost(*args,**kwargs):
        real(*args,**kwargs)
        raise ConnectionResetError()
    Radio.post=lost
    reject(a,req,"同一配对信息")
    Radio.post=real
    b=Local(folder,None)
    b.run(req)
    source=b.state["source"]
    assert source==req["code"].split(".")[0] and not b.state["items"]
    other=folder/"other"
    other.mkdir()
    reject(Local(other,None),req,"另一台")
    doc=clean("虚构的周末".encode())
    b.deliver("demo",doc,confirmed=True)
    before=b.file.read_bytes()
    new=dict(invite(),previousSource=source)
    reject(b,new,"仍有效")
    assert before==b.file.read_bytes()
    admin("revoke",source=source)
    reject(b,dict(new,target="https://127.0.0.1:8443"),"原电台")
    b.run(new)
    c=Local(folder,None)
    assert c.state["source"]!=source and c.state["archives"][0]["items"]["demo"]["status"]=="已送达"
    assert not c.state["items"] and c.identity("/demo")==a.identity("/demo")
    assert c.deliver("demo",doc,confirmed=True).endswith("第 1 版")
    c.deliver("demo",None,confirmed=True)
    print("FPK TLS, wrong code, lost response + restart, used, active rejection, revoked rebind, archive, resend and withdraw OK")
