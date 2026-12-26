"""FeedBridge manual delivery. No scanner, public export or production methods."""
import base64
import ctypes
import hashlib
import hmac
import ipaddress
import sys
import http.client
import json
import os
from pathlib import Path
import re
import ssl
import stat
import time
import uuid
from datetime import datetime, timezone

if os.name=='nt':
    import win32crypt
import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

def radio_settings(path, env):
    if path.is_symlink():
        raise ValueError("不支持配置链接")
    if path.exists():
        if not path.is_file() or path.stat().st_size>1024:
            raise ValueError("请核对接收端配置")
        config=json.loads(path.read_text("utf-8-sig"))
        if not isinstance(config,dict) or set(config)!={"host","port","sha256"}:
            raise ValueError("请核对接收端字段")
        host,port,pin=config["host"],config["port"],config["sha256"]
    else:
        host=env.get("RADIO_BIND","127.0.0.1")
        port=int(env.get("RADIO_PORT","18080"))
        pin=env.get("RADIO_CERT_SHA256","")
    networks=("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16","127.0.0.1/32")
    if (not isinstance(host,str) or not any(ipaddress.IPv4Address(host) in ipaddress.IPv4Network(n) for n in networks)
            or type(port) is not int or not 1024<=port<=65535
            or not isinstance(pin,str) or (pin and not re.fullmatch("[a-f0-9]{64}",pin))):
        raise ValueError("接收端地址、端口或指纹无效")
    return host,port,pin


_CONFIG=Path(sys.executable if getattr(sys,"frozen",False) else __file__).resolve().with_name("radio.local.json")
HOST, PORT, PIN = radio_settings(_CONFIG,os.environ)
DEST = f"https://{HOST}:{PORT}"
ROOT = "/settings/bridge"
LIMIT = 512000

class Notice(Exception):
    """Only messages explicitly designed for display are exposed to the UI."""

def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf8")

def digest(data):
    return hashlib.sha256(data).hexdigest()

def preview(path):
    path = Path(path)
    if not path.is_absolute() or path.drive.startswith("\\\\") or ":" in path.name or path.suffix.lower() not in (".md", ".markdown", ".txt"):
        raise Notice("请选择本机的单个 Markdown 或 TXT 文件。")
    if ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(path.anchor)) not in (2,3,6):
        raise Notice("请先将选定笔记复制到本机磁盘，不能从映射网络驱动器投递。")
    for part in [*reversed(path.parents), path]:
        if part.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise Notice("不能使用符号链接、联接或云端占位文件。请先复制为本机文件。")
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > LIMIT:
        raise Notice("请选择普通文件，最大 500 KiB，不支持硬链接。")
    with path.open("rb") as f:
        if not os.path.samestat(os.fstat(f.fileno()), info):
            raise Notice("文件已更换，请重新选择。")
        raw = f.read(LIMIT+1)
    return clean(raw)

def clean(raw):
    if len(raw) > LIMIT:
        raise Notice("文件超出 500 KiB。")
    try:
        text = raw.decode("utf-8-sig").replace("\r\n","\n").replace("\r","\n").strip()
    except UnicodeError:
        raise Notice("请选择 UTF-8 编码的笔记。") from None
    if re.search(r"[\x00-\x08\x0b-\x1f\u202a-\u202e\u2066-\u2069]",text):
        raise Notice("检测到不可见控制字符，无法可靠预览。")
    if re.search(r"(?i)-----BEGIN [^-]*PRIVATE KEY",text):
        raise Notice("检测到私钥内容，禁止投递。")
    if re.search(r"(?i)#private(?![a-z0-9_-])",text):
        raise Notice("已拦截标记为私密的笔记。")
    if text.startswith("---") and re.match(r"^---[ \t]*(?:\n|$)",text):
        head = re.match(r"^---[ \t]*\n(.*?)^---[ \t]*(?:\n|$)", text, re.S|re.M)
        if not head or len(head[1])>32768:
            raise Notice("元数据没有正常结束或过长，已停止。")
        try:
            meta = yaml.compose(head[1], Loader=yaml.SafeLoader)
            if meta is not None:
                if not isinstance(meta,yaml.MappingNode):
                    raise ValueError()
                for key,value in meta.value:
                    if not isinstance(key,yaml.ScalarNode) or key.value=="<<":
                        raise ValueError()
                    k=key.value.lower().strip()
                    if k in ("private","publish","share"):
                        safe=("false","no","0","off") if k=="private" else ("true","yes","1","on")
                        if not isinstance(value,yaml.ScalarNode) or value.value.strip().lower() not in safe:
                            raise Notice("笔记禁止分享，已拦截。")
                    if k in ("tag","tags"):
                        if re.search(r"(?i)(?<!\w)private(?!\w)",head[1][value.start_mark.index:value.end_mark.index]):
                            raise Notice("标签包含 private，已拦截。")
                        tags=value.value if isinstance(value,yaml.SequenceNode) else [value]
                        for tag in tags:
                            if not isinstance(tag,yaml.ScalarNode):
                                raise Notice("标签格式异常，已拦截。")
                            if re.search(r"(?i)(?<!\w)private(?!\w)",tag.value):
                                raise Notice("标签包含 private，已拦截。")
        except (yaml.YAMLError,RecursionError,ValueError):
            raise Notice("无法安全识别元数据，已停止。") from None
        text=text[head.end():]
    if re.search(r"(?im)^\s*(?:private\s*:\s*(?:yes|true|on|1)|(?:share|publish)\s*:\s*(?:no|false|off|0))\s*$",text):
        raise Notice("正文包含禁止分享的声明，已拦截。")
    text=re.sub(r"%%.*?(?:%%|\Z)|<!--.*?(?:-->|\Z)","",text,flags=re.S)
    lines=[]
    fence=""
    for line in text.splitlines():
        m=re.match(r"^\s*(\x60{3,}|~{3,})",line)
        if fence:
            if m and line.strip()==m[1] and m[1].startswith(fence):
                fence=""
            continue
        if m:
            fence=m[1]
            continue
        if re.search(r"(?i)(api[_ -]?key|password|secret|token|authorization|密码|密钥|口令)[\x22\x27]?\s*[:=：]|::|BEGIN .*PRIVATE KEY",line):
            if "PRIVATE KEY" in line.upper():
                raise Notice("检测到私钥内容，禁止投递。")
            continue
        line=re.sub(r"!?\[\[[^]]+\]\]|!\[[^]]*\]\([^)]*\)","",line)
        line=re.sub(r"\[([^]]+)\]\([^)]*\)",r"\1",line)
        line=re.sub(r"(?i)https?://\S+|(?:[a-z]:\\|\\\\|/(?:home|Users|mnt)/)\S+","〔链接或路径〕",line)
        line=re.sub(r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.\w+","〔邮箱〕",line)
        line=re.sub(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)|(?<!\d)\d{17}[\dxX](?!\d)","〔号码〕",line)
        line=re.sub(r"(?i)\b(?:sk-|ghp_|github_pat_)[\w-]{8,}","〔密钥〕",line)
        line=re.sub(r"(^|\s)#[\w/-]+",r"\1",line)
        lines.append(re.sub(r"^#{1,6}\s+","",line).rstrip())
    body=re.sub(r"\n{3,}","\n\n","\n".join(lines)).strip()
    if not body:
        raise Notice("脱敏后没有可投递的正文。")
    if len(body)>80000 or len(encode(body))>480000:
        raise Notice("正文超出投递上限，请精简后重试。")
    return {"title":body.splitlines()[0][:90],"body":body,"format":"text/plain","extent":"full",
            "digest":digest(body.encode()),"allow_edit":False,"allow_voice":False}

class Radio:
    def __init__(self,host=HOST,port=PORT,pin=PIN,cert=None):
        if not re.fullmatch("[0-9a-f]{64}",pin):
            raise Notice("请先核对电台公开证书和 SHA-256 指纹。")
        self.host,self.port=host,port
        self.tls=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        pem=Path(cert or Path(__file__).with_name("radio.pem")).read_text("ascii")
        if digest(ssl.PEM_cert_to_DER_cert(pem))!=pin:
            raise Notice("电台证书指纹不匹配，请联系管理员。")
        self.tls.load_verify_locations(cadata=pem)
        self.pin=pin

    def post(self,path,body,headers=None):
        conn=http.client.HTTPSConnection(self.host,self.port,timeout=8,context=self.tls)
        try:
            conn.connect()
            if digest(conn.sock.getpeercert(True))!=self.pin:
                raise Notice("证书指纹不匹配，未发送。")
            conn.request("POST",path,encode(body),{"Content-Type":"application/json",**(headers or {})})
            response=conn.getresponse()
            if response.status not in (200,204):
                if response.status==403:
                    try: reason=json.loads(response.read(1024)).get("reason")
                    except (ValueError,AttributeError): reason=None
                    message={
                        "invalid_invite":"配对码不完整、已撤销或不属于该电台。请在目标 Radio 重新复制配对信息。",
                        "expired_invite":"配对码已超过 10 分钟，请重新复制配对信息。",
                        "used_invite":"此码已绑定另一台设备，请为当前工作台单独生成配对信息。",
                        "previous_active":"原设备仍有效或无法核实撤销状态。请先在原工作台撤回需要移除的笔记，再到 Radio 撤销原设备。",
                        "inactive_device":"设备已被撤销或不存在。请展开「重新配对」，粘贴新配对信息。",
                        "invalid_time":"设备时间与电台相差超过 90 秒或缺少时间签名，请同步时间。"
                    }.get(reason)
                    if message: raise Notice(message)
                    if path.endswith("/pair"): raise Notice("电台拒绝配对。请检查地址并使用 10 分钟内的新配对码。")
                raise Notice({401:"电台密码不正确。",403:"签名未通过，请核对设备授权、密钥和系统时间。",
                              409:"版本冲突，请先核查收件箱。",429:"操作过于频繁，请稍后重试。"}.get(response.status,"电台未接受请求，请核对版本或网络。"))
            if path=="/auth/login":
                return response.getheader("Set-Cookie","").split(";")[0]
            return json.loads(response.read(8192))
        finally:
            conn.close()

class Sender:
    def __init__(self,folder,radio):
        self.folder=Path(folder)
        self.folder.mkdir(exist_ok=True,parents=True)
        self.radio=radio
        self.file=self.folder/"投递记录.bin"
        if self.file.exists():
            self.state=json.loads(win32crypt.CryptUnprotectData(self.file.read_bytes(),None,None,None,1)[1])
        else:
            self.state={"seed":os.urandom(32).hex(),"items":{}}
        self.key=Ed25519PrivateKey.from_private_bytes(bytes.fromhex(self.state["seed"]))

    def save(self):
        protected=win32crypt.CryptProtectData(encode(self.state),"Radio",None,None,None,1)
        tmp=self.file.with_suffix(".new")
        with tmp.open("wb") as f:
            f.write(protected)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,self.file)

    def pair(self,password):
        if self.state.get("source"):
            return
        cookie=self.radio.post("/auth/login",{"password":password})
        if not cookie.startswith("__Host-radio-p4="):
            raise Notice("无法确认新版电台身份。")
        pair=self.radio.post(ROOT,{"action":"invite","name":"单篇投递 · Windows"},{"Cookie":cookie})["pair"]
        self.pair_code(pair)

    def pair_code(self,pair,previous=None):
        pub=self.key.public_key().public_bytes(Encoding.DER,PublicFormat.SubjectPublicKeyInfo)
        payload={"pair":pair,"publicKey":base64.b64encode(pub).decode()}
        if previous:payload["previousSource"]=previous
        result=self.radio.post(ROOT+"/v1/pair",payload)
        if previous and result.get("previousRevoked") is not True:
            raise Notice("电台未确认原设备已撤销，请先升级 Radio。原记录已保留。")
        if result["source_id"]!=pair.split(".")[0]:
            raise Notice("配对回执不一致。")
        self.state["source"]=result["source_id"]
        self.save()

    def identity(self,path):
        return hmac.digest(bytes.fromhex(self.state["seed"]),os.path.normcase(os.path.abspath(path)).encode(),"sha256").hex()

    def send_preview(self,path,identity,doc,password=None,*,confirmed=False):
        if confirmed is not True:
            raise Notice("尚未确认，不会发送。")
        def check():
            try:
                if self.identity(path)!=identity or preview(path)!=doc:
                    raise Notice("预览已变化，请重新选择并核对。")
            except OSError:
                raise Notice("文件不可读，请重新选择。") from None
        check()
        if password:
            self.pair(password)
            check()
        return self.deliver(identity,doc,confirmed=True)

    def already_sent(self,identity,doc):
        old=self.state["items"].get(identity)
        return bool(old and old["status"]=="已送达" and old["digest"]==doc["digest"])

    def deliver(self,identity,doc,*,confirmed=False):
        if confirmed is not True:
            raise Notice("尚未确认，不会发送。")
        items=self.state["items"]
        old=items.get(identity)
        if doc is None and (not old or old["status"]=="已撤回"):
            raise Notice("没有可撤回的记录。")
        if doc and (doc["allow_edit"] is not False or doc["allow_voice"] is not False or digest(doc["body"].encode())!=doc["digest"]):
            raise Notice("预览已变更，请重新选择。")
        signature=doc["digest"] if doc else "withdraw"
        if doc and self.already_sent(identity,doc):
            return "相同内容已送达，无需重复投递。"
        if not old or old["digest"]!=signature:
            event={"schema_version":1,"event_id":str(uuid.uuid4()),"source_id":self.state["source"],
                   "item_id":old["event"]["item_id"] if old else str(uuid.uuid4()),
                   "revision":old["event"]["revision"]+1 if old else 1,
                   "operation":"upsert" if doc else "withdraw",
                   "updated_at":datetime.now(timezone.utc).isoformat(timespec="milliseconds")}
            items[identity]={"event":event,"title":doc["title"] if doc else old["title"],
                             "digest":signature,"status":"待核实"}
        record=items[identity]
        self.save()
        event=dict(record["event"])
        if doc:
            event["document"]=doc
        stamp=str(int(time.time()*1000))
        sig=self.key.sign(("delivery.v1\n"+stamp+"\n"+digest(encode(event))).encode())
        result=self.radio.post(ROOT+"/v1/events",event,{"X-Feed-Time":stamp,
            "X-Feed-Signature":base64.urlsafe_b64encode(sig).decode().rstrip("=")})
        if result.get("event_id")!=event["event_id"] or result.get("status")!="accepted":
            raise Notice("未拿到匹配回执，请先核实收件箱。")
        record["status"]="已送达" if doc else "已撤回"
        self.save()
        return record["status"]+" · 第 "+str(event["revision"])+" 版"
