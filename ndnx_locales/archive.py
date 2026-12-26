"""ASAR reader/writer implemented entirely with the Python standard library."""
from __future__ import annotations
import copy
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import struct
import tempfile
from .common import ToolError

BLOCK = 4 * 1024 * 1024

def archive_name(value: str) -> str:
    path = PurePosixPath(value)
    if not value or path.is_absolute() or ".." in path.parts or "\\" in value or ":" in value:
        raise ToolError(f"无效的归档路径：{value}")
    return str(path)

class Archive:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.size = self.path.stat().st_size
        with self.path.open("rb") as stream:
            raw = stream.read(16)
            if len(raw) != 16:
                raise ToolError("ASAR 文件头不完整")
            outer, size, payload, length = struct.unpack("<4I", raw)
            if outer != 4 or size != payload + 4 or not 0 < length <= 64 * 1024 * 1024:
                raise ToolError("ASAR 文件头无效")
            self.base = 8 + size
            if self.base > self.size or length > size - 8:
                raise ToolError("ASAR 文件头超出文件范围")
            try:
                self.header = json.loads(stream.read(length))
            except ValueError as error:
                raise ToolError("ASAR 文件头 JSON 无效") from error
        if not isinstance(self.header.get("files"), dict):
            raise ToolError("ASAR 根目录无效")

    def entry(self, name):
        node = self.header
        for part in archive_name(name).split("/"):
            node = node["files"][part]
        return node

    def read(self, name, _visited=None):
        name = archive_name(name)
        visited = set() if _visited is None else _visited
        if name in visited or len(visited) > 40:
            raise ToolError("ASAR 链接循环")
        visited.add(name)
        node = self.entry(name)
        if "link" in node:
            return self.read(node["link"], visited)
        if node.get("unpacked"):
            root = Path(str(self.path) + ".unpacked").resolve()
            target = root.joinpath(*PurePosixPath(name).parts).resolve()
            if not target.is_relative_to(root):
                raise ToolError("ASAR 外置资源路径越界")
            return target.read_bytes()
        try:
            offset, size = int(node["offset"]), int(node["size"])
        except (KeyError, ValueError, TypeError) as error:
            raise ToolError(f"ASAR 文件条目无效：{name}") from error
        if offset < 0 or size < 0 or self.base + offset + size > self.size:
            raise ToolError(f"ASAR 文件条目超出范围：{name}")
        with self.path.open("rb") as stream:
            stream.seek(self.base + offset)
            return stream.read(size)

    def version(self):
        return json.loads(self.read("package.json"))["version"]

    def entries(self):
        def walk(node, prefix=""):
            for name, item in node["files"].items():
                path = prefix + name
                if "files" in item:
                    yield from walk(item, path + "/")
                else:
                    yield path, item
        yield from walk(self.header)

def repack(source: Archive, output: Path, replacements: dict[str, bytes]):
    output = Path(output).resolve()
    if output == source.path:
        raise ToolError("构建位置不能覆盖游戏原文件")
    header = copy.deepcopy(source.header)
    offset = source.size - source.base
    for name, data in replacements.items():
        parts = archive_name(name).split("/")
        node = header
        for part in parts[:-1]:
            node = node.setdefault("files", {}).setdefault(part, {"files": {}})
        old = node.setdefault("files", {}).get(parts[-1], {})
        node["files"][parts[-1]] = {
            **({"executable": True} if old.get("executable") else {}),
            "size": len(data), "offset": str(offset), "integrity": {
                "algorithm": "SHA256", "hash": hashlib.sha256(data).hexdigest(), "blockSize": BLOCK,
                "blocks": [hashlib.sha256(data[p:p + BLOCK]).hexdigest() for p in range(0, len(data), BLOCK)]}}
        offset += len(data)
    raw = json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    padding = (-len(raw)) % 4
    prefix = struct.pack("<4I", 4, len(raw) + padding + 8, len(raw) + padding + 4, len(raw)) + raw + b"\0" * padding
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, filename = tempfile.mkstemp(prefix="app-asar-", suffix=".building", dir=output.parent)
    temporary = Path(filename)
    try:
        with os.fdopen(fd, "wb") as out, source.path.open("rb") as original:
            out.write(prefix)
            original.seek(source.base)
            shutil.copyfileobj(original, out, 8 * 1024 * 1024)
            for data in replacements.values():
                out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)

def payload_hash(archive: Archive, length: int):
    result = hashlib.sha256()
    with archive.path.open("rb") as stream:
        stream.seek(archive.base)
        while length:
            block = stream.read(min(length, 8 * 1024 * 1024))
            if not block:
                raise ToolError("ASAR 数据区被截断")
            result.update(block)
            length -= len(block)
    return result.hexdigest()
