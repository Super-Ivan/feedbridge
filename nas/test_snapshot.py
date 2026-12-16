"""Synthetic files only. Run with the Docker application's imports."""
import os, sys, tempfile, json
from pathlib import Path
import xml.etree.ElementTree as ET
from service import Local, Notice
from snapshot import export
from sender import clean

with tempfile.TemporaryDirectory() as work:
    base=Path(work)
    notes=base/"notes"
    notes.mkdir()
    one=notes/"一.md"
    one.write_text("# 散步时的观察\n把今天的一个问题带出门。\n回家后写下答案。\nA & B <测试> 🌱")
    (notes/"二.txt").write_text("阅读清单\n每周重读一篇短文，记录理解的变化。")
    (notes/"三.md").write_text("#private\n这段必须排除")
    scope=os.open(notes,os.O_RDONLY|os.O_DIRECTORY)
    def snapshot(client,preview=None):
        data=preview or client.run({"action":"preview","paths":["一.md","二.txt","三.md"]})
        return client.run({"action":"export","purpose":"manual-rss","confirm":True,"nonce":data["nonce"]})["xml"]
    a=Local(base,scope)
    xml=snapshot(a)
    assert "必须排除" not in xml and len(ET.fromstring(xml).findall("./channel/item"))==2
    def versions(xml):
        return {e.findtext("guid"):int(e.findtext("category").split(":")[3]) for e in ET.fromstring(xml).findall("./channel/item")}
    old=versions(xml)
    b=Local(base,scope)
    assert versions(snapshot(b))==old
    preview=b.run({"action":"preview","paths":["一.md"]})
    one.write_text("散步时的观察\n第二次修订。")
    index=base/"rss-index.json"
    before=index.read_bytes()
    try:snapshot(b,preview)
    except Notice:pass
    else:raise AssertionError("changed file accepted")
    assert index.read_bytes()==before
    try:export(base,[(str(i),clean(("汉"*70000).encode())) for i in range(11)])
    except Notice as err:assert "2 MB" in str(err)
    else:raise AssertionError("oversized file accepted")
    assert index.read_bytes()==before
    updated=versions(snapshot(b))
    assert set(old)==set(updated) and sorted(updated.values())==[1,2]
    assert not b.state["items"]
    assert "散步" not in index.read_text()
    os.close(scope)
    print(xml)
