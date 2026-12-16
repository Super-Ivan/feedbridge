"""fnOS package frontend. No directory traversal before explicit user action."""
import errno
import os, sys, ssl, fcntl, socket, struct, ipaddress, subprocess, stat
from pathlib import Path
import service as web
from trust import Trust
from sender import Notice, digest

def private(addr):
    try:
        ip=ipaddress.IPv4Address(addr)
        return any(ip in ipaddress.ip_network(net) for net in ("192.168.0.0/16","10.0.0.0/8","172.16.0.0/12"))
    except ValueError:
        return False

def lan_address(requested):
    interfaces={}
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
        for _,name in socket.if_nameindex():
            if name.startswith(("lo","docker","br-","veth","tun","wg","tailscale","zerotier")):continue
            try:
                data=fcntl.ioctl(s.fileno(),0x8915,struct.pack("256s",name.encode()[:15]))
                ip=socket.inet_ntoa(data[20:24])
                if private(ip):interfaces[name]=ip
            except OSError:continue
    if requested:
        if requested not in interfaces.values():raise Notice("指定的地址不是本机可用的内网 IPv4，请核对 NAS 网络设置。")
        return requested
    try:
        for line in Path("/proc/net/route").read_text().splitlines()[1:]:
            row=line.split()
            if row[1]=="00000000" and row[0] in interfaces:return interfaces[row[0]]
    except OSError:pass
    if len(interfaces)==1:return next(iter(interfaces.values()))
    raise Notice("未能确定 NAS 的内网 IPv4。请确认网卡已连接，或在应用设置中选择指定地址。")

def certificate(state,ip):
    crt,key=state/"admin.crt",state/"admin.key"
    if crt.is_file() and key.is_file():
        check=subprocess.run(["openssl","x509","-in",str(crt),"-noout","-checkend","0","-ext","subjectAltName"],capture_output=True)
        if check.returncode==0 and any(("IP Address:"+ip) in line.strip().split(", ") for line in check.stdout.decode().splitlines()):
            return
    subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","365",
        "-subj","/CN=FeedBridge","-addext","subjectAltName=IP:"+ip,
        "-keyout",str(state/"admin.key.new"),"-out",str(state/"admin.crt.new")],
        check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    (state/"admin.key.new").replace(key)
    (state/"admin.crt.new").replace(crt)

def valid(base,state):
    return (base.is_absolute() and base!=Path("/") and base!=state and base not in state.parents
            and state not in base.parents and not any(ord(c)<32 for c in str(base)))

def directory(base,relative):
    parts=relative.split("/") if relative else []
    web.require(len(parts)<=32 and all(x and not x.startswith(".") and "\\" not in x for x in parts),"请选择下拉列表中的目录。")
    # fnOS may grant search without list access above the authorized root.
    flags=os.O_DIRECTORY|os.O_NOFOLLOW
    fd=os.open("/",flags|os.O_PATH)
    try:
        names=[*base.parts[1:],*parts]
        for i,name in enumerate(names):
            ancestor=i<len(base.parts)-2
            try:
                child=os.open(name,flags|(os.O_PATH if ancestor else os.O_RDONLY),dir_fd=fd)
            except PermissionError:
                if ancestor:
                    raise Notice("无法经过授权目录的上级路径。请检查应用的进入权限，无需开放上级目录列表。") from None
                if i==len(base.parts)-2:
                    raise Notice("无法打开已授权文件夹。请核对飞牛的目录授权及上级路径的进入权限，重启 FeedBridge 后重试。") from None
                raise Notice("无法打开选中的子目录，请检查该目录的读取权限和父目录的进入权限。") from None
            except OSError as e:
                if e.errno in (errno.ENOTDIR,errno.ELOOP,errno.ENOENT):
                    raise Notice("目录不存在或路径包含符号链接，请在飞牛中授权真实目录。") from None
                raise
            os.close(fd)
            fd=child
        # Opening a directory for reading alone doesn't guarantee search access.
        try:
            test=os.open(".",flags|os.O_PATH,dir_fd=fd)
            os.close(test)
        except PermissionError:
            raise Notice("可以列出目录，但不能进入。请为应用开启所选目录的进入权限。") from None
        return fd
    except BaseException:
        os.close(fd)
        raise

class Desktop(web.Local):
    def __init__(self,state):
        super().__init__(state,None)
        self.choice=state/"selection"
        self.legacy=(state/"root").read_text() if (state/"root").is_file() else ""
        self.roots={}
        for raw in os.getenv("TRIM_DATA_ACCESSIBLE_PATHS","").split(":"):
            base=Path(raw)
            if valid(base,state) and ".." not in base.parts:
                self.roots[digest(str(base).encode())]=base
        self.selection=self.choice.read_text() if self.choice.is_file() else ""
        if self.selection:
            try:self.activate(self.selection)
            except (OSError,Notice,ValueError):self.selection=""
    def activate(self,token):
        rid,rel=token.split(":",1)
        web.require(rid in self.roots,"请选择飞牛已授权目录。")
        base=self.roots[rid]
        new=directory(base,rel)
        if self.scope is not None:os.close(self.scope)
        self.scope=new
        self.selected_path=str(base/rel)
        self.selection=token
        self.batch={}
    def identity(self,path):
        if self.selected_path==self.legacy:return super().identity(path)
        return super().identity(self.selected_path+path)
    def run(self,d):
        action=d["action"]
        if action=="status":
            return {**super().run(d),"roots":[[k,str(v)] for k,v in self.roots.items()],
                    "selected":self.selection,"current":self.selected_path if self.selection else ""}
        if action in ("directories","select"):
            rid,rel=d["root"],d["relative"]
            web.require(rid in self.roots,"请先在飞牛中授权目录。")
            if action=="directories":
                fd=directory(self.roots[rid],rel)
                try:
                    with os.scandir(fd) as it:
                        dirs=[]
                        for entry in it:
                            if not entry.name.startswith(".") and entry.is_dir(follow_symlinks=False):
                                dirs.append(entry.name)
                                web.require(len(dirs)<=2000,"子目录过多，请在飞牛中授权更小的目录。")
                        return {"dirs":sorted(dirs)}
                except PermissionError:
                    raise Notice("无法列出所选目录，请检查该目录的读取权限。") from None
                finally:os.close(fd)
            web.require(d.get("confirm") is True)
            self.activate(rid+":"+rel)
            tmp=self.choice.with_suffix(".new")
            tmp.write_text(self.selection)
            tmp.replace(self.choice)
            return {}
        if action in ("list","preview","folder","send","export"):
            web.require(self.scope is not None and d.get("selection")==self.selection,"目录未设置或已切换，请重新解锁并选择。")
            rid,rel=self.selection.split(":",1)
            fd=directory(self.roots[rid],rel)
            try:web.require(os.path.samestat(os.fstat(fd),os.fstat(self.scope)),"目录已变更，请重新选择。")
            finally:os.close(fd)
        return super().run(d)

def start(state):
    web.password=(state/"password").read_bytes()
    web.require(len(web.password.decode())>=6,"请设置至少 6 个字符的管理口令。")
    lock=(state/"session.lock").open("a")
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    ip=lan_address((state/"lan").read_text().strip() if (state/"lan").exists() else "")
    certificate(state,ip)
    web.client=Desktop(state)
    web.browser_auth=Trust(state)
    web.hosts={ip+":18481"}
    web.frame_parents=f"https://{ip}:5667 http://{ip}:5666"
    web.scheme="https://"
    network=ipaddress.ip_network(ip+"/24",strict=False)
    web.Server.verify_request=lambda self,s,addr:ipaddress.ip_address(addr[0]) in network
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version=ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(state/"admin.crt",state/"admin.key")
    try:server=web.Server((ip,18481),web.Handler)
    except OSError:raise Notice("无法监听内网地址，请检查 18481 端口占用。")
    server.socket=tls.wrap_socket(server.socket,server_side=True,do_handshake_on_connect=False)
    (state/"ready").write_text(str(os.getpid()))
    server.serve_forever()

if __name__=="__main__":
    os.umask(0o077)
    try:start(Path(os.environ["TRIM_PKGVAR"]).resolve(strict=True))
    except Notice as error:sys.exit(str(error))
    except (ssl.SSLError,subprocess.SubprocessError,FileNotFoundError):sys.exit("请检查 OpenSSL、证书和安装配置。")
    except OSError:sys.exit("请检查应用数据目录权限及实例状态。")
