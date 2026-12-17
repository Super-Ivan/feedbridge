import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
const base="https://radio:8443";
const host=process.env.RADIO_BIND, port=process.env.RADIO_PORT||"18080";
assert.ok(host && /^[0-9.]+$/.test(host) && /^[1-9][0-9]{3,4}$/.test(port));
const origin="https://"+host+":"+port;
const read=file=>readFileSync(file,"utf8").trim();
let cookie="";
async function call(path,body,expected=200,source=origin){
 const r=await fetch(base+path,{redirect:"manual",method:body?"POST":"GET",headers:{cookie,origin:source,"content-type":"application/json"},body:body?JSON.stringify(body):undefined});
 assert.equal(r.status,expected,path+" "+r.status);
 if(r.status===204)cookie=r.headers.get("set-cookie").split(";")[0];
 if(r.status===200 && r.headers.get("content-type").includes("json"))return r.json();
 return r.text();
}
const bridge="/settings/bridge",rss="/settings/rss";
const action=(action,data={},expected)=>call("/sender/api",{password:read("/sender-password"),action,...data},expected);
await call("/sender/",null,302);
await call("/sender/api",{},401);
await call("/settings/certificate",null,401);
await call("/auth/login",{password:read("/private/password")},204);
assert.match(await call("/sender/"),/FeedBridge/);
await call("/sender/api",{},403,"https://untrusted.invalid");
await action("status",{password:"invalid"},400);
const pin=(await call("/settings/certificate")).fingerprint;
const list=async()=> (await call(bridge)).items;
const mode=process.argv[2];
if(mode==="live"){
 const dirs=await action("list",{path:""});
 console.log("authenticated HTTPS, workbench available, dedicated entries",dirs.entries.length,"inbox",(await list()).length);
 assert.equal((await call("/health")).queue.queued,0);
 process.exit(0);
}
if(mode==="first"){
 const url="https://example.org/feed.xml";
 await call(rss,{action:"add",url:"http://127.0.0.1/"},400);
 await call(rss,{action:"add",url:"https://10.47.0.20/"},400);
 assert.equal((await call(rss,{action:"add",url})).length,1);
 await call(rss,{action:"refresh",url},403);
 assert.equal((await call(rss,{action:"remove",url})).length,0);
 const code=(await call(bridge,{action:"invite",name:"隔离试验"})).pair;
 const pair={target:origin,code,pin,confirm:true};
 await action("pair",{...pair,pin:"0".repeat(64)},400);
 await action("pair",pair);
 await action("folder",{path:".."},400);
 const {paths}=await action("folder",{path:""});
 assert.equal(paths.length,3);
 const {docs,nonce}=await action("preview",{paths:[...paths,"越界.md"]});
 assert.equal(docs.filter(x=>x[1]).length,2);
 assert.doesNotMatch(JSON.stringify(docs),/不公开|example.org|不可发送/);
 await action("send",{nonce},400);
 assert.equal((await list()).length,0);
 await action("send",{nonce,confirm:true});
 await action("send",{nonce,confirm:true},400);
 assert.equal((await list()).length,2);
 console.log("RSS offline drafts, pin, pair, scope, preview, consent, two deliveries OK");
}else{
 const entries=(await action("status")).history;
 assert.equal(entries.length,2);
 const paths=(await action("folder",{path:""})).paths;
 const {nonce}=await action("preview",{paths});
 await action("send",{nonce,confirm:true});
 const items=await list();
 assert.deepEqual(items.map(x=>x.revision).sort(),[1,2]);
 for(const [key] of entries)await action("withdraw",{key,confirm:true});
 assert.equal((await list()).length,0);
 assert.deepEqual((await call("/health")).queue,{queued:0,running:0});
 console.log("restart, idempotence, revision, withdrawal, no jobs OK");
}
