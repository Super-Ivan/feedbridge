"""Run inside a disposable non-root, offline container with only synthetic fixtures."""
import os, json, sys, ssl, time, http.client, subprocess, secrets, socket, stat
from pathlib import Path

mode=sys.argv[1]
host="192.168.252.10"
here=Path("/work")
os.chdir(here)
origin="https://"+host+":18481"
if mode=="inside":
    ctx=ssl.create_default_context(cadata=sys.stdin.read())
    conn=http.client.HTTPSConnection(host,18481,context=ctx,timeout=5)
    conn.request("GET","/")
    resp=conn.getresponse()
    assert resp.status==200 and b"FeedBridge" in resp.read()
    conn.close()
    print("same /24 peer verified SAN, certificate and page")
    sys.exit(0)
if mode=="outside":
    with socket.create_connection((host,18481),timeout=4) as sock:
        try:
            data=sock.recv(1)
        except ConnectionResetError:
            data=b""
        assert data==b""
    print("outside /24 rejected before TLS")
    sys.exit(0)
old=mode=="1.0.0"
assert os.geteuid()!=0
for name in ("/test.fpk","app.tgz"):
    subprocess.run(["tar","xzf",name],check=True)
fields=json.loads(Path("wizard/install").read_text())[0]["items"]
assert [f["field"] for f in fields]==["fb_password","fb_lan"]
assert json.loads(Path("ui/config").read_text())[".url"]["local.feedbridge.Application"]["protocol"]=="https"
state=here/"state"
state.mkdir(mode=0o700)
password="测试六字口令"
assert len(password)==6
log=here/"error"
base=dict(os.environ,TRIM_PKGVAR=str(state),TRIM_APPDEST=str(here),TRIM_TEMP_LOGFILE=str(log))
def cmd(which="install",error=None,**kwargs):
    log.write_text("")
    opts=base.copy()
    opts.update(kwargs)
    args=["cmd/"+which+"_callback"] if which in ("install","config") else ["cmd/main",which]
    r=subprocess.run(["bash",*args],env=opts,capture_output=True,timeout=15)
    if error:
        assert r.returncode!=0 and error in log.read_text(),(which,log.read_text())
    else:assert r.returncode==0,(which,r.returncode,log.read_text())
cmd(error="至少 6",fb_password="12345")
cmd(error="至少 6",fb_password="      ")
cmd(error="内网",fb_password=password,fb_lan="0.0.0.0")
cmd(fb_password="123456")
cmd("config",fb_password=password,fb_lan="")
cmd("start")
cmd("status")
cert=(state/"admin.crt").read_bytes()
for name in ("admin.key","password"):
    assert stat.S_IMODE((state/name).stat().st_mode)==0o600
ctx=ssl.create_default_context(cafile=str(state/"admin.crt"))
def call(action=None,status=200,source=origin,**opts):
    conn=http.client.HTTPSConnection(host,18481,context=ctx,timeout=5)
    conn.connect()
    assert conn.sock.version() in ("TLSv1.2","TLSv1.3")
    if action:
        data={"action":action} if action in ("challenge","resume") or "session" in opts else {"action":action,"password":password}
        data.update(opts)
        conn.request("POST","/api",json.dumps(data),{"Origin":source,"Content-Type":"application/json"})
    else:conn.request("GET","/")
    resp=conn.getresponse()
    assert resp.status==status,(action,resp.status)
    if source!=origin:
        conn.close()
        return
    return json.loads(resp.read()) if action else resp.read()
assert b"FeedBridge" in call()
call("status",400,password="bad")
call("status",400,source="https://other.invalid")
assert call("status")["roots"]==[]
call("list",400,path="")
cmd("stop")
time.sleep(.3)
cmd("config",fb_password="",fb_lan=host)
nested=mode in ("1.1.2","1.1.3","1.1.4","1.2.0")
if nested:
    vault="/notes/vol2/1000/样例目录/example_vault"
    base["TRIM_DATA_ACCESSIBLE_PATHS"]=vault+":/notes/禁止:/notes/软链:/notes/拒绝/上级/目标"
    cmd("start")
    choices={v:k for k,v in call("status")["roots"]}
    assert len(choices)==4
    rid=choices[vault]
    if mode=="1.1.2":
        assert "子目录无权读取" in call("directories",400,root=rid,relative="")["message"]
        print("1.1.2 reproduced misleading subdirectory denial before selecting a child")
    else:
        assert "iframe" in Path("ui/config").read_text()
        assert "随笔" in call("directories",root=rid,relative="")["dirs"]
        call("select",root=rid,relative="",confirm=True)
        selected=call("status")["selected"]
        assert ["随笔",True] in call("list",selection=selected,path="")["entries"]
        assert call("preview",selection=selected,paths=["随笔/观察.md"])["docs"][0][1]=="虚构的观察"
        assert "已授权文件夹" in call("directories",400,root=choices["/notes/禁止"],relative="")["message"]
        assert "上级路径" in call("directories",400,root=choices["/notes/拒绝/上级/目标"],relative="")["message"]
        assert "符号链接" in call("directories",400,root=choices["/notes/软链"],relative="")["message"]
        assert "选中的子目录" in call("directories",400,root=rid,relative="不可读")["message"]
        call("directories",400,root=rid,relative="../")
        print(mode,"traverses search-only ancestors; root selection, child listing, preview, denied ACLs and symlink rejection OK")
    cmd("stop")
    time.sleep(.3)
base["TRIM_DATA_ACCESSIBLE_PATHS"]="/notes:/work:/"
cmd("start")
assert cert==(state/"admin.crt").read_bytes()
roots=call("status")["roots"]
assert len(roots)==1 and roots[0][1]=="/notes"
rid=roots[0][0]
assert "中文 笔记" in call("directories",root=rid,relative="")["dirs"]
call("directories",400,root=rid,relative="../work")
call("directories",400,root="other",relative="")
call("directories",400,root=rid,relative="禁止")
call("select",400,root=rid,relative="中文 笔记")
call("select",root=rid,relative="中文 笔记",confirm=True)
selection=call("status")["selected"]
assert call("status")["current"]=="/notes/中文 笔记"
assert all(item[0]!="跳转.md" for item in call("list",selection=selection,path="")["entries"])
docs=call("preview",selection=selection,paths=["公开.md","私密.md","跳转.md"])["docs"]
assert docs[0][1]=="虚构随笔" and docs[1][1] is None and docs[2][1] is None
if mode!="1.1.0":
    import xml.etree.ElementTree as ET
    req=dict(nonce=call("preview",selection=selection,paths=["公开.md","私密.md"])["nonce"],selection=selection)
    call("export",400,**req)
    call("export",400,confirm=True,**req)
    xml=call("export",confirm=True,purpose="manual-rss",**req)["xml"]
    rss=ET.fromstring(xml)
    assert len(rss.findall("./channel/item"))==1 and "虚构秘密" not in xml
    assert call("status")["history"]==[]
    print("independent RSS consent, private exclusion, zero push OK")
cmd("stop")
time.sleep(.3)
cmd("config",fb_lan="")
cmd("start")
assert call("status")["selected"]==selection
call("select",root=rid,relative="",confirm=True)
call("list",400,path="",selection=selection)
cmd("stop")
time.sleep(.3)
base.pop("TRIM_DATA_ACCESSIBLE_PATHS")
cmd("start")
assert call("status")["current"]==""
call("list",400,path="",selection=rid+":")
if mode in ("1.1.4","1.2.0"):
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    from cryptography.hazmat.primitives import serialization,hashes
    from base64 import b64encode
    private=ec.generate_private_key(ec.SECP256R1())
    public=b64encode(private.public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint)).decode()
    auth=call("login",public=public)
    call("status",session=auth["session"])
    call("status",401,session="unknown")
    cmd("stop")
    time.sleep(.3)
    cmd("start")
    def proof():
        nonce=call("challenge")["nonce"]
        r,s=decode_dss_signature(private.sign(nonce.encode(),ec.ECDSA(hashes.SHA256())))
        return dict(device=auth["device"],nonce=nonce,proof=b64encode(r.to_bytes(32,"big")+s.to_bytes(32,"big")).decode())
    signed=proof()
    session=call("resume",**signed)["session"]
    call("resume",401,**signed)
    call("status",session=session)
    call("logout",session=session)
    call("resume",401,**proof())
    auth=call("login",public=public)
    cmd("config",fb_password="654321")
    call("resume",401,**proof())
    call("status",401,session=auth["session"])
    call("login",400)
    cmd("config",fb_password=password)
    auth=call("login",public=public)
    call("forget-all",session=auth["session"])
    call("resume",401,**proof())
    call("status")
    fallback=call("login",fallback=True)
    assert fallback["token"] not in (state/"trusted-browsers.json").read_text()
    resumed=call("resume",token=fallback["token"])["session"]
    call("logout",session=resumed)
    call("resume",401,token=fallback["token"])
    print("iframe compatibility token verified and revoked")
    print("browser trust, restart, replay rejection, logout, password reset, revoke all OK")
for i in range(5):call("status",400,password="bad")
call("status",429,password="bad")
print("6 characters, auto LAN, explicit IP, no root, dropdown, selection, restart, revocation, 429 OK",flush=True)
Path("ready").touch()
for _ in range(100):
    if Path("done").exists():break
    time.sleep(.3)
else:raise TimeoutError("client")
cmd("stop")
time.sleep(.4)
