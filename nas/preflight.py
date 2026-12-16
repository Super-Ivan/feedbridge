"""Validate fnOS inputs without reading any note or emitting private values."""
from pathlib import Path
import ipaddress
import os
import socket
import sys

def check(setting):
    raw=os.environ.get("fb_root","")
    root=Path(raw)
    state=Path(os.environ["TRIM_PKGVAR"]).resolve()
    if not root.is_absolute() or root==Path("/") or any(ord(c)<32 for c in raw):
        return "请填写专用子目录的绝对路径，不能选择磁盘根目录。"
    if root==state or root in state.parents or state in root.parents:
        return "笔记目录和应用数据目录不能重叠，请另选专用目录。"
    if setting:
        password=os.environ.get("fb_password","")
        if len(password)<16 or password.strip()!=password or any(ord(c)<32 for c in password):
            return "管理口令至少 16 个字符，首尾不要留空格，不能含换行。"
    else:
        try:
            if len((state/"password").read_bytes().strip())<16:
                return "缺少有效管理口令，请检查应用数据目录。"
        except OSError:
            return "无法读取管理口令，请检查应用数据目录权限。"
    lan=os.environ.get("fb_lan","")
    if lan:
        try:
            ip=ipaddress.IPv4Address(lan)
            if ip not in ipaddress.ip_network("192.168.0.0/16") or int(ip)%256 in (0,255):
                raise ValueError
        except ValueError:
            return "HTTPS 地址应为这台 NAS 的 192.168.x.x 内网地址，只填 IP，不带协议和端口。"
    if not setting:
        try:
            import cryptography, yaml
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        except (ImportError,OSError):
            return "缺少 Python 依赖，请让管理员核对 cryptography 和 PyYAML。"
        try:
            with socket.socket() as sock:
                sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                sock.bind((lan or "127.0.0.1",18481))
        except OSError:
            return "无法绑定管理地址，请检查本机 IP 及 18481 端口占用。"
    try:
        if root.resolve(strict=True)!=root:
            return "请填真实目录，不要使用符号链接或上级跳转。"
        if not root.is_dir():
            return "选择的路径不是目录，请填写已有笔记目录。"
        if not os.access(root,os.R_OK|os.X_OK):
            raise PermissionError()
        with os.scandir(root):
            pass
    except (FileNotFoundError,NotADirectoryError):
        return "笔记目录不存在，请核对绝对路径及存储卷是否已挂载。"
    except PermissionError:
        return "应用账号 local.feedbridge 无权读取笔记目录。请在飞牛文件权限中允许应用逐层进入父目录，并只授予所选目录及文件读取权限，无需写入。"
    except (OSError,RuntimeError):
        return "无法打开授权目录，请核对路径、权限和链接。"
    return ""

if __name__=="__main__":
    error=check(sys.argv[1]=="install")
    if error:
        print(error)
        sys.exit(1)
