import { test } from "node:test";
import assert from "node:assert/strict";
import { generateKeyPairSync } from "node:crypto";
import { buildApp } from "../../apps/api/src/app.ts";
import { createInMemoryDb, createRepositories } from "../../packages/db/src/index.ts";

test("pairing errors, receipt retry and replacement after revoke", async () => {
  const db = createInMemoryDb();
  const owner = process.env.OBSIDIAN_RADIO_OWNER_ID ?? "default-user";
  const store = createRepositories(db).delivery;
  const app = await buildApp({ db, logger:false, auth:{ password:"fixture-only" } });
  try {
    const root = "/settings/bridge";
    const post = (url,payload,headers={})=>app.inject({method:"POST",url,payload,headers});
    const login = await post("/auth/login",{password:"fixture-only"});
    const headers = {cookie:"session="+login.cookies[0].value};
    const admin = async payload=>(await post(root,payload,headers)).json();
    const invite = async ()=>(await admin({action:"invite",name:"fixture"})).pair;
    const key = ()=>generateKeyPairSync("ed25519").publicKey.export({format:"der",type:"spki"}).toString("base64");
    const bind = (pair,publicKey,previousSource)=>post(root+"/v1/pair",{pair,publicKey,previousSource});
    const denied = (response,reason)=>{
      assert.equal(response.statusCode,403);
      assert.deepEqual(response.json(),{reason});
    };
    assert.equal((await post(root,{action:"invite",name:"unauthorized"})).statusCode,401);
    const a=await invite(), id=a.split(".")[0], pk=key();
    denied(await bind(a+"x",pk),"invalid_invite");
    const expired=await invite(), sid=expired.split(".")[0];
    store.put(owner,{...store.device(owner,sid),expires:Date.now()-10});
    denied(await bind(expired,pk),"expired_invite");
    assert.equal((await bind(a,pk)).json().source_id,id);
    assert.equal((await bind(a,pk)).json().source_id,id);
    denied(await bind(a,key()),"used_invite");
    const b=await invite(), second=key();
    denied(await bind(b,second,id),"previous_active");
    await admin({action:"revoke",source:id});
    denied(await bind(a,pk),"invalid_invite");
    assert.deepEqual((await bind(b,second,id)).json(),{source_id:b.split(".")[0],previousRevoked:true});
    assert.equal(store.device(owner,id).revoked,true);
    assert.deepEqual(store.list(owner),[]);
  } finally { await app.close(); }
});
