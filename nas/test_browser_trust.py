"""Offline Playwright harness for the two fnOS desktop origins. No real requests."""
from pathlib import Path
p=Path(__file__).resolve().parent
from playwright.sync_api import sync_playwright
from tempfile import TemporaryDirectory
import json,sys
sys.path[:0]=[str(p),str(p.parent/'single')]
from trust import Trust
origin="https://192.168.252.10:18481"
def handle(route):
 url=route.request.url
 if url.endswith("/desk"):return route.fulfill(content_type="text/html",body='<iframe src="'+origin+'/"></iframe>')
 if url==origin+"/":return route.fulfill(path=p/'index.html')
 if url==origin+"/ui.js":return route.fulfill(body=(p/'trust.js').read_text('utf8')+(p/'ui.js').read_text('utf8'),content_type="text/javascript")
 if url!=origin+"/api":return route.abort()
 d=route.request.post_data_json
 a=d["action"]
 actions.append(a)
 if a=="login":
  assert d["password"]=="123456"
  result=auth.login(d.get("public"),d.get("fallback"))
 elif a=="challenge":result=auth.challenge()
 elif a=="resume":result=auth.resume(d)
 else:
  assert "password" not in d
  if not auth.check(d["session"],a):result=None
  elif a=="pair":
   assert d["target"]=="https://192.168.252.10:18080" and d["pin"]=="a"*64
   assert d["confirm"] is True and d["code"]==sample
   result={"message":"模拟配对成功"}
  else:result={"roots":[],"selected":"","current":"","history":[],"snapshots":True,"target":""}
 route.fulfill(json=result or {},status=401 if result is None else 200)
with sync_playwright() as pw, TemporaryDirectory() as work:
 for scheme in ["https","http"]:
  actions=[]
  auth=Trust(Path(work))
  c=pw.chromium.launch_persistent_context(str(Path(work)/scheme),channel="chrome",headless=True)
  c.route("**/*",handle)
  def load():
   t=c.new_page()
   t.set_default_timeout(3500)
   t.goto(scheme+"://192.168.252.10:"+("5667" if scheme=="https" else "5666")+"/desk")
   return t,t.frame_locator("iframe")
  t,s=load()
  s.get_by_text("首次使用请输入管理口令",exact=False).wait_for()
  s.locator("#password").fill("123456")
  s.locator("#open").click()
  s.locator("#desk").wait_for()
  sample="11111111-1111-4111-8111-111111111111."+"x"*32
  s.locator("#bundle").fill("wrong")
  assert s.locator("#bind").is_disabled()
  s.locator("#bundle").fill("FB1|https://192.168.252.10:18080|"+"a"*64+"|"+sample)
  assert "192.168.252.10:18080" in s.locator("#destination").inner_text() and "pair" not in actions
  s.locator("#bind").click()
  s.get_by_text("模拟配对成功",exact=True).wait_for()
  assert actions.count("pair")==1 and not s.locator("#bundle").input_value()
  print(scheme,"paste, confirm and clear",actions)
  t.close()
  t,s=load()
  t.wait_for_timeout(600)
  print(scheme,"reopened",s.locator("#desk").is_visible(),actions)
  assert s.locator("#desk").is_visible()
  if s.locator("#desk").is_visible():
   s.get_by_text("退出并忘记本设备",exact=True).click()
   s.locator("#open").wait_for()
   t.close()
   t,s=load()
   s.get_by_text("首次使用请输入管理口令",exact=False).wait_for()
   s.locator("#remember").uncheck() if s.locator("#remember").count() else s.get_by_label("记住这台设备",exact=False).uncheck()
   s.locator("#password").fill("123456")
   s.locator("#open").click()
   s.locator("#desk").wait_for()
   t.close()
   t,s=load()
   s.get_by_text("首次使用请输入管理口令",exact=False).wait_for()
   print("logout + opt-out passed")
  c.close()