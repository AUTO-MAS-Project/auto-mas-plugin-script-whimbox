"""从 WhimboxScripts 的 Git 对象打包脚本，按公开文件摘要发布到 Data。"""

import argparse
import gzip
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path, PureWindowsPath

BUNDLE = Path("dist/whimbox-scripts.json.gz")
CURL = ["curl", "--disable", "-fsS", "--proto", "=https", "--max-time", "60"]


def git_scripts(source: Path):
    # 读取提交内容，避免工作区换行转换、未跟踪文件或符号链接改变分发内容。
    tree = subprocess.check_output(["git", "ls-tree", "-rz", "HEAD"], cwd=source)
    for entry in tree.split(b"\0")[:-1]:
        attrs, path = entry.decode().split("\t", 1)
        if not path.endswith(".json") or path.startswith("."):
            continue
        mode, _, oid = attrs.split()
        if mode not in ("100644", "100755"):
            raise ValueError(f"不是普通文件 {path!r}")
        yield (
            path,
            subprocess.check_output(["git", "cat-file", "blob", oid], cwd=source),
        )


def build(files, output: Path):
    scripts = {}
    hashes = {}
    paths = set()
    names = set()
    for path, raw in files:
        if (
            re.search(r'[\\:*?"<>|\x00-\x1f]', path)
            or any(
                not part
                or part.endswith((" ", "."))
                or PureWindowsPath(part).is_reserved()
                for part in path.split("/")
            )
            or path.casefold() in paths
        ):
            raise ValueError(f"脚本路径无效或重复 {path!r}")
        paths.add(path.casefold())
        text = raw.decode("utf-8")
        record = json.loads(text)
        info = record["info"]
        name, kind = info["name"], info["type"]
        if not all(isinstance(s, str) and s.strip() for s in (name, kind)):
            raise ValueError(f"缺少脚本名称或类型 {path!r}")
        # 与上游的两个名称索引一致，乐谱和宏共用一个索引。
        key = "steps" if kind in ("宏", "乐谱") else "points"
        items = record.get(key)
        required = (
            {"type"}
            if key == "steps"
            else {"id", "move_mode", "point_type", "position"}
        )
        if (
            not isinstance(items, list)
            or not items
            or not all(isinstance(i, dict) and required <= i.keys() for i in items)
        ):
            raise ValueError(f"无效的 {key} 数组 {path!r}")
        if (key, name) in names:
            raise ValueError(f"脚本重名 {name!r}")
        names.add((key, name))
        key_path = f"scripts/{path}"
        scripts[key_path] = text
        hashes[key_path] = hashlib.sha256(raw).hexdigest()
    if not scripts:
        raise ValueError("上游没有脚本")

    # 共用一个 gzip 流，保留脚本原文。固定键序、文件名和时间，避免重复发布。
    payload = json.dumps(
        {"manifest": {"version": 1, "files": hashes}, "scripts": scripts},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    output.parent.mkdir(parents=True, exist_ok=True)
    with (
        output.open("wb") as file,
        gzip.GzipFile(
            filename="", mode="wb", fileobj=file, compresslevel=9, mtime=0
        ) as archive,
    ):
        archive.write(payload)
    print(
        f"{len(scripts)} 个脚本，SHA-256 {hashlib.sha256(output.read_bytes()).hexdigest()}"
    )


def public_digest(url: str) -> str:
    result = subprocess.check_output(
        [*CURL, "-IL", "-o", os.devnull, "-w", "%{http_code} %header{etag}", url]
    )
    match = re.fullmatch(rb'200 "([0-9a-f]{64})"', result)
    if not match:
        raise ValueError("Data 未返回有效的公开文件摘要")
    return match[1].decode()


def publish():
    file_id = os.environ["WHIMBOX_SCRIPTS_FILE_ID"]
    url = os.environ["WHIMBOX_SCRIPTS_PUBLIC_URL"]
    if not re.fullmatch(r"[1-9][0-9]*", file_id) or not re.fullmatch(
        r"https://data\.auto-mas\.top/api/v1/files/[\w-]+/[\w-]+/[\w-]+/download", url
    ):
        raise ValueError("请配置 Data 文件 ID 和固定公开下载地址")
    digest = hashlib.sha256(BUNDLE.read_bytes()).hexdigest()
    if public_digest(url) == digest:
        print("脚本内容没有变化，跳过上传")
        return

    token = os.environ["WHIMBOX_SCRIPTS_TOKEN"]
    if not token or not token.isprintable() or token.isspace():
        raise ValueError("请配置 WHIMBOX_SCRIPTS_TOKEN")
    # 境外 runner 直连 Data 的上传入口，不随重定向转发凭据，不重试 POST。
    response = subprocess.check_output(
        [
            *CURL,
            "-H",
            "@-",
            "-F",
            f"file=@{BUNDLE.as_posix()};type=application/gzip",
            "--form-string",
            f"change_note=nikkigallery/WhimboxScripts@{os.environ['SOURCE_COMMIT']}",
            f"https://data2.auto-mas.top/api/v1/user/files/{file_id}/versions",
        ],
        input=f"Authorization: Bearer {token}\n".encode(),
    )
    result = json.loads(response)
    if result["code"] != 0:
        raise RuntimeError("Data 未接受上传")
    data = result["data"]
    version = data["version"]
    location = "/".join(
        data[key] for key in ("project_key", "category_key", "file_key")
    )
    if (
        data["id"] != int(file_id)
        or url != f"https://data.auto-mas.top/api/v1/files/{location}/download"
        or version["sha256"] != digest
        or version["review_status"] != "approved"
        or data["published_version_no"] != version["version_no"]
    ):
        raise RuntimeError("Data 未确认发布，请检查目标文件和版本审核状态")
    for delay in (0, 5, 15):
        time.sleep(delay)
        if public_digest(url) == digest:
            print(f"Data 版本 {version['version_no']} 已发布并校验")
            return
    raise RuntimeError("Data 公开下载地址的摘要与上传包不一致")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    commands.add_parser("build").add_argument("source", type=Path)
    commands.add_parser("publish")
    args = parser.parse_args()
    if args.command == "build":
        build(git_scripts(args.source), BUNDLE)
    else:
        publish()
