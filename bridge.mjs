import { DatabaseSync } from "node:sqlite";
import { createHash, generateKeyPairSync, randomUUID, sign } from "node:crypto";
import {
  readFileSync,
  writeFileSync,
  readdirSync,
  lstatSync,
  realpathSync,
  mkdirSync,
  renameSync,
} from "node:fs";
import { join, resolve, relative, sep, isAbsolute } from "node:path";
import { pathToFileURL } from "node:url";
import { Feed } from "feed";
import { parse } from "yaml";
import Ajv from "ajv";
import formats from "ajv-formats";

const valid = formats(new Ajv({ strictRequired: false })).compile(
  JSON.parse(readFileSync(new URL("./delivery.schema.json", import.meta.url), "utf8")),
);
const sha = (s) => createHash("sha256").update(s).digest("hex");
const now = () => new Date().toISOString();
function endpoint(base) {
  const url = new URL(base);
  if (
    url.username ||
    url.password ||
    url.search ||
    url.hash ||
    (url.protocol !== "https:" && !(url.protocol === "http:" && url.hostname === "127.0.0.1"))
  )
    throw Error("Use HTTPS or loopback");
  return url.href.replace(/\/+$/, "");
}
export function clean(markdown, config) {
  let text = markdown
    .replace(/^\uFEFF/, "")
    .replace(/\r\n?/g, "\n")
    .trim();
  let tags = [];
  if (/^---[ \t]*\n/.test(text)) {
    const end = /\n---[ \t]*(?:\n|$)/.exec(text);
    if (!end) throw Error("Invalid frontmatter");
    let meta;
    try {
      meta = parse(text.slice(text.indexOf("\n") + 1, end.index), {
        maxAliasCount: 0,
        strict: true,
        prettyErrors: false,
      });
    } catch {
      throw Error("Invalid note metadata; scan stopped");
    }
    if (
      /^(true|yes|1)$/i.test(String(meta?.private)) ||
      [meta?.publish, meta?.share].some((v) => /^(false|no|0)$/i.test(String(v)))
    )
      return null;
    tags = [meta?.tags ?? meta?.tag ?? []].flat().flatMap((s) => String(s).split(/[,\s]+/));
    text = text.slice(end.index + end[0].length);
  }
  text = text
    .replace(/%%[\s\S]*?(?:%%|$)/g, "")
    .replace(/<!--[\s\S]*?(?:-->|$)/g, "")
    .replace(/^(?: {0,3})(\x60{3,}|~{3,})[^\n]*\n[\s\S]*?(?:^ {0,3}\1\s*$|(?![\s\S]))/gm, "")
    .replace(/!\[\[[^\]]*\]\]|!\[[^\]]*\]\([^)]*\)/g, "")
    .replace(/\[\[([^\]]+)\]\]/g, (_, s) => (s.includes("|") ? s.split("|").pop() : ""))
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/^.*(?:api[_ -]?key|password|secret|token|密码|密钥)\s*[:=：].*$/gim, "")
    .replace(/^\s*[^:\n]{1,64}::.*$/gm, "")
    .trim();
  for (const m of text.replace(/\x60[^\x60]*\x60/g, "").matchAll(/(?:^|\s)#([\p{L}\p{N}_/-]+)/gu))
    tags.push(m[1]);
  tags = tags.map((x) => x.replace(/^#/, "").toLowerCase());
  if (
    tags.includes("private") ||
    (config.requireTag !== false && !tags.includes((config.tag || "radio").toLowerCase()))
  )
    return null;
  const body = text
    .replace(/(^|\s)#[\p{L}\p{N}_/-]+/gu, "$1")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
  if (!body) return null;
  return {
    title: body.split("\n")[0].slice(0, 100),
    body,
    digest: sha(body),
    extent: "full",
    format: "text/plain",
    tags: tags.includes("radio") ? ["radio"] : [],
    allow_voice: config.allowVoice === true,
    allow_edit: config.allowEdit === true,
  };
}

function files(config) {
  const root = realpathSync(config.root),
    seen = new Map();
  if (!Array.isArray(config.folders) || !config.folders.length) throw Error("Explicit folders required");
  function visit(dir) {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      if (entry.name.startsWith(".") || entry.isSymbolicLink()) continue;
      const path = join(dir, entry.name);
      if (entry.isDirectory()) {
        visit(path);
        continue;
      }
      if (!entry.isFile() || !/\.(md|markdown|txt)$/i.test(path)) continue;
      const stat = lstatSync(path);
      if (!stat.isFile() || stat.nlink > 1 || stat.size > 512000) continue;
      const doc = clean(readFileSync(path, "utf8"), config);
      if (doc) seen.set(relative(root, path), doc);
    }
  }
  for (const folder of config.folders) {
    let dir = root;
    for (const part of folder.split(/[\\/]/)) {
      if (!part || part.startsWith(".") || part.includes(":")) throw Error("Bad scope");
      dir = join(dir, part);
      if (!lstatSync(dir).isDirectory()) throw Error("Scope unavailable");
    }
    visit(dir);
  }
  return seen;
}

export function openBridge(state) {
  mkdirSync(state, { recursive: true, mode: 0o700 });
  const db = new DatabaseSync(join(state, "bridge.sqlite"));
  db.exec(
    "PRAGMA journal_mode=WAL; PRAGMA busy_timeout=5000; CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY,v TEXT); CREATE TABLE IF NOT EXISTS notes(path TEXT PRIMARY KEY,item TEXT UNIQUE,rev INTEGER,doc TEXT); CREATE TABLE IF NOT EXISTS outbox(item TEXT PRIMARY KEY,event TEXT,tries INTEGER DEFAULT 0,next INTEGER DEFAULT 0,error TEXT)",
  );
  const get = (k) => db.prepare("SELECT v FROM kv WHERE k=?").get(k)?.v;
  const put = (k, v) => db.prepare("INSERT OR REPLACE INTO kv VALUES(?,?)").run(k, v);
  if (!get("source")) put("source", randomUUID());
  function scan(config) {
    const root = realpathSync(config.root);
    const rel = relative(root, realpathSync(state));
    if (!rel || (!isAbsolute(rel) && rel.split(sep)[0] !== "..")) throw Error("Keep state outside the vault");
    if (get("root") && get("root") !== root) throw Error("Use a separate state per root");
    const current = files(config);
    db.exec("BEGIN IMMEDIATE");
    try {
      put("root", root);
      const rows = db.prepare("SELECT * FROM notes").all();
      const old = new Map(rows.map((r) => [r.path, r]));
      const counts = new Map();
      for (const doc of current.values()) counts.set(doc.digest, (counts.get(doc.digest) || 0) + 1);
      const moved = rows.filter((r) => r.doc && !current.has(r.path));
      const byDigest = new Map();
      for (const row of moved) {
        const digest = JSON.parse(row.doc).digest;
        byDigest.set(digest, byDigest.has(digest) ? null : row);
      }
      function record(path, item, rev, doc) {
        const event = {
          schema_version: 1,
          event_id: randomUUID(),
          source_id: get("source"),
          item_id: item,
          revision: rev,
          operation: doc ? "upsert" : "withdraw",
          updated_at: now(),
          ...(doc ? { document: doc } : {}),
        };
        if (!valid(event) || Buffer.byteLength(JSON.stringify(event)) > 524288)
          throw Error("Document outside delivery limits");
        put("date:" + item, event.updated_at);
        db.prepare("INSERT OR REPLACE INTO notes VALUES(?,?,?,?)").run(
          path,
          item,
          rev,
          doc ? JSON.stringify(doc) : null,
        );
        db.prepare("INSERT OR REPLACE INTO outbox(item,event) VALUES(?,?)").run(item, JSON.stringify(event));
      }
      for (const [path, doc] of current) {
        let row = old.get(path);
        if (!row) {
          const match = byDigest.get(doc.digest);
          if (match && counts.get(doc.digest) === 1) {
            row = match;
            old.delete(row.path);
            db.prepare("UPDATE notes SET path=? WHERE item=?").run(path, row.item);
          }
        }
        if (row?.doc !== JSON.stringify(doc))
          record(path, row?.item ?? randomUUID(), (row?.rev ?? 0) + 1, doc);
      }
      for (const row of moved) if (old.has(row.path)) record(row.path, row.item, row.rev + 1, null);
      db.exec("COMMIT");
      return current.size;
    } catch (e) {
      db.exec("ROLLBACK");
      throw e;
    }
  }
  async function post(url, data, headers = {}) {
    const res = await fetch(url, {
      method: "POST",
      redirect: "error",
      signal: AbortSignal.timeout(15000),
      headers: { "Content-Type": "application/json", ...headers },
      body: JSON.stringify(data),
    });
    if (!res.ok) throw Error("HTTP " + res.status);
    return res.json();
  }
  async function pair(base, pair) {
    const url = endpoint(base);
    if (get("server") && get("server") !== url) throw Error("Device already bound");
    if (!get("private")) {
      const keys = generateKeyPairSync("ed25519");
      put("private", keys.privateKey.export({ type: "pkcs8", format: "pem" }));
      put("public", keys.publicKey.export({ type: "spki", format: "der" }).toString("base64"));
    }
    const source = pair.split(".")[0];
    if (get("server") && get("source") !== source) throw Error("Use new state for a new device");
    if (!get("server") && db.prepare("SELECT 1 FROM notes LIMIT 1").get())
      throw Error("Pair before first scan, or use a fresh state");
    const result = await post(url + "/pair", { pair, publicKey: get("public") });
    if (result.source_id !== source) throw Error("Unexpected pairing response");
    put("source", source);
    put("server", url);
  }
  async function send() {
    if (!get("server")) throw Error("Not paired");
    const due = db.prepare("SELECT * FROM outbox WHERE next<=? ORDER BY rowid LIMIT 60").all(Date.now());
    for (const row of due) {
      const event = JSON.parse(row.event);
      const time = String(Date.now());
      const proof = sign(
        null,
        Buffer.from("delivery.v1\n" + time + "\n" + sha(row.event)),
        get("private"),
      ).toString("base64url");
      try {
        const ack = await post(get("server") + "/events", event, {
          "X-Feed-Time": time,
          "X-Feed-Signature": proof,
        });
        if (ack.event_id !== event.event_id || !["accepted", "stale"].includes(ack.status))
          throw Error("No receipt");
        db.prepare("DELETE FROM outbox WHERE item=? AND event=?").run(row.item, row.event);
      } catch (e) {
        const delay = Math.min(3600000, 5000 * 2 ** row.tries) + Math.floor(Math.random() * 2000);
        db.prepare("UPDATE outbox SET error=?,tries=tries+1,next=? WHERE item=? AND event=?").run(
          /^HTTP \d+$/.test(e.message) ? e.message : "transport",
          Date.now() + delay,
          row.item,
          row.event,
        );
      }
    }
    return status();
  }
  function status() {
    return db.prepare("SELECT item,tries,next,error FROM outbox ORDER BY rowid").all();
  }
  function feeds(base) {
    const url = endpoint(base);
    const feed = new Feed({
      title: "Selected notes",
      id: "urn:uuid:" + get("source"),
      link: url,
      copyright: "Private",
    });
    // record() replaces changed rows. A rename alone keeps its rowid and date.
    const visible = db.prepare(`
      SELECT n.item,n.rev,n.doc,k.v AS updated
      FROM notes n JOIN kv k ON k.k='date:'||n.item
      WHERE n.doc IS NOT NULL ORDER BY k.v DESC,n.rowid DESC
    `).all();
    for (const r of visible) {
      const doc = JSON.parse(r.doc);
      const text = doc.body
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/\n/g, "<br/>");
      const marker = [
        "feedbridge-v1",
        get("source"),
        r.item,
        r.rev,
        doc.digest,
        +doc.allow_voice,
        +doc.allow_edit,
      ].join(":");
      feed.addItem({
        id: "urn:uuid:" + r.item,
        title: doc.title,
        link: url + "#" + r.item,
        content: text,
        category: [{ name: marker, term: marker }],
        date: new Date(r.updated),
      });
    }
    return { "rss.xml": feed.rss2(), "atom.xml": feed.atom1(), "feed.json": feed.json1() };
  }
  return { scan, pair, send, status, feeds, close: () => db.close() };
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  process.umask(0o077);
  const config = JSON.parse(readFileSync(process.argv[2] || "config.json", "utf8"));
  const b = openBridge(config.state || "state");
  try {
    if (process.env.FEED_PAIR) await b.pair(config.server, process.env.FEED_PAIR);
    const count = b.scan(config);
    if (config.exportFeeds === true) {
      if (config.confirmPublication !== true) throw Error("Publication disabled");
      const dir = join(config.state || "state", "out");
      mkdirSync(dir, { recursive: true });
      for (const [file, text] of Object.entries(b.feeds(config.feedBase))) {
        writeFileSync(join(dir, file + ".tmp"), text);
        renameSync(join(dir, file + ".tmp"), join(dir, file));
      }
    }
    const pending = config.push === true ? await b.send() : b.status();
    console.log({ selected: count, pending: pending.length, failed: pending.filter((x) => x.error).length });
    if (config.push && pending.length) process.exitCode = 2;
  } catch {
    console.error("FeedBridge stopped. Check scope, metadata, pairing and endpoint. No note data logged.");
    process.exitCode = 1;
  } finally {
    b.close();
  }
}
