"""Manual RSS 2.0 download. No publish path, HTTP feed or delivery queue."""
from email.utils import formatdate
from html import escape
from xml.etree import ElementTree as ET
import hashlib, json, os, time, uuid
from sender import Notice

CONTENT="http://purl.org/rss/1.0/modules/content/"
ET.register_namespace("content",CONTENT)

def export(folder,documents):
    if not 1<=len(documents)<=50:raise Notice("请选择 1 至 50 篇笔记。")
    path=folder/"rss-index.json"
    index=json.loads(path.read_bytes()) if path.exists() else {"source":str(uuid.uuid4()),"entries":{}}
    source=index["source"]
    now=int(time.time())
    def field(node,key,text,**attrs):
        ET.SubElement(node,key,attrs).text=text
    root=ET.Element("rss",version="2.0")
    channel=ET.SubElement(root,"channel")
    field(channel,"title","FeedBridge · 手动选文")
    field(channel,"link","urn:uuid:"+source)
    field(channel,"description","手动导出的本地快照，仅预览，不授权编辑或语音。")
    field(channel,"category","feedbridge-manual-v1:"+source)
    field(channel,"lastBuildDate",formatdate(now,usegmt=True))
    records=[]
    for identity,doc in documents:
        body=doc["body"]
        if hashlib.sha256(body.encode()).hexdigest()!=doc["digest"] or doc["allow_edit"] or doc["allow_voice"]:
            raise Notice("预览内容或权限已变化，请重新核对。")
        record=index["entries"].setdefault(identity,{"id":str(uuid.uuid4()),"revision":0})
        if record.get("digest")!=doc["digest"]:
            record.update(revision=record["revision"]+1,digest=doc["digest"],updated=now)
        records.append((record,doc))
    for record,doc in sorted(records,key=lambda pair:-pair[0]["updated"]):
        item=ET.SubElement(channel,"item")
        field(item,"guid","urn:uuid:"+record["id"],isPermaLink="false")
        field(item,"title",doc["title"])
        field(item,"category",":".join(["feedbridge-v1",source,record["id"],str(record["revision"]),record["digest"],"0","0"]))
        field(item,"pubDate",formatdate(record["updated"],usegmt=True))
        field(item,"description",escape(doc["body"][:160],quote=False))
        field(item,"{"+CONTENT+"}encoded",escape(doc["body"],quote=False).replace("\n","<br/>"))
    xml=ET.tostring(root,encoding="utf-8",xml_declaration=True)
    if len(xml)>2_000_000:raise Notice("快照超过 2 MB，请减少选文。原文件未变。")
    ET.fromstring(xml)
    tmp=path.with_suffix(".new")
    with tmp.open("wb") as f:
        f.write(json.dumps(index,separators=(",",":")).encode())
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp,path)
    return xml.decode()
