"""Reproduce the README screenshot with the NAS client and an offline transport."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import types
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
NOTES = {
    "雨后散步.md": "雨后散步\n走到桥下时，雨刚停。水面上浮着一朵倒过来的云。",
    "个人日记.md": "#private/日记\nBLOCKED_A",
    "未公开的草稿.md": "---\nshare: false\n---\nBLOCKED_B",
}


def capture(work):
    # Import a clean copy so no adjacent radio.local.json can be read.
    for name in ("single/sender.py", "nas/service.py", "nas/snapshot.py"):
        shutil.copyfile(ROOT/name, work/Path(name).name)
    sys.path.insert(0, str(work))
    if os.name == "nt":
        sys.modules["fcntl"] = types.ModuleType("fcntl")
    import service

    def opened(scope, name, directory=False):
        if directory:
            assert name == ""
            return [[key, False] for key in NOTES]
        return service.clean(NOTES[name].encode())

    client = service.Local(work, None)
    calls = []

    def api(request):
        action = request["action"]
        if action not in ("status", "list", "preview"):
            raise ValueError("Unexpected action")
        calls.append(action)
        with patch.object(service, "opened", side_effect=opened):
            response = client.run(request)
        assert "BLOCKED" not in json.dumps(response)
        return response

    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--disable-background-networking", "--disable-component-update"])
        page = browser.new_page(offline=True, service_workers="block", locale="zh-CN",
                                viewport={"width": 920, "height": 2400}, device_scale_factor=2)
        page.expose_function("offlineApi", api)
        page.add_init_script("""
            window.fetch = async (path, init) => {
              if (path !== './api' || init.method !== 'POST') throw Error('Unexpected request');
              return Response.json(await window.offlineApi(JSON.parse(init.body)));
            };
        """)
        page.goto((ROOT/"nas/index.html").as_uri())
        page.get_by_role("button", name="解锁工作台").click()
        expect(page.locator("#files input")).to_have_count(3)
        for name in NOTES:
            page.get_by_label(name, exact=True).check()
        page.get_by_role("button", name="预览所选笔记").click()
        review = page.locator("#review")
        expect(page.locator("#summary")).to_have_text("通过 1 篇　·　排除 2 篇")
        expect(review.locator("pre.body")).to_have_text(NOTES["雨后散步.md"])
        expect(review.locator("pre.reason")).to_have_count(2)
        expect(review).to_contain_text("未配对")
        expect(page.locator("#send")).to_be_disabled()
        assert calls == ["status", "list", "preview"]
        assert "BLOCKED" not in review.inner_text()
        output = ROOT/"output/playwright/nas-preview.png"
        # Capture the real rendered result up to the recipient row, excluding all device controls.
        bounds = review.bounding_box()
        recipient = review.get_by_text("接收方 · 未配对", exact=True).bounding_box()
        bounds["height"] = recipient["y"] - bounds["y"]
        page.screenshot(path=output, clip=bounds)
        page.set_viewport_size({"width": 375, "height": 900})
        assert review.evaluate("el => el.scrollWidth <= el.clientWidth")
        page.get_by_role("button", name="清空选择").click()
        expect(page.locator("#preview")).to_be_empty()
        expect(page.locator("#summary")).to_be_empty()
        browser.close()
        print(output.relative_to(ROOT))


if __name__ == "__main__":
    base = ROOT/"output/playwright"
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as folder:
        with patch.dict(os.environ, TMP=folder, TEMP=folder, TMPDIR=folder,
                        RADIO_BIND="127.0.0.1", RADIO_PORT="18080", RADIO_CERT_SHA256=""):
            capture(Path(folder))
