import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

test("NAS shows reasons and clears approval on withdrawal without echoing the title", async () => {
  const elements = {};
  const createElement = () => ({
    children: [],
    append(element) { this.children.push(element); },
    replaceChildren() { this.children = []; },
  });
  const document = {
    createElement,
    getElementById: (id) => elements[id] ??= createElement(),
    querySelectorAll: () => [{ value: "a.md" }, { value: "b.md" }],
  };
  let delay;
  const deviceAccess = {
    setup() {},
    async request(action) {
      if (action === "status") return { target: "synthetic", history: [["1", "DEMO", "已送达", 1]] };
      if (action === "preview" && delay) await delay;
      if (action === "preview") return {
        docs: [["a.md", "Example"], ["b.md", null]],
        reasons: ["跳过重复", "私密标签"], nonce: "demo",
      };
      if (action === "withdraw") return { message: "已撤回" };
      throw Error("Unexpected action");
    },
  };
  runInNewContext(readFileSync(new URL("../nas/ui.js", import.meta.url), "utf8"), {
    deviceAccess, document, confirm: (text) => !text.includes("DEMO"),
  });
  await elements.reload.onclick();
  await elements.view.onclick();
  const labels = elements.preview.children.map((e) => e.textContent);
  assert.ok(labels.includes("跳过重复") && labels.includes("私密标签"));
  assert.equal(elements.summary.textContent, "通过 1 篇　·　排除 1 篇");
  elements.agree.checked = true;
  elements.agree.onchange();
  assert.equal(elements.send.disabled, false);
  await elements.history.children[0].children[0].onclick();
  assert.equal(elements.send.disabled, true);
  assert.equal(elements.preview.children.length, 0);
  assert.equal(elements.msg.textContent, "已撤回");

  let finish;
  delay = new Promise((resolve) => { finish = resolve; });
  const pending = elements.view.onclick();
  elements.none.onclick();
  finish();
  await pending;
  assert.equal(elements.preview.children.length, 0);
  elements.agree.checked = true;
  elements.agree.onchange();
  assert.equal(elements.send.disabled, true);
});
