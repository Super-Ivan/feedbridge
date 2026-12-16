import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, writeFileSync, renameSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { openBridge, clean } from "./bridge.mjs";

test("opt-in redaction, explicit private veto, skip unclosed metadata", () => {
  const value = clean(
    "---\ntags: [radio]\nsecret: PRIV1\n---\n故事\n%%PRIV2%%\n![[PRIV3.png]]\napi_key: PRIV4\n封面",
    {},
  );
  assert.ok(value.body.includes("故事"));
  assert.ok(!JSON.stringify(value).includes("PRIV"));
  assert.equal(clean("普通笔记", {}), null);
  assert.equal(clean("---\nprivate: true\n---\n#radio\nprivate", {}), null);
  assert.throws(() => clean("---\nsecret: X\n#radio", {}));
});

test("stable identity, independent items, full feed, no deletion on offline root", () => {
  const dir = mkdtempSync(join(tmpdir(), "fb-local-"));
  const root = join(dir, "vault"),
    folder = join(root, "allowed");
  mkdirSync(folder, { recursive: true });
  const b = openBridge(join(dir, "state"));
  const config = { root, folders: ["allowed"] };
  try {
    const body = "#radio\n" + "测试".repeat(1000) + "END_SAMPLE";
    writeFileSync(join(folder, "first.md"), body);
    writeFileSync(join(root, "private.md"), "#radio\nPRIVATE_PATH");
    assert.equal(b.scan(config), 1);
    const id = b.status()[0].item;
    renameSync(join(folder, "first.md"), join(folder, "second.md"));
    b.scan(config);
    assert.equal(b.status()[0].item, id);
    for (const text of Object.values(b.feeds("https://example.org/feed"))) {
      assert.ok(text.includes(id) && text.includes("END_SAMPLE"));
      assert.ok(!text.includes("PRIVATE_PATH") && !text.includes("second.md"));
    }
    writeFileSync(join(folder, "third.md"), body);
    b.scan(config);
    assert.equal(new Set(b.status().map((i) => i.item)).size, 2);
    assert.throws(() => b.scan({ ...config, folders: ["../"] }));
    assert.throws(() => b.scan({ ...config, folders: ["missing"] }));
  } finally {
    b.close();
    rmSync(dir, { recursive: true, force: true });
  }
});

test("a changed item outside 25 returns first with the same GUID across restarts", () => {
  const dir = mkdtempSync(join(tmpdir(), "fb-window-"));
  const root = join(dir,"vault"), folder = join(root,"notes"), state = join(dir,"state");
  mkdirSync(folder,{recursive:true});
  const config={root,folders:["notes"]};
  function snapshot() {
    const bridge=openBridge(state);
    try {
      bridge.scan(config);
      const feeds=bridge.feeds("https://example.org/");
      const items=JSON.parse(feeds["feed.json"]).items;
      assert.ok(feeds["rss.xml"].indexOf(items[0].id)<feeds["rss.xml"].indexOf(items.at(-1).id));
      return {items,pending:bridge.status().length};
    } finally { bridge.close(); }
  }
  try {
    for(let i=0;i<31;i++) writeFileSync(join(folder,i+".md"),"#radio\nnote-"+i);
    const first=snapshot();
    const target=first.items.at(-1);
    const index=Number(target.title.split("-")[1]);
    writeFileSync(join(folder,index+".md"),"#radio\nnote-"+index+"\n修订");
    const second=snapshot();
    assert.equal(second.items[0].id,target.id);
    assert.match(second.items[0].content_html,/修订/);
    assert.equal(second.items.length,31);
    assert.equal(second.pending,31);
    assert.deepEqual(snapshot(),second);
  } finally { rmSync(dir,{recursive:true,force:true}); }
});
