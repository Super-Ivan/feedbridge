import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { readFileSync, existsSync, mkdtempSync, mkdirSync, writeFileSync, renameSync, rmSync } from "node:fs";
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

test("private sub-tags veto selection without broadening opt-in", () => {
  for (const note of [
    "#radio\n#private/工作\n示例",
    "#radio\n这篇#PRIVATE/工作",
    "---\ntags: [radio, private/工作]\n---\n示例",
    '---\ntag: "#private/工作"\n---\n#radio\n示例',
  ]) {
    assert.equal(clean(note, {}), null);
    assert.equal(clean(note, { requireTag: false }), null);
  }
  assert.ok(clean("#radio #privateer #private-notes\n示例", {}));
  assert.equal(clean("这篇#radio", {}), null);
});

test("marking a queued note private removes it from feeds and sends only a withdrawal", async (t) => {
  const dir = mkdtempSync(join(tmpdir(), "fb-veto-"));
  const root = join(dir, "vault");
  mkdirSync(join(root, "allowed"), { recursive: true });
  const file = join(root, "allowed", "note.md");
  const config = { root, folders: ["allowed"] };
  const b = openBridge(join(dir, "state"));
  const base = "http://127.0.0.1:18080";
  const source = "5c826bc4-d6d5-4a01-bae8-b995209198a9";
  const events = [];
  t.mock.method(globalThis, "fetch", async (url, { body }) => {
    if (url === base + "/pair") return Response.json({ source_id: source });
    const event = JSON.parse(body);
    events.push(event);
    return Response.json({ event_id: event.event_id, status: "accepted" });
  });
  try {
    await b.pair(base, source + ".synthetic");
    writeFileSync(file, "#radio\nFICTIONAL_BODY");
    assert.equal(b.scan(config), 1);
    const item = b.status()[0].item;
    writeFileSync(file, "#radio\nFICTIONAL_BODY #private/工作");
    const changes = {};
    assert.equal(b.scan(config, changes), 0);
    assert.deepEqual(changes, { upsert: 0, withdraw: 1 });
    for (const feed of Object.values(b.feeds(base))) assert.ok(!feed.includes("FICTIONAL_BODY"));
    assert.deepEqual(await b.send(), []);
    assert.equal(events.length, 1);
    assert.equal(events[0].item_id, item);
    assert.equal(events[0].revision, 2);
    assert.equal(events[0].operation, "withdraw");
    assert.ok(!("document" in events[0]));
  } finally {
    b.close();
    rmSync(dir, { recursive: true, force: true });
  }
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

test("shared privacy cases and manual selection boundary", () => {
  const cases = JSON.parse(readFileSync(new URL("./tests/notes.json", import.meta.url)));
  for (const { name, note, body } of cases) {
    if (name === "未结束元数据") {
      assert.throws(() => clean(note, {}), /frontmatter/);
      continue;
    }
    assert.equal(clean(note, { requireTag: false })?.body ?? null, body, name);
    assert.equal(clean(note, {})?.body ?? null, name === "手动选材" ? null : body, name);
  }
});

test("preview ignores pairing, push and export, redirects only aggregate counts", () => {
  const dir = mkdtempSync(join(tmpdir(), "fb-preview-"));
  try {
    mkdirSync(join(dir, "notes"));
    for (const [file, note] of [["A", "#radio\nDEMO"], ["B", "#radio #private\nHIDDEN"], ["C", "OTHER"]])
      writeFileSync(join(dir, "notes", file + ".md"), note);
    writeFileSync(join(dir, "config.json"), JSON.stringify({
      root: ".", folders: ["notes"], push: true, exportFeeds: true, confirmPublication: true,
    }));
    const cli = fileURLToPath(new URL("./bridge.mjs", import.meta.url));
    const output = execFileSync(process.execPath, [cli, "--preview", "config.json"], {
      cwd: dir, encoding: "utf8", env: { ...process.env, FEED_PAIR: "synthetic" },
    });
    assert.deepEqual(JSON.parse(output), { preview: true, counts: { 入选: 1, 私密标签: 1, 缺少指定标签: 1 } });
    assert.equal(existsSync(join(dir, "state")), false);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("wrong receipt, restart, same event retry, stale and no duplicate", async (t) => {
  const dir = mkdtempSync(join(tmpdir(), "fb-retry-"));
  const root = join(dir, "vault"), state = join(dir, "state");
  const config = { root, folders: ["allowed"] };
  const source = "5c826bc4-d6d5-4a01-bae8-b995209198a9";
  const events = [];
  t.mock.method(globalThis, "fetch", async (url, { body }) => {
    if (url.endsWith("/pair")) return Response.json({ source_id: source });
    events.push(body);
    return Response.json({ event_id: events.length === 1 ? "wrong" : JSON.parse(body).event_id, status: "stale" });
  });
  let b = openBridge(state);
  try {
    mkdirSync(join(root, "allowed"), { recursive: true });
    writeFileSync(join(root, "allowed", "test.md"), "#radio\nDemo");
    await b.pair("http://127.0.0.1:18080", source + ".synthetic");
    b.scan(config);
    const [failed] = await b.send();
    assert.equal(failed.tries, 1);
    b.close();
    b = openBridge(state);
    t.mock.method(Date, "now", () => failed.next + 1);
    const receipts = { accepted: 0, stale: 0 };
    assert.deepEqual(await b.send(receipts), []);
    assert.deepEqual(receipts, { accepted: 0, stale: 1 });
    b.scan(config);
    await b.send();
    assert.equal(events.length, 2);
    assert.equal(events[0], events[1]);
  } finally {
    b.close();
    rmSync(dir, { recursive: true, force: true });
  }
});

test("offline demo redirects a single JSON summary without filenames", () => {
  const demo = fileURLToPath(new URL("./examples/preview.mjs", import.meta.url));
  const output = execFileSync(process.execPath, [demo], { encoding: "utf8" });
  assert.equal(output.trim().split(/\r?\n/).length, 1);
  assert.deepEqual(JSON.parse(output), { preview: true, counts: { 入选: 1, 缺少指定标签: 1, 私密标签: 1 } });
});
