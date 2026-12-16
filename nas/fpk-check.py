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
assert [(f["field"],f["type"]) for f in fields]==[("fb_root","text"),("fb_lan","text"),("fb_password","password")]
assert "run-as" in Path("config/privilege").read_text() and "package" in Path("config/privilege").read_text()
state=here/"state"
state.mkdir(mode=0o700)
root="/notes/中文 笔记"
password=secrets.token_hex(24)
log=here/"error"
base=dict(os.environ,TRIM_PKGVAR=str(state),TRIM_APPDEST=str(here),TRIM_TEMP_LOGFILE=str(log))
def cmd(which="install",error=None,fail=False,**kwargs):
    log.write_text("")
    opts=base.copy()
    if which=="install":
        opts.update(fb_root=root,fb_password=password,fb_lan=host)
        opts.update(kwargs)
    args=["cmd/install_callback"] if which=="install" else ["cmd/main",which]
    r=subprocess.run(["bash",*args],env=opts,capture_output=True,timeout=10)
    if error or fail:
        assert r.returncode!=0,(which,"unexpected success")
        if error:
            assert error in log.read_text(),(error,log.read_text())
            assert password not in log.read_text() and root not in log.read_text()
            print("diagnostic",log.read_text().strip(),flush=True)
    else:
        assert r.returncode==0,(which,r.returncode,r.stderr.decode()[:240])
if old:
    cmd(fb_root="/notes/禁止")
    cmd("start",fail=True)
    assert not log.read_text()
    print("1.0.0 confirmed silent failure on denied directory",flush=True)
else:
    for key,value,error in [
        ("fb_root","/","绝对路径"),("fb_root","relative","绝对路径"),("fb_root","/notes/缺失","不存在"),
        ("fb_root","/notes/软链","符号链接"),("fb_root","/notes/禁止","无权"),
        ("fb_root",str(here),"重叠"),("fb_root",root+"/公开.md","不是目录"),
        ("fb_password","short","16 个字符"),("fb_lan","192.168.999.1","内网地址"),
        ("fb_lan","0.0.0.0","内网地址")]:
        cmd(error=error,**{key:value})
    assert not (state/"password").exists()
cmd()
assert (state/"root").read_text()==root
for name in ("admin.key","password"):
    assert stat.S_IMODE((state/name).stat().st_mode)==0o600
if not old:
    (state/"root").write_text("/notes/禁止")
    cmd("start",error="无权")
    (state/"root").write_text(root)
    (state/"lan").write_text("192.168.252.55")
    cmd("start",error="无法绑定")
    (state/"lan").write_text(host)
    with socket.socket() as occupied:
        occupied.bind((host,18481))
        occupied.listen(1)
        cmd("start",error="端口占用")
cmd("start")
cmd("status")
ctx=ssl.create_default_context(cafile=str(state/"admin.crt"))
def call(action=None,status=200,source=origin,**opts):
    conn=http.client.HTTPSConnection(host,18481,context=ctx,timeout=5)
    conn.connect()
    assert conn.sock.version() in ("TLSv1.2","TLSv1.3")
    if action:
        data={"action":action,"password":password}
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
call("list",400,path="..")
if not old:
    assert "子目录无权" in call("list",400,path="不可读")["message"]
docs=call("preview",paths=["公开.md","私密.md","跳转.md"])["docs"]
assert docs[0][1]=="虚构随笔" and docs[1][1] is None and docs[2][1] is None
assert call("status")["history"]==[]
print(mode,"TLS SAN, HTTPS, password, origin, scope, redaction, no sends OK",flush=True)
Path("ready").touch()
for _ in range(100):
    if Path("done").exists():break
    time.sleep(.3)
else:raise TimeoutError("client")
cmd("stop")
time.sleep(.4)
cmd("status",fail=True)
if not old:
    cmd(fb_lan="")
    cmd("start")
    conn=http.client.HTTPConnection("127.0.0.1",18481,timeout=3)
    conn.request("GET","/")
    assert conn.getresponse().status==200
    assert not (state/"lan").read_text()
    cmd("stop")
    print("empty field switches to loopback only OK")
