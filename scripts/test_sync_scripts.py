import gzip
import hashlib
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import sync_scripts as sync


class ScriptBundleTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.bundle = Path(directory.name) / sync.BUNDLE.name
        self.macro = json.dumps(
            {
                "info": {"type": "宏", "name": "钓鱼"},
                "steps": [{"type": "gap", "duration": 1}],
            }
        ).encode()

    def test_stable_manifest_and_original_bytes(self):
        route = (
            json.dumps(
                {
                    "info": {"name": "钓鱼", "type": "钓鱼"},
                    "points": [
                        {
                            "id": 1,
                            "move_mode": "走",
                            "point_type": "TARGET",
                            "position": [1, 2],
                        }
                    ],
                }
            ).encode()
            + b"\r\n"
        )
        files = [("路线/钓鱼.json", route), ("宏.json", self.macro)]
        sync.build(files, self.bundle)
        first = self.bundle.read_bytes()
        other = self.bundle.with_name("another.json.gz")
        sync.build(reversed(files), other)
        self.assertEqual(first, other.read_bytes())
        self.assertEqual(first[4:8], bytes(4))  # gzip 的 mtime 固定为零。
        bundle = json.loads(gzip.decompress(first))
        expected = {"scripts/" + p: hashlib.sha256(raw).hexdigest() for p, raw in files}
        self.assertEqual(bundle["manifest"], {"version": 1, "files": expected})
        self.assertEqual(
            {p: text.encode("utf-8") for p, text in bundle["scripts"].items()},
            {"scripts/" + p: raw for p, raw in files},
        )

    def test_reject_ambiguous_or_broken_snapshot(self):
        for files in (
            [],
            [("../a.json", self.macro)],
            [("a.json", b"{")],
            [("a.json", self.macro.replace(b"steps", b"points"))],
            [("a.json", self.macro), ("b.json", self.macro)],
            [("a.json", self.macro), ("A.json", self.macro)],
        ):
            with self.subTest(files=files), self.assertRaises(ValueError):
                sync.build(files, self.bundle)
        self.assertFalse(self.bundle.exists())

    @patch.dict(
        os.environ,
        {
            "WHIMBOX_SCRIPTS_FILE_ID": "42",
            "WHIMBOX_SCRIPTS_PUBLIC_URL": "https://data.auto-mas.top/api/v1/files/whimbox/Client/scripts/download",
            "WHIMBOX_SCRIPTS_TOKEN": "test-only",
            "SOURCE_COMMIT": "a" * 40,
        },
    )
    def test_publish_only_changes_and_verify_public_digest(self):
        sync.build([("宏.json", self.macro)], self.bundle)
        digest = hashlib.sha256(self.bundle.read_bytes()).hexdigest()
        current = f'200 "{digest}"'.encode()
        old = b'200 "' + b"0" * 64 + b'"'
        data = {
            "id": 42,
            "project_key": "whimbox",
            "category_key": "Client",
            "file_key": "scripts",
            "published_version_no": 2,
            "version": {"version_no": 2, "review_status": "approved", "sha256": digest},
        }
        uploaded = json.dumps({"code": 0, "data": data}).encode()
        with (
            patch.object(sync, "BUNDLE", self.bundle),
            patch("time.sleep"),
            patch("subprocess.check_output") as curl,
        ):
            curl.side_effect = [current]
            sync.publish()
            curl.side_effect = [b"200 "]
            with self.assertRaises(ValueError):
                sync.publish()
            curl.side_effect = [old, uploaded, current]
            sync.publish()
            self.assertIn(
                f"file=@{self.bundle.as_posix()};type=application/gzip",
                curl.call_args_list[-2].args[0],
            )
            curl.side_effect = [old, uploaded, old, old, old]
            with self.assertRaises(RuntimeError):
                sync.publish()
            curl.side_effect = [old, uploaded.replace(b"approved", b"pending")]
            with self.assertRaises(RuntimeError):
                sync.publish()
