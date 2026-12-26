"""Offline fixtures. No device, listener, profile storage or real endpoint."""
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock, patch

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root/'single'), str(root/'nas')]
import sender
if os.name == 'nt':
    with patch.dict(sys.modules, fcntl=types.ModuleType('fcntl')):
        import service
else:
    import service


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.radio = Mock()
        self.radio.post.side_effect = self.accept
        self.client = service.Local(self.folder, None)
        self.client.state["source"] = "5c826bc4-d6d5-4a01-bae8-b995209198a9"
        self.client.radio = self.radio

    @staticmethod
    def accept(path, event, headers):
        return dict(event_id=event["event_id"], status="accepted")

    def test_shared_notes(self):
        samples = json.loads((root/'tests/notes.json').read_text('utf8'))
        fixtures = {f"{i}.md": row["note"].encode() for i, row in enumerate(samples)}
        with patch.object(service, "opened", side_effect=lambda _, path: sender.clean(fixtures[path])):
            result = self.client.run(dict(action="preview", paths=list(fixtures)))
        for row, (_, body), reason in zip(samples, result["docs"], result["reasons"], strict=True):
            with self.subTest(case=row["name"]):
                self.assertEqual(body, row["body"])
                self.assertEqual(bool(reason), body is None)
                if body is None:
                    with self.assertRaises(sender.Notice):
                        sender.clean(row["note"].encode())
                else:
                    doc = sender.clean(row["note"].encode())
                    self.assertEqual(doc["body"], body)
                    self.assertFalse(doc["allow_edit"] or doc["allow_voice"])
        self.assertNotIn("示例", json.dumps(result, ensure_ascii=False))
        self.radio.post.assert_not_called()

    def test_batch_duplicate_and_withdraw(self):
        doc = sender.clean(b"Example")
        view = dict(action="preview", paths=["test.md"])
        with patch.object(service, "opened", return_value=doc) as opened:
            def send():
                nonce = self.client.run(view)["nonce"]
                return self.client.run(dict(action="send", nonce=nonce, confirm=True))
            self.assertEqual(send()["accepted"], 1)
            self.assertEqual(send()["duplicates"], 1)
            self.assertEqual(self.radio.post.call_count, 1)
            prior = self.client.run(view)
            self.assertIn("跳过", prior["reasons"][0])
            key = self.client.identity("/test.md")
            undo = dict(action="withdraw", key=key, confirm=True)
            self.client.run(undo)
            with self.assertRaises(sender.Notice):
                self.client.run(dict(action="send", nonce=prior["nonce"], confirm=True))
            with self.assertRaises(sender.Notice):
                self.client.run(undo)
            with self.assertRaises(sender.Notice):
                self.client.run(dict(action="export", purpose="manual-rss", nonce=prior["nonce"], confirm=True))
            self.assertEqual(self.radio.post.call_count, 2)
            first, last = [call.args[1] for call in self.radio.post.call_args_list]
            self.assertEqual(first["item_id"], last["item_id"])
            self.assertEqual(last["revision"], 2)
            self.assertEqual(last["operation"], "withdraw")
            self.assertNotIn("document", last)
            token = self.client.run(view)["nonce"]
            opened.side_effect = sender.Notice("私密")
            with self.assertRaises(sender.Notice):
                self.client.run(dict(action="send", nonce=token, confirm=True))
            self.assertEqual(self.radio.post.call_count, 2)

    def test_interrupted_preview_cannot_reuse_old_nonce(self):
        doc = sender.clean(b"Example")
        with patch.object(service, "opened", side_effect=[doc, doc, ValueError(), doc]):
            old = self.client.run(dict(action="preview", paths=["old.md"]))["nonce"]
            with self.assertRaises(ValueError):
                self.client.run(dict(action="preview", paths=["a.md", "b.md"]))
            with self.assertRaises(sender.Notice):
                self.client.run(dict(action="send", nonce=old, confirm=True))
            self.radio.post.assert_not_called()

    def test_private_before_confirmation_blocks_send_and_export(self):
        for action in ("send", "export"):
            notes = {"a.md": b"First", "b.md": b"Second"}
            with self.subTest(action=action), patch.object(service, "opened", side_effect=lambda _, p: sender.clean(notes[p])):
                token = self.client.run(dict(action="preview", paths=list(notes)))["nonce"]
                request = dict(action=action, nonce=token, purpose="manual-rss", confirm=True)
                notes["b.md"] = b"#private/hidden\nSecond"
                with self.assertRaises(sender.Notice):
                    self.client.run(request)
                notes["b.md"] = b"Second"
                with self.assertRaises(sender.Notice):
                    self.client.run(request)
                self.radio.post.assert_not_called()
                self.assertFalse((self.folder/"rss-index.json").exists())

    def test_private_during_first_receipt_stops_remaining_notes(self):
        notes = {"a.md": b"First", "b.md": b"Second"}
        def post(*args):
            notes["b.md"] = b"---\nshare: false\n---\nSecond"
            return self.accept(*args)
        self.radio.post.side_effect = post
        with patch.object(service, "opened", side_effect=lambda _, p: sender.clean(notes[p])):
            token = self.client.run(dict(action="preview", paths=list(notes)))["nonce"]
            with self.assertRaisesRegex(sender.Notice, "已确认 1 篇"):
                self.client.run(dict(action="send", nonce=token, confirm=True))
            self.radio.post.assert_called_once()
            self.assertEqual(self.radio.post.call_args.args[1]["document"]["body"], "First")

    def test_manual_rss_separate_consent(self):
        def opened(_, path):
            return sender.clean(b"Example" if path == "a.md" else b"#private HIDDEN")
        with patch.object(service, "opened", side_effect=opened):
            token = self.client.run(dict(action="preview", paths=["a.md", "b.md"]))["nonce"]
            request = dict(action="export", nonce=token, confirm=True)
            with self.assertRaises(sender.Notice):
                self.client.run(request)
            xml = self.client.run(dict(request, purpose="manual-rss"))["xml"]
            self.assertIn("Example", xml)
            self.assertNotIn("HIDDEN", xml)
            self.assertIn(":0:0", xml)
            with self.assertRaises(sender.Notice):
                self.client.run(dict(action="send", nonce=token, confirm=True))
            self.radio.post.assert_not_called()

    def test_partial_batch(self):
        with patch.object(service, "opened", return_value=sender.clean(b"Example")):
            token = self.client.run(dict(action="preview", paths=["a.md","b.md","c.md"]))["nonce"]
            def post(*args):
                if self.radio.post.call_count == 2:
                    raise TimeoutError("SYNTHETIC")
                return self.accept(*args)
            self.radio.post.side_effect = post
            with self.assertRaisesRegex(sender.Notice, "已确认 1 篇") as raised:
                self.client.run(dict(action="send", nonce=token, confirm=True))
            self.assertNotIn("SYNTHETIC", str(raised.exception))
            self.assertEqual(self.radio.post.call_count, 2)

    def test_single_pending_retry_and_withdraw(self):
        client = sender.Sender(self.folder, self.radio)
        client.state["source"] = self.client.state["source"]
        doc = sender.clean(b"Sample")
        with patch.object(client, "save"):
            with self.assertRaises(sender.Notice):
                client.deliver("one", doc)
            self.radio.post.side_effect = TimeoutError()
            with self.assertRaises(TimeoutError):
                client.deliver("one", doc, confirmed=True)
            self.radio.post.side_effect = self.accept
            client.deliver("one", doc, confirmed=True)
            client.deliver("one", doc, confirmed=True)
            client.deliver("one", None, confirmed=True)
            with self.assertRaises(sender.Notice):
                client.deliver("one", None, confirmed=True)
        first, retry, undo = [call.args[1] for call in self.radio.post.call_args_list]
        self.assertEqual(first, retry)
        self.assertEqual(first["item_id"], undo["item_id"])
        self.assertNotIn("document", undo)
        self.assertEqual(undo["revision"], 2)

    def test_single_recheck(self):
        path = self.folder/"demo.md"
        doc = sender.clean(b"Example")
        key = self.client.identity(path)
        with patch.object(sender, "preview") as preview, patch.object(self.client, "pair") as pair:
            preview.side_effect = [sender.Notice("私密"), sender.clean(b"Changed"), doc, sender.Notice("私密")]
            for _ in range(3):
                with self.assertRaises(sender.Notice):
                    self.client.send_preview(path, key, doc, "fictional", confirmed=True)
            pair.assert_called_once()
            self.radio.post.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows file checks")
    def test_real_windows_preview(self):
        path = self.folder/"demo.md"
        path.write_text("Example", encoding="utf8")
        doc = sender.preview(path)
        key = self.client.identity(path)
        path.write_text("#private\nExample", encoding="utf8")
        with self.assertRaises(sender.Notice):
            self.client.send_preview(path, key, doc, confirmed=True)
        self.radio.post.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows desktop")
    def test_window_recheck_and_confirm(self):
        import tkinter as tk
        import time
        import window

        path = self.folder/"case.md"
        path.write_text("DEMO_TITLE\nExample", encoding="utf8")
        client = sender.Sender(self.folder, self.radio)
        client.state["source"] = self.client.state["source"]
        ui = tk.Tk()
        ui.withdraw()
        view = window.Window(ui, client)
        self.addCleanup(view.close)

        def wait_for_result():
            deadline = time.monotonic() + 5
            while view.busy and time.monotonic() < deadline:
                ui.update()
                time.sleep(0.01)
            self.assertFalse(view.busy)
            self.assertIsNone(view.draft)
            self.assertEqual(view.text.get("1.0", "end-1c"), "")

        with patch.object(client, "save"), \
                patch.object(window.filedialog, "askopenfilename", return_value=str(path)), \
                patch.object(window.messagebox, "askyesno", return_value=True) as dialog:
            view.pick()
            path.write_text("#private\nDEMO_TITLE", encoding="utf8")
            view.check.invoke()
            view.send.invoke()
            wait_for_result()
            self.radio.post.assert_not_called()
            self.assertIn("私密", view.status.get())
            self.assertNotIn("DEMO_TITLE", str(dialog.call_args))
            path.write_text("New draft", encoding="utf8")
            view.pick()
            view.check.invoke()
            view.send.invoke()
            wait_for_result()
            self.radio.post.assert_called_once()
            self.assertEqual(self.radio.post.call_args.args[1]["document"]["body"], "New draft")
            view.pick()
            view.check.invoke()
            view.tree.selection_set(client.identity(path))
            ui.update()
            self.radio.post.side_effect = TimeoutError()
            view.undo.invoke()
            wait_for_result()
            self.assertFalse(view.checked.get())
            self.assertEqual(self.radio.post.call_count, 2)
            self.assertEqual(self.radio.post.call_args.args[1]["operation"], "withdraw")
