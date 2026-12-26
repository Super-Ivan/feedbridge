const $=id=>document.getElementById(id);
let source="",selection="",relative=[],rootId="";
let path=[],nonce="",target="",busy=false,previewVersion=0;
const say=text=>$("msg").textContent=text;
async function api(action,extra={}){
 if(typeof deviceAccess!=="undefined")return deviceAccess.request(action,{selection,...extra});
 const res=await fetch("./api",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({action,selection,password:$("password").value,...extra})});
 const data=await res.json();
 if(!res.ok)throw Error(data.message);
 return data;
}
function task(fn){return async()=>{
 if(busy)return;
 busy=true;
 say("正在处理…");
 try{say(await fn()||"已更新。")}catch(e){say(e.message)}finally{busy=false}
}}
function node(parent,type,text,fn){
 const e=document.createElement(type);
 e.textContent=text;
 if(fn)e.onclick=task(fn);
 parent.append(e);
 return e;
}
function clear(){
 previewVersion++;
 nonce="";
 $("summary").textContent="";
 $("rssConsent").checked=false;
 $("export").disabled=true;
 $("preview").replaceChildren();
 $("agree").checked=false;
 $("send").disabled=true;
}
async function status(){
 const data=await api("status");
 target=data.target;
 $("snapshot").hidden=!data.snapshots;
 if(data.roots){
  $("scope").hidden=false;
  $("grant").hidden=data.roots.length>0;
  $("picker").hidden=!data.roots.length;
  selection=data.selected;
  $("current").textContent=data.current?"正在使用 · "+data.current:"尚未指定文件夹。可先配对电台，稍后再选择。";
  $("browse").hidden=$("review").hidden=!selection;
  $("roots").replaceChildren(new Option("请选择授权文件夹",""));
  for(const [key,label] of data.roots)$("roots").add(new Option(label,key));
  $("roots").value=rootId="";
  resetPicker();
 }
 source=data.source||"";
 $("pairTitle").textContent=target?"已绑定 "+target+" · 重新配对":"连接电台";
 resetPair();
 $("pairing").open=!target;
 $("history").replaceChildren();
 for(const [key,title,state,rev] of data.history.reverse()){
  const line=node($("history"),"p",title+" · 第 "+rev+" 版 · "+state+" ");
  if(state!=="已撤回")node(line,"button","撤回",async()=>{
   if(!confirm("从收件箱撤回所选笔记？已导出的副本无法收回。"))return "已取消";
   clear();
   const r=await api("withdraw",{key,confirm:true});
   await status();
   return r.message;
  });
 }
 for(const [title,state,rev] of data.archives||[])node($("history"),"p",title+" · 第 "+rev+" 版 · "+state+" · 原设备记录（只读）");
 clear();
}
async function list(){
 clear();
 $("files").replaceChildren();
 $("dir").textContent="授权目录 / "+path.join(" / ");
 $("up").disabled=!path.length;
 const {entries}=await api("list",{path:path.join("/")});
 for(const [name,sub] of entries){
  if(sub)node($("files"),"button","进入 "+name,()=>{path.push(name);return list()});
  else{
   const label=node($("files"),"label","");
   const c=node(label,"input","");
   c.type="checkbox";c.value=[...path,name].join("/");c.onchange=clear;
   label.append(name);
  }
 }
 return "仅列出当前目录。选择文件后再预览。";
}
function resetPicker(){
 relative=[];
 $("candidate").textContent="";
 $("children").replaceChildren(new Option("使用当前目录",""));
 $("apply").disabled=$("parent").disabled=$("children").disabled=true;
}
async function options(){
 $("apply").disabled=$("children").disabled=true;
 $("parent").disabled=!relative.length;
 $("children").replaceChildren(new Option("使用当前目录",""));
 $("candidate").textContent="待确认 · "+[$("roots").selectedOptions[0].text,...relative].join("/");
 const {dirs}=await api("directories",{root:rootId,relative:relative.join("/")});
 for(const name of dirs)$("children").add(new Option(name,name));
 $("apply").disabled=false;
 $("children").disabled=!dirs.length;
 return "选择子目录，或点「使用这个目录」确认当前范围。";
}
$("roots").onchange=task(()=>{
 clear();resetPicker();rootId=$("roots").value;
 return rootId?options():"请选择授权文件夹。";
});
$("children").onchange=task(()=>{
 if($("children").value)relative.push($("children").value);
 return options();
});
$("parent").onclick=task(()=>{relative.pop();return options()});
$("apply").onclick=task(async()=>{
 if(!rootId||rootId!==$("roots").value)return "请重新选择目录。";
 await api("select",{root:rootId,relative:relative.join("/"),confirm:true});
 path=[];
 await status();return list();
});
async function enterDesk(){
 path=[];await status();$("desk").hidden=false;
 if(!$("scope").hidden&&!selection)return "已解锁。请先选择笔记目录。";
 return list();
}
if(typeof deviceAccess!=="undefined")deviceAccess.setup();
else $("open").onclick=task(enterDesk);
$("password").oninput=()=>{$("desk").hidden=true;clear();resetPair()};
$("reload").onclick=task(status);
$("up").onclick=task(()=>{path.pop();return list()});
function resetPair(){
 $("bundle").value=$("code").value=$("destination").textContent="";
 $("bind").disabled=true;
}
function parseBundle(){
 const text=$("bundle").value.trim();
 const parts=text.split("|");
 if(parts.length!==4||parts[0]!=="FB1"||!/^https:\/\/[0-9.]+(?::[0-9]+)?$/.test(parts[1])||
    !/^[0-9a-f]{64}$/.test(parts[2])||!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.[\w-]{32}$/.test(parts[3]))return null;
 return {target:parts[1],pin:parts[2],code:parts[3]};
}
$("bundle").oninput=()=>{
 const data=parseBundle();
 $("bind").disabled=!data;
 $("destination").textContent=data?"目标电台 · "+data.target+"　证书尾号 "+data.pin.slice(-8)+"。确认时自动核验证书，再发送一次性码。"+(source?"请先在 Radio 撤销原设备。旧记录保留只读，需重新选择笔记。":"不会发送笔记。"):
   $("bundle").value?"请复制完整配对信息（以 FB1| 开头）。旧版配对码请用下方手动填写。":"";
 $("bind").textContent=source?"确认重新绑定":"确认绑定";
};
async function bind(data){
 if(!data)throw Error("请重新粘贴完整配对信息。");
 const r=await api("pair",{...data,previousSource:source,confirm:true});
 resetPair();clear();
 await status();
 return r.message;
}
$("bind").onclick=task(()=>bind(parseBundle()));
$("pair").onclick=task(async()=>{
 const dest=$("target").value.trim();
 if(!confirm("已独立核对指纹，绑定 "+dest+" ？"+(source?"原设备须已撤销，旧记录保留只读。":"")))return "已取消";
 return bind({target:dest,pin:$("pin").value,code:$("code").value});
});
$("folder").onclick=task(async()=>{
 if(!confirm("列出当前目录及子目录内的 Markdown 和 TXT 文件名？仅预览时读取选中内容。"))return "已取消";
 clear();
 const {paths}=await api("folder",{path:path.join("/")});
 $("files").replaceChildren();
 paths.forEach((name,i)=>{
  const label=node($("files"),"label","");
  const c=node(label,"input","");
  c.type="checkbox";c.value=name;c.checked=i<50;c.onchange=clear;
  label.append(name);
 });
 return "找到 "+paths.length+" 篇，已勾选前 "+Math.min(50,paths.length)+" 篇，可取消不需要的篇目。";
});
$("none").onclick=()=>{clear();document.querySelectorAll("#files input").forEach(e=>e.checked=false)};
$("view").onclick=task(async()=>{
 clear();
 const paths=Array.from(document.querySelectorAll("#files input:checked"),e=>e.value);
 const version=previewVersion;
 const data=await api("preview",{paths});
 if(version!==previewVersion)return "选择已变更，请重新预览。";
 let count=0;
 for(const [index,[name,text]] of data.docs.entries()){
  const reason=data.reasons?.[index];
  const heading=node($("preview"),"strong",name);
  node(heading,"span",text?"通过检查":"已排除").className=text?"pass":"skip";
  if(text&&reason)node($("preview"),"p",reason);
  node($("preview"),"pre",text||reason||"私密标记、文件不合规或不可读取").className=text?"body":"reason";
  if(text)count++;
 }
 if(count)nonce=data.nonce;
 $("summary").textContent="通过 "+count+" 篇　·　排除 "+(paths.length-count)+" 篇";
 node($("preview"),"p","接收方 · "+(target||"未配对"));
 return "通过检查 "+count+" 篇，已排除 "+(paths.length-count)+" 篇。预览 10 分钟有效。";
});
$("agree").onchange=()=>{$("send").disabled=!($("agree").checked&&target&&nonce)};
$("send").onclick=task(async()=>{
 if(!$("agree").checked||!nonce||!confirm("仅将通过检查的预览全文发送到 "+target+" 的收件箱？"))return "未发送";
 const token=nonce;clear();
 const r=await api("send",{nonce:token,confirm:true});
 await status();
 return r.message;
});
$("rssConsent").onchange=()=>{$("export").disabled=!($("rssConsent").checked&&nonce)};
$("export").onclick=task(async()=>{
 if(!$("rssConsent").checked||!nonce||!confirm("确定把本次预览的全部合格正文下载为未加密 RSS 文件？此操作不发送给电台。"))return "未导出";
 const token=nonce;clear();
 const {xml}=await api("export",{nonce:token,purpose:"manual-rss",confirm:true});
 if(!xml)throw Error("未生成快照，请重新预览。");
 const link=document.createElement("a");
 link.download="FeedBridge-"+new Date().toISOString().replace(/[:.]/g,"-")+".xml";
 link.href=URL.createObjectURL(new Blob([xml],{type:"application/rss+xml;charset=utf-8"}));
 document.body.append(link);link.click();link.remove();
 setTimeout(()=>URL.revokeObjectURL(link.href),30000);
 return "已请求下载，请在浏览器下载记录中确认。没有发布或投递。";
});
