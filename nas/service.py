"""Single-owner NAS sender. Only explicit UI calls read or deliver notes."""
import snapshot, copy
import os, ssl, secrets, stat, json, socket, time, ipaddress, hmac, re, fcntl
from pathlib import Path
from urllib.parse import urlsplit
from http.server import BaseHTTPRequestHandler, HTTPServer
from sender import Sender, Radio, HOST, PORT, clean, digest, encode, Notice, LIMIT, Ed25519PrivateKey

def require(ok, message="请求无效，请重新预览。"):
    if not ok:
        raise Notice(message)

def opened(root, relative, directory=False):
    parts=relative.split("/") if relative else []
    require(all(p and not p.startswith(".") and "\\" not in p for p in parts))
    flags=os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK
    fd=os.dup(root)
    try:
        for i,part in enumerate(parts):
            new=os.open(part,flags|(os.O_DIRECTORY if directory or i<len(parts)-1 else 0),dir_fd=fd)
            os.close(fd)
            fd=new
        if directory:
            entries=[]
            with os.scandir(fd) as it:
                for ent in it:
                    require(len(entries)<2000,"目录过大，请缩小授权范围。")
                    if ent.name.startswith(".") or ent.is_symlink():continue
                    sub=ent.is_dir(follow_symlinks=False)
                    if sub or (ent.is_file(follow_symlinks=False) and allowed(ent.name)):
                        entries.append([ent.name,sub])
            return sorted(entries,key=lambda e:(not e[1],e[0]))
        info=os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_size<=LIMIT and allowed(relative),
                "仅支持 500 KiB 以内的普通 Markdown 或 TXT 文件，不支持硬链接。")
        with os.fdopen(fd,"rb",closefd=False) as f:
            return clean(f.read(LIMIT+1))
    finally:
        os.close(fd)

def collect(root,path):
    queue=[(path,0)]
    files=[]
    visited=0
    while queue:
        parent,depth=queue.pop()
        visited+=1
        require(visited<=100 and depth<=8,"目录超过 100 个或深度超过 8 层，请缩小范围。")
        for name,sub in opened(root,parent,True):
            child=(parent+"/" if parent else "")+name
            if sub:queue.append((child,depth+1))
            else:files.append(child)
            require(len(files)<=500,"超过 500 篇，请选择更小的子目录。")
    return sorted(files)

def allowed(name):
    return Path(name).suffix.lower() in (".md",".markdown",".txt")

def endpoint(u):
    if os.getenv("FB_P4")=="yes":
        require(os.getenv("RADIO_BIND") and u.scheme=="https" and u.hostname==HOST and u.port==PORT,
                "配对目标与当前电台配置不一致，未连接。")
        return "radio",8443
    return u.hostname,u.port or 443

def connect(target,pin,folder):
    u=urlsplit(target)
    require(u.scheme=="https" and not (u.username or u.password or u.query or u.fragment) and u.path in ("","/"))
    ip=ipaddress.IPv4Address(u.hostname)
    require(any(ip in ipaddress.ip_network(c) for c in ("192.168.0.0/16","10.0.0.0/8","172.16.0.0/12","127.0.0.1/32")),"仅支持内网 IPv4 HTTPS 地址。")
    require(re.fullmatch("[0-9a-f]{64}",pin),"请核对 SHA-256 指纹。")
    port=u.port if u.port is not None else 443
    require(port>0)
    # Certificate discovery sends no application data. Pin before the authenticated handshake.
    pem=ssl.get_server_certificate(endpoint(u),timeout=5)
    require(hmac.compare_digest(digest(ssl.PEM_cert_to_DER_cert(pem)),pin),"指纹不符，未发送配对码。")
    cert=folder/"radio.pem"
    tmp=cert.with_suffix(".new")
    tmp.write_text(pem,"ascii")
    tmp.replace(cert)
    return Radio(*endpoint(u),pin,cert)

class Local(Sender):
    def __init__(self,folder,scope):
        self.folder=folder
        self.file=folder/"device.json"
        self.state=json.loads(self.file.read_bytes()) if self.file.exists() else {"seed":secrets.token_hex(32),"items":{}}
        self.key=Ed25519PrivateKey.from_private_bytes(bytes.fromhex(self.state.get("signing",self.state["seed"])))
        self.radio=None
        if self.state.get("source"):
            u=urlsplit(self.state["target"])
            self.radio=Radio(*endpoint(u),self.state["pin"],folder/"radio.pem")
        self.scope=scope
        self.batch={}
    def save(self):
        tmp=self.file.with_suffix(".new")
        with tmp.open("wb") as f:
            f.write(encode(self.state))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,self.file)
    def run(self,d):
        action=d["action"]
        if action=="status":
            return {"snapshots":True,"target":self.state.get("target",""),"source":self.state.get("source",""),"archives":[[v["title"],v["status"],v["event"]["revision"]] for a in self.state.get("archives",[]) for v in a["items"].values()],"history":[[k,v["title"],v["status"],v["event"]["revision"]] for k,v in self.state["items"].items()]}
        if action=="folder":
            return {"paths":collect(self.scope,d["path"])}
        if action=="list":
            return {"entries":opened(self.scope,d["path"],True)}
        if action=="pair":
            previous=self.state.get("source")
            require(d.get("confirm") is True and (d.get("previousSource") or None)==previous,"绑定状态已变更，请刷新工作台再确认。")
            code=d["code"].strip()
            require(re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.[A-Za-z0-9_-]{32}",code),"配对码格式不正确。请复制完整配对信息，不要输入管理口令。")
            pin=d["pin"].lower().replace(":","").strip()
            target=d["target"].strip().removesuffix("/")
            require(re.fullmatch(r"https://[0-9.]+(?::[0-9]+)?",target),"请填写内网 HTTPS 地址和端口，不含网页路径。")
            require(not previous or (target==self.state["target"].removesuffix("/") and pin==self.state["pin"]),"重配仅限原电台和原证书。未更改原绑定。")
            require(not previous or previous!=code.split(".")[0],"这是原设备的配对码，请重新生成。")
            candidate=copy.copy(self)
            candidate.state=copy.deepcopy(self.state)
            if previous:
                candidate.state.setdefault("archives",[]).append({"source":previous,"items":candidate.state["items"]})
                candidate.state["items"]={}
                signing=hmac.digest(bytes.fromhex(self.state["seed"]),("rebind:"+code.split(".")[0]).encode(),"sha256")
                candidate.state["signing"]=signing.hex()
                candidate.key=Ed25519PrivateKey.from_private_bytes(signing)
            candidate.state.update(target=target,pin=pin)
            try:
                candidate.radio=connect(target,pin,self.folder)
                # Keep the signing identity stable across a lost response and restart.
                if not self.file.exists():self.save()
                candidate.pair_code(code,previous)
            except ssl.SSLError:raise Notice("证书验证失败，请检查证书有效期、系统时间和目标地址。")
            except ValueError:raise Notice("请核对内网 IPv4 地址和端口，以及电台是否返回有效回执。")
            except PermissionError:raise
            except OSError:raise Notice("连接或保存失败，请检查地址、端口及存储空间。原绑定未改，请用同一配对信息重试。")
            self.state,self.radio,self.key=candidate.state,candidate.radio,candidate.key
            self.batch={}
            return {"message":"已配对。未投递任何笔记。"}
        if action=="preview":
            self.batch={}
            paths=d["paths"]
            require(isinstance(paths,list) and 0<len(paths)<=50 and len(set(paths))==len(paths),"一次请选择 1 至 50 篇。")
            batch={}
            docs=[]
            reasons=[]
            for path in paths:
                try:
                    doc=opened(self.scope,path)
                    docs.append([path,doc["body"]])
                    batch[path]=doc["digest"]
                    reasons.append("已送达相同内容，投递时跳过，仍可导出" if self.already_sent(self.identity("/"+path),doc) else "")
                except Notice as e:
                    docs.append([path,None])
                    reasons.append(str(e))
                except OSError:
                    docs.append([path,None])
                    reasons.append("文件不可读取，请检查权限或链接。")
            self.nonce=secrets.token_hex(24)
            self.until=time.monotonic()+600
            self.batch=batch
            return {"docs":docs,"reasons":reasons,"nonce":self.nonce}
        manual=action=="export"
        require(d.get("confirm") is True and (manual or self.radio),"请先核对操作并确认。")
        if manual:require(d.get("purpose")=="manual-rss","请单独确认 RSS 导出。")
        if action=="withdraw":
            self.batch={}
            return {"message":self.deliver(d["key"],None,confirmed=True)}
        require((manual or action=="send") and self.batch and d["nonce"]==self.nonce and time.monotonic()<self.until)
        batch,self.batch=self.batch,{}
        docs=[(p,opened(self.scope,p)) for p in batch]
        require(all(doc["digest"]==batch[p] for p,doc in docs),"笔记已有变更，整批未发送，请重新预览。")
        if manual:
            if not self.file.exists():self.save()
            return {"xml":snapshot.export(self.folder,[(self.identity("/"+p),doc) for p,doc in docs])}
        accepted=duplicates=0
        for p in batch:
            key=self.identity("/"+p)
            try:
                # Waiting for a previous receipt may have made the preflight stale.
                doc=opened(self.scope,p)
                require(doc["digest"]==batch[p],"笔记已变更，后续未发送。")
                if self.already_sent(key,doc):
                    duplicates+=1
                    continue
                self.deliver(key,doc,confirmed=True)
            except (Notice,OSError,ValueError) as e:
                reason=str(e) if isinstance(e,Notice) else "连接或保存中断。"
                raise Notice(f"已确认 {accepted} 篇，跳过重复 {duplicates} 篇。{reason}请核对记录并重新预览。") from None
            accepted+=1
        return {"message":f"已确认入箱 {accepted} 篇，跳过重复 {duplicates} 篇。可在记录中撤回。",
                "accepted":accepted,"duplicates":duplicates}


class Handler(BaseHTTPRequestHandler):
    failed={}

    def log_message(self,*args):pass
    def reply(self,status,data,kind="application/json"):
        self.send_response(status)
        self.send_header("Content-Type",kind+"; charset=utf-8")
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'unsafe-inline'; frame-ancestors " + globals().get("frame_parents", "'none'") + "; base-uri 'none'; form-action 'none'")
        self.send_header("X-Content-Type-Options","nosniff")
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        if self.path not in ("/","/ui.js"):return self.reply(404,b"{}")
        js=self.path!="/"
        self.reply(200,Path(__file__).with_name("ui.js" if js else "index.html").read_bytes(),"text/javascript" if js else "text/html")
    def do_POST(self):
        try:
            host=self.headers.get("Host")
            require(self.path=="/api" and host in hosts and self.headers.get("Origin")==scheme+host)
            require(self.headers.get("Content-Type")=="application/json")
            size=int(self.headers.get("Content-Length","0"))
            require(0<size<=65536)
            data=json.loads(self.rfile.read(size))
            auth=globals().get("browser_auth")
            action=data.get("action")
            if auth:
                auth.reload()
                if action=="challenge":return self.reply(200,encode(auth.challenge()))
                if action=="resume":
                    result=auth.resume(data)
                    return self.reply(200 if result else 401,encode(result or {"message":"设备验证已失效，请输入管理口令。"}))
                if "session" in data:
                    if not auth.check(data.pop("session"),action):
                        return self.reply(401,encode({"message":"登录已失效，请重新解锁。"}))
                    if action in ("logout","forget-all"):return self.reply(200,b"{}")
                    return self.reply(200,encode(client.run(data)))
            ip=self.client_address[0]
            now=time.monotonic()
            failures=[t for t in self.failed.get(ip,[]) if t>now-60]
            if len(failures)>=5:
                return self.reply(429,encode({"message":"口令错误次数过多，请一分钟后再试。"}))
            expected=(client.folder/"password").read_bytes() if auth else password
            if not expected or not hmac.compare_digest(data.pop("password","").encode(),expected):
                self.failed[ip]=failures+[now]
                time.sleep(.6)
                raise Notice("管理口令错误。")
            self.failed.pop(ip,None)
            if auth and action=="login":
                return self.reply(200,encode(auth.login(data.get("public"),data.get("fallback"))))
            result=client.run(data)
        except PermissionError:
            return self.reply(400,encode({"message":"当前操作被系统拒绝。读取笔记需要目录读取和进入权限，保存配置需要应用数据目录可写。"}))
        except Notice as e:
            return self.reply(400,encode({"message":str(e)}))
        except Exception:
            return self.reply(400,encode({"message":"操作中断，请检查权限、证书和网络。部分笔记可能已送达，请刷新记录，重新预览后重试。"}))
        self.reply(200,encode(result))

class Server(HTTPServer):
    def get_request(self):
        conn,addr=super().get_request()
        conn.settimeout(6)
        return conn,addr

if __name__=="__main__":
    os.umask(0o077)
    password=Path(os.environ["FB_PASSWORD_FILE"]).read_bytes().strip()
    require(len(password.decode())>=6)
    folder=Path(os.environ["FB_STATE"]).resolve(strict=True)
    root=Path(os.environ["FB_ROOT"])
    require(root.is_absolute() and root.resolve(strict=True)==root and root!=folder and root not in folder.parents and folder not in root.parents)
    lock=(folder/"session.lock").open("a")
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    client=Local(folder,os.open(root,os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW))
    bind="0.0.0.0" if os.getenv("FB_CONTAINER")=="yes" else "127.0.0.1"
    lan=os.getenv("FB_LAN","")
    hosts={"127.0.0.1:18481","localhost:18481"}
    scheme="http://"
    if lan:
        require(ipaddress.IPv4Address(lan) in ipaddress.ip_network("192.168.0.0/16"))
        bind=lan
        hosts={lan+":18481"}
        scheme="https://"
        network=ipaddress.ip_network(lan+"/24",strict=False)
        Server.verify_request=lambda self,s,addr:ipaddress.ip_address(addr[0]) in network
    server=Server((bind,18481),Handler)
    if lan:
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version=ssl.TLSVersion.TLSv1_2
        tls.load_cert_chain(folder/"admin.crt",folder/"admin.key")
        server.socket=tls.wrap_socket(server.socket,server_side=True,do_handshake_on_connect=False)
    server.serve_forever()
