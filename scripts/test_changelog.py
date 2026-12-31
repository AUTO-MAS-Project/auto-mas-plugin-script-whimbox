import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

import changelog

DAY = date(2026, 12, 31)
HISTORY = "# 更新日志\n\n## [2.1.0] - 2026-12-27\n\n- 已发布说明\n"


class ChangelogTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.log = self.root / "CHANGELOG.md"
        self.log.write_text(HISTORY, encoding="utf-8")
        (self.root / "pyproject.toml").write_text(
            '[project]\nversion = "2.1.1"\n', encoding="utf-8"
        )
        self.fragments = self.root / "changelog.d"
        self.fragments.mkdir()
        self.fragment("README.md", "写作说明")

    def fragment(self, name, text):
        path = self.fragments / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_collect_preserves_history_and_avoids_duplicate_version(self):
        self.fragment("41.fix.md", "修复描述")
        self.fragment("42.feat.md", "新增功能")

        self.assertEqual(changelog.collect(self.root, DAY), 2)
        result = self.log.read_text(encoding="utf-8")
        expected = (
            "## [2.1.1] - 2026-12-31\n\n"
            "### 新增\n\n- 新增功能\n\n"
            "### 修复\n\n- 修复描述\n\n"
        )
        self.assertEqual(result, HISTORY.replace("## [2.1.0]", expected + "## [2.1.0]"))
        self.assertEqual([p.name for p in self.fragments.iterdir()], ["README.md"])
        self.assertEqual(changelog.collect(self.root, DAY), 0)

        remaining = self.fragment("43.change.md", "调整功能")
        with self.assertRaisesRegex(ValueError, "已有日志"):
            changelog.collect(self.root, DAY)
        self.assertEqual(self.log.read_text(encoding="utf-8"), result)
        self.assertTrue(remaining.exists())

    def test_invalid_fragment_does_not_change_log_or_delete_any_fragment(self):
        valid = self.fragment("41.fix.md", "修复描述")
        invalid = self.fragment("42.change.md", "第一行\n第二行")
        with self.assertRaises(ValueError):
            changelog.collect(self.root, DAY)
        self.assertEqual(self.log.read_text(encoding="utf-8"), HISTORY)
        self.assertTrue(valid.exists())
        self.assertTrue(invalid.exists())


if __name__ == "__main__":
    unittest.main()
