"""Prepared, game-independent language packages shipped in the repository."""
from __future__ import annotations
from dataclasses import dataclass
import hashlib
import io
import json
from pathlib import Path
import re
import zipfile
from . import __version__
from .archive import archive_name
from .common import ToolError, atomic_bytes, digest, operation_lock, read_json, save_json
from .languages import CODE, load_pack

VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}")
SHA256 = re.compile(r"[0-9a-f]{64}")
MAX_PACKAGE_BYTES = 256 * 1024 * 1024


def _safe_name(value):
    if not isinstance(value, str):
        raise ToolError("成品语言包文件路径必须是字符串")
    return archive_name(value)


def validate_recipe(recipe, version):
    if not isinstance(recipe, dict) or recipe.get("version") != version:
        raise ToolError("语言包适配规则的游戏版本不匹配")
    for field in ("main", "runtime_path"):
        _safe_name(recipe.get(field, ""))
    if not recipe["main"].startswith("dist/") or not recipe["main"].endswith(".js"):
        raise ToolError("语言包主程序路径无效")
    if recipe["runtime_path"] != "dist/ndnx-l10n/runtime.js":
        raise ToolError("语言包运行时路径无效")
    if not SHA256.fullmatch(str(recipe.get("main_sha256", ""))) or not isinstance(recipe.get("prefix"), str):
        raise ToolError("语言包适配规则缺少主程序校验值或入口")
    if not isinstance(recipe.get("patches"), list) or not recipe["patches"]:
        raise ToolError("语言包适配规则缺少补丁锚点")
    for item in recipe["patches"]:
        if (not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ("id", "find", "replace"))
                or not item["find"] or type(item.get("count")) is not int or item["count"] < 1):
            raise ToolError("语言包补丁锚点无效")


def compile_resources(root, pack, recipe):
    """Maintainer-only compilation; consumers use the bytes already in the ZIP."""
    runtime = (root / "src/runtime.js").read_text(encoding="utf-8")
    if runtime.count("__LOCALE_CONFIG__") != 1:
        raise ToolError("运行时模板的语言配置入口无效")
    runtime = runtime.replace("__LOCALE_CONFIG__", json.dumps(pack.runtime_config(), ensure_ascii=False))
    resources = {recipe["runtime_path"]: runtime.encode("utf-8")}
    for target, relative in pack.manifest.get("assets", {}).items():
        resources[target] = pack.file(relative).read_bytes()
    if pack.manifest.get("font"):
        font = pack.manifest["font"]
        resources["dist/ndnx-l10n/ui-font.otf"] = pack.file(font["file"]).read_bytes()
        resources["dist/ndnx-l10n/OFL.txt"] = pack.file(font["license"]).read_bytes()
        if font.get("notice"):
            resources["dist/ndnx-l10n/NOTICE.txt"] = pack.file(font["notice"]).read_bytes()
    return resources


def available_packages(root, game_version=None):
    path = Path(root) / "packages/index.json"
    if not path.is_file():
        return []
    catalog = read_json(path)
    if not isinstance(catalog, dict) or catalog.get("schema_version") != 1 or not isinstance(catalog.get("packages"), list):
        raise ToolError("成品语言包目录格式无效")
    result, seen = [], set()
    for item in catalog["packages"]:
        if not isinstance(item, dict):
            raise ToolError("成品语言包目录条目无效")
        if (not CODE.fullmatch(str(item.get("locale", "")))
                or not all(VERSION.fullmatch(str(item.get(k, ""))) for k in ("game_version", "package_version"))
                or not isinstance(item.get("name"), str) or not SHA256.fullmatch(str(item.get("sha256", "")))):
            raise ToolError("成品语言包目录字段无效")
        relative = _safe_name(item.get("file", ""))
        folder = (Path(root) / "packages").resolve()
        filename = (folder / relative).resolve()
        if not filename.is_relative_to(folder) or not filename.is_file():
            raise ToolError(f"仓库中缺少成品语言包：{relative}")
        key = (item["locale"], item["game_version"])
        if key in seen:
            raise ToolError("成品语言包目录存在重复的语言及游戏版本")
        seen.add(key)
        if game_version is None or item["game_version"] == game_version:
            result.append(dict(item))
    return result


@dataclass
class PreparedPackage:
    manifest: dict
    resources: dict[str, bytes]
    sha256: str

    @property
    def recipe(self):
        return self.manifest["recipe"]


def load_prepared(root, locale, game_version):
    if not isinstance(locale, str) or not CODE.fullmatch(locale):
        raise ToolError("语言代码无效")
    entry = next((p for p in available_packages(root, game_version) if p["locale"] == locale), None)
    if entry is None:
        raise ToolError(f"仓库中没有适用于游戏 {game_version} 的 {locale} 成品语言包；请更新工具及 packages 目录。")
    filename = Path(root) / "packages" / entry["file"]
    if filename.stat().st_size > MAX_PACKAGE_BYTES or digest(filename) != entry["sha256"]:
        raise ToolError("成品语言包校验失败，请重新获取仓库中的 packages 目录。")
    try:
        with zipfile.ZipFile(filename) as archive:
            entries = archive.infolist()
            names = [p.filename for p in entries]
            if len(entries) > 4096 or len(set(names)) != len(names) or sum(p.file_size for p in entries) > MAX_PACKAGE_BYTES:
                raise ToolError("成品语言包存在重复文件或超出大小限制")
            if "manifest.json" not in names or archive.getinfo("manifest.json").file_size > 1024 * 1024:
                raise ToolError("成品语言包缺少有效清单")
            manifest = json.loads(archive.read("manifest.json"))
            if (not isinstance(manifest, dict) or manifest.get("schema_version") != 1
                    or any(manifest.get(k) != entry[k] for k in ("locale", "game_version", "package_version", "name"))):
                raise ToolError("成品语言包清单与仓库目录不匹配")
            validate_recipe(manifest.get("recipe"), game_version)
            files = manifest.get("resources")
            if not isinstance(files, dict) or manifest["recipe"]["runtime_path"] not in files:
                raise ToolError("成品语言包缺少运行时资源")
            resources, expected_names = {}, {"manifest.json"}
            for target, metadata in files.items():
                _safe_name(target)
                allowed = (target == manifest["recipe"]["runtime_path"]
                           or target in {"dist/ndnx-l10n/ui-font.otf", "dist/ndnx-l10n/OFL.txt", "dist/ndnx-l10n/NOTICE.txt"}
                           or target.startswith("dist/") and Path(target).suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"})
                if not allowed or not isinstance(metadata, dict):
                    raise ToolError(f"成品语言包包含不支持的资源：{target}")
                payload = _safe_name(metadata.get("file", ""))
                if not payload.startswith("payload/") or payload in expected_names:
                    raise ToolError("成品语言包资源路径无效或重复")
                expected_names.add(payload)
                data = archive.read(payload)
                if len(data) != metadata.get("size") or hashlib.sha256(data).hexdigest() != metadata.get("sha256"):
                    raise ToolError(f"成品语言包资源校验失败：{target}")
                resources[target] = data
            if set(names) != expected_names:
                raise ToolError("成品语言包含有未声明文件")
            return PreparedPackage(manifest, resources, entry["sha256"])
    except (zipfile.BadZipFile, KeyError, ValueError, RuntimeError, NotImplementedError) as error:
        raise ToolError(f"成品语言包无法读取：{error}") from error


def publish_package(root, locale, game_version, package_version="1.0.0"):
    root = Path(root)
    if not all(isinstance(v, str) and VERSION.fullmatch(v) for v in (game_version, package_version)):
        raise ToolError("游戏或语言包版本格式无效")
    with operation_lock(root):
        pack = load_pack(root, locale)
        if pack.manifest["status"] != "ready":
            raise ToolError("只有 ready 状态的语言可以发布成品包")
        recipe = read_json(root / "supported" / (game_version + ".json"))
        validate_recipe(recipe, game_version)
        resources = compile_resources(root, pack, recipe)
        manifest = {"schema_version": 1, "locale": locale, "name": pack.manifest["name"],
                    "game_version": game_version, "package_version": package_version, "tool_version": __version__,
                    "dictionary_entries": len(pack.dictionary), "translated_entries": sum(k != v for k, v in pack.dictionary.items()),
                    "untranslated_entries": len(pack.untranslated), "recipe": recipe, "resources": {}}
        payloads = {}
        for index, (target, data) in enumerate(sorted(resources.items())):
            name = f"payload/{index:04d}{Path(target).suffix}"
            payloads[name] = data
            manifest["resources"][target] = {"file": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        payloads["manifest.json"] = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in sorted(payloads.items()):
                info = zipfile.ZipInfo(name, date_time=(2020, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                archive.writestr(info, data)
        data = buffer.getvalue()
        relative = f"{locale}/{game_version}/{package_version}.ndnxlang"
        filename = root / "packages" / relative
        checksum = hashlib.sha256(data).hexdigest()
        if filename.exists() and digest(filename) != checksum:
            raise ToolError("该版本成品包已存在且内容不同；请递增 --package-version。")
        catalog = available_packages(root)
        atomic_bytes(filename, data)
        item = {"locale": locale, "name": pack.manifest["name"], "game_version": game_version,
                "package_version": package_version, "file": relative, "sha256": checksum}
        catalog = [p for p in catalog if (p["locale"], p["game_version"]) != (locale, game_version)] + [item]
        save_json(root / "packages/index.json", {"schema_version": 1, "packages": sorted(catalog, key=lambda p: (p["locale"], p["game_version"]))})
        load_prepared(root, locale, game_version)
        return item
