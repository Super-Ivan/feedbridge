"""Only synthetic data and loopback TLS. Never use the NAS or a real user profile."""
import os, tempfile, secrets, datetime, subprocess, sqlite3, json, time, unittest, socket
from pathlib import Path
from unittest.mock import patch
import tkinter as tk
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import serialization,hashes
import ipaddress
from sender import Sender, Radio, Notice, preview, digest, ROOT
from window import Window

def certs(folder):
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    name=x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME,"test radio")])
    now=datetime.datetime.now(datetime.timezone.utc)
    cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now-datetime.timedelta(days=1))
          .not_valid_after(now+datetime.timedelta(days=1))
          .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),False)
          .sign(key,hashes.SHA256()))
    folder.mkdir()
    (folder/"key.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    (folder/"cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (folder/"session").write_text(secrets.token_hex(40))
    (folder/"password").write_text(secrets.token_hex(20))
    return digest(cert.public_bytes(serialization.Encoding.DER))

class LocalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        src=Path(__file__).resolve().parents[3]
        server=src/"output/p4b/serve.mjs"
        assert server.is_file()
        with socket.socket() as s:
            s.bind(("127.0.0.1",18443))
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.base=Path(tmp.name)
        (cls.base/"data/storage").mkdir(parents=True)
        # P4g 默认登录状态。只写入本轮临时目录。
        (cls.base/"data/storage/.p4-access").write_text('{"v":1,"credential":null,"sessions":[]}',encoding="utf8")
        private=cls.base/"private"
        pin=certs(private)
        cls.password=(private/"password").read_text()
        cls.radio=Radio("127.0.0.1",18443,pin,private/"cert.pem")
        env={k:v for k,v in os.environ.items() if k.upper() in ("PATH","SYSTEMROOT","TEMP","TMP")}
        env.update(P4_LOCAL_ROOT=str(cls.base),OBSIDIAN_RADIO_OWNER_ID="p4-synthetic")
        proc=subprocess.Popen(["node",str(server)],env=env,cwd=cls.base,stdout=subprocess.DEVNULL,
                              creationflags=subprocess.CREATE_NO_WINDOW)
        cls.addClassCleanup(proc.wait,timeout=10)
        cls.addClassCleanup(proc.terminate)
        for i in range(60):
            if proc.poll() is not None:raise RuntimeError("local server failed")
            with socket.socket() as s:
                if not s.connect_ex(("127.0.0.1",18443)):break
            time.sleep(.1)
        else: raise RuntimeError("local startup timeout")

    def test_veto(self):
        path=self.base/"case.md"
        for content in ("这篇#private/工作","#private\n内容","---\nprivate: true\n---\n内容","---\ntags: [private]\n---\n内容",
                        "---\nshare: false\n---\n内容","---\npublish: no\n---\n内容","---\n坏元数据\n正文",
                        *(f"-----BEGIN {kind}PRIVATE KEY-----\nX" for kind in ("RSA ","EC ","")),"%%纯注释%%","<!--secret-->","正文"*90000):
            path.write_text(content,"utf8")
            with self.assertRaises(Notice):preview(path)
        path.write_text('示例\n"password": "虚构的口令"\n保留',"utf8")
        self.assertEqual(preview(path)["body"],"示例\n保留")
        with patch("sender.ctypes.windll.kernel32.GetDriveTypeW",return_value=4):
            with self.assertRaises(Notice):preview(path)
        with self.assertRaises(Notice):Radio(pin="0"*64,cert=self.base/"private/cert.pem")
        with self.assertRaises(Notice):preview(self.base)

    def test_ui_and_recovery(self):
        path=self.base/"路径保密样例.md"
        path.write_text("---\ntags: [radio]\ninternal: 隐私备注\n---\n# 春日手记\n\n一篇虚构的短文 🌱\n%%注释%%\n"
                        "密码: 绝不可送\n[网址](https://example.org/private)\n13800000000 reader@example.org\n![[a.png]]","utf8")
        other=self.base/"不能读取.md"
        other.write_text("无关笔记","utf8")
        folder=self.base/"local"
        client=Sender(folder,self.radio)
        root=tk.Tk()
        root.withdraw()
        view=Window(root,client)
        self.addCleanup(view.close)
        with patch("window.filedialog.askopenfilename",return_value=str(path)),patch.object(client.radio,"post",side_effect=AssertionError("unexpected network")):
            view.pick()
            text=view.text.get("1.0","end-1c")
            for v in ("隐私备注","绝不可送","注释","a.png","https:","138000","reader@","无关笔记","路径保密"):
                self.assertNotIn(v,text)
            self.assertIn("春日手记",text)
            self.assertEqual(view.send["state"],"disabled")
            view.check.invoke()
            with patch("window.messagebox.askyesno",return_value=False):view.send.invoke()
            self.assertFalse(view.checked.get())
            self.assertFalse(client.radio.post.called)
        def finish():
            for i in range(300):
                root.update()
                if not view.busy:return
                time.sleep(.03)
            self.fail("timeout")
        db=sqlite3.connect(self.base/"data/radio.sqlite")
        self.addCleanup(db.close)
        def items():
            return [json.loads(i[0]) for i in db.execute("select data from delivery_items")]
        self.assertEqual(items(),[])
        original=path.read_bytes()
        path.write_text("#private\n发出前文件已变化，此句不可送达","utf8")
        view.check.invoke()
        with patch("window.messagebox.askyesno",return_value=True),patch("window.simpledialog.askstring",return_value=self.password):
            view.send.invoke()
            finish()
        self.assertEqual(items(),[])
        self.assertIsNone(view.draft)
        path.write_bytes(original)
        with patch("window.filedialog.askopenfilename",return_value=str(path)):
            view.pick()
        view.check.invoke()
        with patch("window.messagebox.askyesno",return_value=True),patch("window.simpledialog.askstring",return_value=self.password):
            view.send.invoke()
            finish()
        self.assertEqual(len(items()),1,view.status.get())
        first=items()[0]
        self.assertEqual(first["document"]["body"],text)
        self.assertFalse(first["document"]["allow_edit"])
        self.assertFalse(first["document"]["allow_voice"])
        self.assertNotIn("路径保密",str(first))
        self.assertNotIn("春日手记".encode(),client.file.read_bytes())
        self.assertNotIn(self.password.encode(),client.file.read_bytes())
        self.assertNotIn("body",str(client.state))
        key=client.identity(path)
        path.write_text("# 春日手记\n\n修订后的第二版。","utf8")
        doc=preview(path)
        with self.assertRaises(Notice):client.deliver(key,doc)
        post=self.radio.post
        def lose(*args):
            post(*args)
            raise TimeoutError()
        with patch.object(self.radio,"post",side_effect=lose),self.assertRaises(TimeoutError):
            client.deliver(key,doc,confirmed=True)
        receipt=items()[0]
        self.assertEqual(receipt["revision"],2)
        self.assertEqual(receipt["item_id"],first["item_id"])
        client=Sender(folder,self.radio)
        client.deliver(key,doc,confirmed=True)
        self.assertEqual(items()[0]["event_id"],receipt["event_id"])
        self.assertEqual(db.execute("select count(*) from delivery_receipts").fetchone()[0],2)
        path.unlink()
        view.sender=client
        view.refresh()
        view.tree.selection_set(key)
        root.update()
        with patch("window.messagebox.askyesno",return_value=True):
            view.undo.invoke()
            finish()
        self.assertEqual(items()[0]["operation"],"withdraw")
        self.assertNotIn("document",items()[0])
        self.assertEqual(client.state["items"][key]["status"],"已撤回")
        self.assertEqual(db.execute("select count(*) from jobs").fetchone()[0],0)
        self.assertEqual(db.execute("select count(*) from radio_preferences where name='feeds'").fetchone()[0],0)

if __name__=="__main__":unittest.main(verbosity=2)
