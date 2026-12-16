import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, writeFileSync, renameSync, rmSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { openBridge } from "./bridge.mjs";
import { buildApp } from "../../apps/api/src/app.ts";
import { createInMemoryDb, createRepositories } from "../../packages/db/src/index.ts";
import { runGenerationCycle } from "../../apps/worker/src/worker.ts";
import { parseFeed } from "../../apps/api/src/rss.ts";

test("producer → HTTP device proof → persisted receipt → human approval → withdrawal", async () => {
  assert.equal(
    readFileSync(new URL("./delivery.schema.json", import.meta.url), "utf8"),
    readFileSync(new URL("../../packages/core/src/delivery.schema.json", import.meta.url), "utf8"),
  );
  process.env.TTS_PROVIDER = "edge";
  process.env.OBSIDIAN_RADIO_OWNER_ID = "owner-A";
  const db = createInMemoryDb();
  const repo = createRepositories(db);
  const app = await buildApp({ db, logger: false, auth: { password: "fixture-only" } });
  const base = await app.listen({ host: "127.0.0.1", port: 0 });
  const dir = mkdtempSync(join(tmpdir(), "radio-bridge-"));
  const root = join(dir, "vault"),
    folder = join(root, "Notes"),
    state = join(dir, "state");
  mkdirSync(folder, { recursive: true });
  let b = openBridge(state);
  const config = { root, folders: ["Notes"], allowVoice: true };
  const call = globalThis.fetch;
  try {
    const rootUrl = "/settings/bridge";
    const login = await app.inject({
      method: "POST",
      url: "/auth/login",
      payload: { password: "fixture-only" },
    });
    const headers = { cookie: "session=" + login.cookies[0].value };
    const post = (payload, url = rootUrl) => app.inject({ method: "POST", url, headers, payload });
    const pair = (await post({ action: "invite", name: "demo" })).json().pair;
    const server = base + rootUrl + "/v1";
    await b.pair(server, pair);
    const source = pair.split(".")[0];
    assert.equal(repo.delivery.device("owner-B", source), undefined);
    const file = join(folder, "sample.md");
    writeFileSync(file, "---\ntags: radio\nsecret: NO_UPLOAD\n---\n原文测试\n第一版");
    b.scan(config);
    const requests = [];
    globalThis.fetch = async (url, opts) => {
      requests.push([url, opts]);
      const res = await call(url, opts);
      if (requests.length === 1) throw Error("lost receipt");
      return res;
    };
    assert.equal((await b.send())[0].tries, 1);
    b.close();
    b = openBridge(state);
    assert.equal(b.status().length, 1);
    const [url, opts] = requests[0];
    assert.ok(!opts.body.includes("NO_UPLOAD") && !opts.body.includes("sample.md"));
    const retry = await call(url, opts);
    assert.equal((await retry.json()).status, "accepted");
    assert.equal(repo.delivery.list("owner-A").length, 1);
    assert.equal(repo.delivery.list("owner-B").length, 0);
    assert.equal((await repo.jobs.listQueued("owner-A")).length, 0);
    assert.equal(
      (await call(url, { ...opts, headers: { ...opts.headers, "X-Feed-Time": "1000000000000" } })).status,
      403,
    );
    assert.equal((await call(url, { ...opts, body: opts.body.replace("原文", "修改") })).status, 403);
    assert.equal(
      (await call(url, { ...opts, body: JSON.stringify({ ...JSON.parse(opts.body), owner: "owner-B" }) }))
        .status,
      400,
    );
    const approve = (deliveryId) => post({ mode: "interactive", consent: "edge", deliveryId }, "/generate");
    const original = JSON.parse(opts.body);
    process.env.OBSIDIAN_RADIO_OWNER_ID = "owner-B";
    const second = await buildApp({
      db,
      logger: false,
      auth: { password: "fixture-B", secret: "owner-B-fixture" },
    });
    try {
      const asB = await second.inject({
        method: "POST",
        url: "/auth/login",
        payload: { password: "fixture-B" },
      });
      const bHeaders = { cookie: "session=" + asB.cookies[0].value };
      assert.equal((await second.inject({ url: rootUrl, headers: bHeaders })).json().items.length, 0);
      assert.equal(
        (
          await second.inject({
            method: "POST",
            url: "/generate",
            headers: bHeaders,
            payload: { mode: "interactive", consent: "edge", deliveryId: original.event_id },
          })
        ).statusCode,
        403,
      );
      assert.equal(
        (
          await second.inject({
            method: "POST",
            url: rootUrl + "/v1/events",
            headers: opts.headers,
            payload: opts.body,
          })
        ).statusCode,
        403,
      );
    } finally {
      await second.close();
      process.env.OBSIDIAN_RADIO_OWNER_ID = "owner-A";
    }
    assert.equal((await approve(original.event_id)).statusCode, 403);
    await post({ action: "permit", source, voice: true, edit: false });
    assert.equal((await approve(original.event_id)).statusCode, 202);
    assert.equal((await approve(original.event_id)).statusCode, 409);
    const feed = parseFeed(b.feeds("https://example.org")["rss.xml"], "https://example.org/rss");
    assert.ok(feed.stories[0].bridge?.includes(original.item_id));
    assert.ok(
      parseFeed(
        b.feeds("https://example.org")["atom.xml"],
        "https://example.org/atom",
      ).stories[0].bridge?.includes(original.item_id),
    );
    repo.preferences.put("owner-A", "feeds", [feed]);
    assert.equal(
      (await post({ mode: "interactive", consent: "edge", storyId: feed.stories[0].id }, "/generate"))
        .statusCode,
      409,
    );
    delete feed.stories[0].bridge;
    repo.preferences.put("owner-A", "feeds", [feed]);
    assert.equal(
      (await post({ mode: "interactive", consent: "edge", storyId: feed.stories[0].id }, "/generate"))
        .statusCode,
      409,
    );
    const file2 = join(folder, "changed.md");
    renameSync(file, file2);
    b.scan(config);
    writeFileSync(file2, "#radio\n原文测试\n新版本");
    b.scan(config);
    globalThis.fetch = async (url, opts) => {
      requests.push([url, opts]);
      throw Error("offline");
    };
    await b.send();
    const late = requests.at(-1);
    globalThis.fetch = call;
    rmSync(file2);
    b.scan(config);
    assert.deepEqual(await b.send(), []);
    assert.equal((await (await call(...late)).json()).status, "stale");
    assert.equal(repo.delivery.list("owner-A").length, 0);
    assert.equal(repo.delivery.current("owner-A", original.event_id), undefined);
    let sent = false;
    await assert.rejects(
      runGenerationCycle(repo, "owner-A", {
        synthesizeProgramAudio: async () => {
          sent = true;
        },
      }),
      /投递授权/,
    );
    assert.equal(sent, false);
    await post({ action: "revoke", source });
    assert.equal((await call(url, opts)).status, 403);
  } finally {
    globalThis.fetch = call;
    await app.close();
    db.close();
    b.close();
    rmSync(dir, { recursive: true, force: true });
  }
});
