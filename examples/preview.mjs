// Three fictional notes. No dependency on the user's config, vault or queue.
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const dir = mkdtempSync(join(tmpdir(), "feedbridge-demo-"));
try {
  mkdirSync(join(dir, "Radio"));
  for (const [name, markdown] of [
    ["01.md", "#radio\n雨后的公园"],
    ["02.md", "周末书单"],
    ["03.md", "#radio #private/示例"],
  ]) writeFileSync(join(dir, "Radio", name), markdown);
  writeFileSync(join(dir, "config.json"), JSON.stringify({ root: ".", folders: ["Radio"] }));
  const cli = fileURLToPath(new URL("../bridge.mjs", import.meta.url));
  execFileSync(process.execPath, [cli, "--preview", "config.json"], { cwd: dir, stdio: "inherit" });
} finally {
  rmSync(dir, { recursive: true, force: true });
}
