// Included only in native fnOS packages. Device keys are scoped to this browser origin.
const deviceAccess=(()=>{
 let session="",panel,controls,remember,note;
 const b64=bytes=>btoa(String.fromCharCode(...new Uint8Array(bytes)));
 async function store(op,value){
  const db=await new Promise((resolve,reject)=>{
   const open=indexedDB.open("feedbridge-local",1);
   open.onupgradeneeded=()=>open.result.createObjectStore("identity");
   open.onsuccess=()=>resolve(open.result);
   open.onerror=open.onblocked=()=>reject(Error("无法使用设备存储"));
  });
  try{
   return await new Promise((resolve,reject)=>{
    const tx=db.transaction("identity",op==="read"?"readonly":"readwrite");
    const data=tx.objectStore("identity");
    const req=op==="read"?data.get("key"):op==="remove"?data.delete("key"):data.put(value,"key");
    tx.oncomplete=()=>resolve(req.result);
    tx.onabort=tx.onerror=()=>reject(Error("设备存储不可用"));
   });
  }finally{db.close()}
 }
 async function post(action,body={}){
  const response=await fetch("./api",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({action,...body})});
  const result=await response.json();
  if(response.status===401){const error=Error(result.message);error.unauthorized=true;throw error}
  if(!response.ok)throw Error(result.message||"验证失败");
  return result;
 }
 async function restore(){
  const saved=await store("read");
  if(!saved)return false;
  if(saved.token){
   session=(await post("resume",{token:saved.token})).session;
   return true;
  }
  const {nonce}=await post("challenge");
  const proof=b64(await crypto.subtle.sign({name:"ECDSA",hash:"SHA-256"},saved.key,new TextEncoder().encode(nonce)));
  session=(await post("resume",{device:saved.device,nonce,proof})).session;
  return true;
 }
 function lock(){
  session=""; $("desk").hidden=true;panel.hidden=false;controls.hidden=true;
  $("password").value="";resetPair();clear();
  for(const id of ["files","history","roots","children"])$(id).replaceChildren();
 }
 async function request(action,body){
  try{return await post(action,{...body,session})}
  catch(error){
   if(!error.unauthorized)throw error;
   try{
    if(await restore())return await post(action,{...body,session});
   }catch{}
   lock();throw error;
  }
 }
 async function unlocked(persistent){
  panel.hidden=true;controls.hidden=false;
  note.textContent=persistent?"已记住这台设备":"仅本次解锁 · 设备未保存";
  $("password").value="";
  return enterDesk();
 }
 async function login(){
  let keys,publicKey;
  if(remember.checked){
   try{
    keys=await crypto.subtle.generateKey({name:"ECDSA",namedCurve:"P-256"},false,["sign","verify"]);
    publicKey=b64(await crypto.subtle.exportKey("raw",keys.publicKey));
   }catch{}
  }
  const result=await post("login",{password:$("password").value,public:publicKey,fallback:remember.checked&&!publicKey});
  session=result.session;
  let persistent=false;
  if(publicKey||result.token){
   const saved=publicKey?{key:keys.privateKey,device:result.device}:{token:result.token};
   try{await store("write",saved);persistent=true}catch{}
  }else await store("remove").catch(()=>{});
  const message=await unlocked(persistent);
  return remember.checked&&!persistent?"浏览器禁止保存设备，已仅解锁本次。":message;
 }
 async function leave(all){
  if(all&&!confirm("清除所有设备的自动解锁授权？下次打开时均需输入管理口令。"))return "已取消";
  await request(all?"forget-all":"logout",{});
  await store("remove").catch(()=>{});
  lock();
  return all?"已退出所有设备。":"已退出并取消记住本设备。";
 }
 function setup(){
  panel=$("password").closest("section");
  const row=document.createElement("label");
  remember=document.createElement("input");remember.type="checkbox";remember.checked=true;
  row.append(remember,"记住这台设备（共享设备请取消）");
  $("open").before(row);
  controls=document.createElement("section");controls.hidden=true;panel.after(controls);
  note=node(controls,"p","");
  node(controls,"button","退出并忘记本设备",()=>leave(false));
  node(controls,"button","退出所有设备",()=>leave(true));
  $("open").onclick=task(login);
  $("password").onkeydown=e=>{if(e.key==="Enter")$("open").click()};
  window.addEventListener("pageshow",e=>{if(e.persisted)location.reload()});
  task(async()=>{
   try{if(await restore())return unlocked(true)}
   catch(e){
    if(e.unauthorized)await store("remove").catch(()=>{});
    return e.unauthorized?e.message:"未能自动验证，请使用管理口令解锁。";
   }
   return "首次使用请输入管理口令。记住设备后，再次打开会自动解锁。";
  })();
 }
 return {setup,request};
})();
