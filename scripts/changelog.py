"""Collect unpublished release notes into the plugin market's changelog."""

import argparse
import re
import tomllib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent.parent
CATEGORIES = {
    "breaking": "破坏性变更",
    "feat": "新增",
    "change": "变更",
    "remove": "移除",
    "fix": "修复",
    "security": "安全",
}
FRAGMENT_NAME = re.compile(
    r"(?P<id>[A-Za-z0-9][A-Za-z0-9._-]*)\.(?P<kind>"
    + "|".join(CATEGORIES)
    + r")\.md"
)
NUMBER = r"(?:0|[1-9][0-9]*)"
VERSION = re.compile(rf"{NUMBER}\.{NUMBER}\.{NUMBER}(?:(?:a|b|rc){NUMBER})?")


def read_fragments(root: Path) -> list[tuple[Path, str, str]]:
    fragments = []
    identifiers = set()
    for path in sorted((root / "changelog.d").iterdir()):
        if path.name in {"README.md", ".gitkeep"}:
            continue
        match = FRAGMENT_NAME.fullmatch(path.name)
        if not match or path.is_symlink() or not path.is_file():
            raise ValueError(f"无效碎片：{path.name}")
        identifier = match["id"]
        if identifier in identifiers:
            raise ValueError(f"同一编号存在多个碎片：{identifier}")
        body = path.read_text(encoding="utf-8").strip()
        if (
            not body
            or "\n" in body
            or len(body) > 50
            or body.startswith(("#", "- ", "* "))
        ):
            raise ValueError(f"{path.name}：请写一句不超过 50 字的用户可见改动")
        identifiers.add(identifier)
        fragments.append((path, match["kind"], body))
    return fragments


def collect(root: Path, day: date) -> int:
    fragments = read_fragments(root)
    if not fragments:
        return 0

    version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["version"]
    if not VERSION.fullmatch(version):
        raise ValueError(f"不支持的插件版本：{version}")
    path = root / "CHANGELOG.md"
    history = path.read_bytes().decode("utf-8")
    if re.search(rf"^## \[{re.escape(version)}\](?:\s|$)", history, re.MULTILINE):
        raise ValueError(f"版本 {version} 已有日志，请先核对现有版本段及剩余碎片")

    first = re.search(r"^## \[", history, re.MULTILINE)
    if not first:
        raise ValueError("CHANGELOG.md 未找到历史版本标题")
    sections = [f"## [{version}] - {day.isoformat()}"]
    for kind, title in CATEGORIES.items():
        entries = [body for _, category, body in fragments if category == kind]
        if entries:
            sections.append(f"### {title}\n\n" + "\n".join(f"- {body}" for body in entries))
    section = "\n\n".join(sections) + "\n\n"
    result = history[: first.start()] + section + history[first.start() :]

    # Save the complete document before removing any consumed fragment.
    with TemporaryDirectory(dir=root) as directory:
        pending = Path(directory) / path.name
        pending.write_bytes(result.encode("utf-8"))
        pending.replace(path)
    for fragment, _, _ in fragments:
        fragment.unlink()
    return len(fragments)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("check", "collect"))
    args = parser.parse_args()
    try:
        if args.command == "check":
            print(f"已检查 {len(read_fragments(ROOT))} 个碎片")
        else:
            day = datetime.now(timezone(timedelta(hours=8))).date()
            print(f"已收录 {collect(ROOT, day)} 个碎片")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
