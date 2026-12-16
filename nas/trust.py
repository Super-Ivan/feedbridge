"""Remember non-exportable browser keys, never the management password."""
import base64, json, os, secrets, time
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives import hashes
from cryptography.exceptions import InvalidSignature
from sender import digest, Notice

class Trust:
    def __init__(self,folder):
        self.file=folder/"trusted-browsers.json"
        self.sessions={}
        self.challenges={}
        self.revision=None
        self.reload()
    def reload(self):
        current=self.file.stat().st_mtime_ns if self.file.exists() else 0
        if current!=self.revision:
            self.keys=json.loads(self.file.read_bytes()) if current else {}
            self.sessions.clear()
            self.challenges.clear()
            self.revision=current
    def store(self,keys):
        tmp=self.file.with_suffix(".new")
        with tmp.open("wb") as f:
            f.write(json.dumps(keys).encode())
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,self.file)
        self.keys=keys
        self.revision=self.file.stat().st_mtime_ns
    def session(self,device):
        now=time.monotonic()
        self.sessions={k:v for k,v in self.sessions.items() if v[1]>now}
        if len(self.sessions)>=128:self.sessions.pop(next(iter(self.sessions)))
        token=secrets.token_urlsafe(32)
        self.sessions[digest(token.encode())]=(device,now+86400)
        return {"session":token,"device":device}
    def login(self,public,fallback=False):
        if not public:
            if fallback is not True:return self.session("")
            # An HTTPS app framed by HTTP fnOS has no WebCrypto in Chromium.
            # Keep only a hash of the random per-browser credential on the NAS.
            token=secrets.token_urlsafe(32)
            device=digest(token.encode())
            self.register(device,"opaque")
            return {**self.session(device),"token":token}
        try:
            point=base64.b64decode(public,validate=True)
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(),point)
        except (TypeError,ValueError):raise Notice("设备密钥无效，取消记住设备后重试。") from None
        device=digest(point)
        self.register(device,public)
        return self.session(device)
    def register(self,device,public):
        keys=dict(self.keys)
        if device not in keys and len(keys)>=64:raise Notice("已记住 64 台设备，请先取消勾选并登录，清除旧设备。")
        keys[device]=public
        self.store(keys)
    def challenge(self):
        now=time.monotonic()
        self.challenges={k:v for k,v in self.challenges.items() if v>now}
        if len(self.challenges)>=64:self.challenges.pop(next(iter(self.challenges)))
        nonce="FeedBridge-v1."+secrets.token_urlsafe(32)
        self.challenges[nonce]=now+60
        return {"nonce":nonce}
    def resume(self,data):
        if isinstance(data.get("token"),str):
            fingerprint=digest(data["token"].encode())
            return self.session(fingerprint) if self.keys.get(fingerprint)=="opaque" else None
        nonce=data.get("nonce","")
        device=data.get("device","")
        if self.challenges.pop(nonce,0)<=time.monotonic() or device not in self.keys or self.keys[device]=="opaque":return None
        try:
            key=ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(),base64.b64decode(self.keys[device]))
            sig=base64.b64decode(data["proof"],validate=True)
            if len(sig)!=64:return None
            key.verify(encode_dss_signature(int.from_bytes(sig[:32],"big"),int.from_bytes(sig[32:],"big")),nonce.encode(),ec.ECDSA(hashes.SHA256()))
        except (KeyError,TypeError,ValueError,InvalidSignature):return None
        return self.session(device)
    def check(self,session,action):
        identity=digest(session.encode())
        device,expires=self.sessions.get(identity,("",0))
        if expires<=time.monotonic() or (device and device not in self.keys):return False
        if action=="forget-all":
            self.store({})
            self.sessions.clear()
            self.challenges.clear()
        elif action=="logout":
            if device:
                self.store({k:v for k,v in self.keys.items() if k!=device})
                self.sessions={k:v for k,v in self.sessions.items() if v[0]!=device}
            self.sessions.pop(identity,None)
        return True
