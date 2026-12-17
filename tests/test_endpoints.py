"""只用虚构端点验证解析、容器转发和证书前置检查。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root/'single'),str(root/'nas')]
import sender
if os.name=='nt':
    # 此用例不打开任何文件锁，服务端的 fcntl 模块仅在 Linux 上提供。
    with patch.dict(sys.modules,fcntl=types.ModuleType('fcntl')):
        import service
else:
    import service


class Endpoints(unittest.TestCase):
    def test_admin_config(self):
        with tempfile.TemporaryDirectory() as folder:
            f=Path(folder)/'radio.local.json'
            self.assertEqual(sender.radio_settings(f,{}),('127.0.0.1',18080,''))
            conf=dict(host='10.47.0.20',port=18080,sha256='a'*64)
            f.write_text(json.dumps(conf))
            self.assertEqual(sender.radio_settings(f,{'RADIO_BIND':'10.47.0.21'}),('10.47.0.20',18080,'a'*64))
            for bad in [dict(host='8.8.8.8'),dict(host='127.0.0.2'),dict(host='a.invalid'),
                        dict(port=0),dict(port=65536),dict(sha256='wrong'),dict(extra=1)]:
                f.write_text(json.dumps({**conf,**bad}))
                with self.assertRaises(ValueError):
                    sender.radio_settings(f,{})

    def test_container_and_standalone(self):
        url=urlsplit('https://10.47.0.20:18080')
        with patch.dict(os.environ,FB_P4='yes',RADIO_BIND='10.47.0.20'),\
                patch.multiple(service,HOST='10.47.0.20',PORT=18080):
            self.assertEqual(service.endpoint(url),('radio',8443))
            for other in ('http://10.47.0.20:18080','https://10.47.0.21:18080','https://10.47.0.20:18443'):
                with self.assertRaises(sender.Notice):
                    service.endpoint(urlsplit(other))
            with patch.dict(os.environ,FB_P4='no'):
                self.assertEqual(service.endpoint(url),('10.47.0.20',18080))

    def test_missing_pin(self):
        with self.assertRaises(sender.Notice):
            sender.Radio(pin='')

    def test_wrong_pin_before_pairing(self):
        with patch.dict(os.environ,FB_P4='no'),patch.object(service.ssl,'get_server_certificate',return_value='stub'),\
                patch.object(service.ssl,'PEM_cert_to_DER_cert',return_value=b'wrong'),patch.object(service,'Radio') as connection:
            with tempfile.TemporaryDirectory() as folder, self.assertRaises(sender.Notice):
                service.connect('https://10.47.0.20:18080','a'*64,Path(folder))
            connection.assert_not_called()
