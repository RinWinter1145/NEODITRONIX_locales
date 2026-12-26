from __future__ import annotations
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import tempfile
from . import __version__
from .archive import Archive, repack, payload_hash
from .common import ToolError, read_json, save_json, digest, operation_lock, atomic_bytes
from .languages import load_pack
from .patching import patch_bundle
from .packages import compile_resources, load_prepared
from .platforms import resolve_game, ensure_stopped, check_install_constraints

MARKER = "dist/ndnx-l10n/manifest.json"
LEGACY_MARKER = "dist/ndnx-zh/manifest.json"
DEFAULT_LOCALE = "zh-CN"

class Project:
    def __init__(self, root, log=print):
        self.root = Path(root).resolve()
        self.log = log

    def target(self, value=None):
        if not value: raise ToolError("必须通过 --game-dir 指定游戏目录、可执行文件、.app 或 app.asar。")
        return resolve_game(value)

    def recipe(self, source, prepared=None):
        version = source.version()
        if not isinstance(version,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}",version):
            raise ToolError("游戏版本字段无效")
        if prepared is None:
            recipe_path = self.root / "supported" / (version + ".json")
            if not recipe_path.is_file(): raise ToolError(f"尚未适配游戏版本 {version}")
            recipe = read_json(recipe_path)
        else:
            recipe = prepared
            if recipe["version"] != version: raise ToolError("游戏与成品语言包的版本不匹配")
        main = source.read(recipe["main"])
        if hashlib.sha256(main).hexdigest() != recipe["main_sha256"]:
            raise ToolError("主程序与已验证版本不一致；请使用受支持的原版或本工具的原版备份。")
        return recipe

    def build_dir(self, locale):
        # load_pack validates locale codes before this directory is used.
        return self.root / "build" / locale

    def journal_path(self, target):
        identity = os.path.normcase(str(target.archive)).encode("utf-8")
        return self.root / "backups" / "targets" / (hashlib.sha256(identity).hexdigest()[:20] + ".json")

    def journal(self, target):
        path = self.journal_path(target)
        if path.is_file(): return read_json(path)
        legacy = self.root / "backups/installed.json"
        if legacy.is_file():
            state = read_json(legacy)
            if os.path.normcase(str(resolve_game(state["game_dir"]).archive)) == os.path.normcase(str(target.archive)):
                return {"archive": str(target.archive), "backup": state["backup"],
                        "source_sha256": state["source_sha256"], "installed_sha256": state["installed_sha256"], "locale": "zh-CN"}
        return None

    @staticmethod
    def marker(archive):
        for path in (MARKER, LEGACY_MARKER):
            try: return json.loads(archive.read(path))
            except KeyError: pass
        return None

    def original(self, target, prepared=None):
        current = Archive(target.archive)
        if not self.marker(current):
            self.recipe(current, prepared)
            return current
        state = self.journal(target)
        accepted = ({state["installed_sha256"],state.get("previous_installed_sha256")} if state and state.get("pending") else
                    {state["installed_sha256"]} if state else set())
        if not state or digest(target.archive) not in accepted:
            raise ToolError("当前资源带有本地化标记，但没有匹配的安装记录；不能在其上叠加补丁。")
        backup = Path(state["backup"])
        if not backup.is_absolute(): backup = self.root / "backups" / backup
        if not backup.is_file() or digest(backup) != state["source_sha256"]: raise ToolError("找不到有效的原版备份")
        source = Archive(backup)
        self.recipe(source, prepared)
        return source

    def inspect(self, value=None, extract=True):
        target = self.target(value)
        source = self.original(target)
        recipe = self.recipe(source)
        if extract:
            for name in recipe.get("source_assets", []):
                output = self.root / "work/originals" / Path(*name.split("/"))
                atomic_bytes(output, source.read(name))
        result = {"game_version": source.version(), "layout": target.layout, "archive": str(target.archive), "supported": True}
        self.log(f"游戏 {source.version()}，{target.layout} 目录结构，主程序校验通过。")
        return result

    def build(self, value=None, locale=None, render=False, allow_incomplete=False):
        locale = locale or DEFAULT_LOCALE
        pack = load_pack(self.root, locale, allow_incomplete)
        target = self.target(value)
        with operation_lock(self.root):
            source = self.original(target)
            recipe = self.recipe(source)
            if render:
                from .authoring import render_images
                render_images(pack, source, self.root, self.log)
                pack = load_pack(self.root, locale, allow_incomplete)
            self.log(f"构建 {pack.manifest['name']} ({locale})：使用包内字体与素材。")
            patched, audit = patch_bundle(source.read(recipe["main"]), recipe)
            replacements = compile_resources(self.root, pack, recipe)
            replacements[recipe["main"]] = patched
            manifest = {"schema_version": 2, "mod": "NEODITRONIX locales", "mod_version": __version__, "locale": locale,
                        "locale_name": pack.manifest["name"], "game_version": source.version(), "source_layout": target.layout,
                        "source_sha256": digest(source.path),
                        "dictionary_entries": len(pack.dictionary), "translated_entries": sum(k != v for k,v in pack.dictionary.items()),
                        "untranslated_entries": len(pack.untranslated), "incomplete": pack.manifest.get("status") == "draft",
                        "files": {name: hashlib.sha256(data).hexdigest() for name,data in replacements.items()}, "patch_audit": audit}
            replacements[MARKER] = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            output = self.build_dir(locale)
            self.log("正在写入独立 ASAR 资源包…")
            repack(source, output / "app.asar", replacements)
            manifest.update(output_sha256=digest(output / "app.asar"), output_size=(output / "app.asar").stat().st_size)
            save_json(output / "manifest.json", manifest)
            self.verify(locale, source=source)
            if (self.root/"src/gallery.html").is_file():
                from .preview import write_gallery
                write_gallery(self.root)
            self.log(f"构建完成：{output / 'app.asar'}")
            return manifest

    def verify(self, locale=None, source=None, folder=None):
        locale = locale or DEFAULT_LOCALE
        if not __import__("re").fullmatch(r"[A-Za-z][A-Za-z0-9-]{1,39}", locale): raise ToolError("语言代码无效")
        output = Path(folder) if folder is not None else self.build_dir(locale)
        manifest = read_json(output / "manifest.json")
        patched = Archive(output / "app.asar")
        if digest(patched.path) != manifest["output_sha256"]: raise ToolError("构建产物校验失败")
        for name, expected in manifest["files"].items():
            if hashlib.sha256(patched.read(name)).hexdigest() != expected: raise ToolError(f"资源回读校验失败：{name}")
        untouched = None
        length = None
        if source is not None:
            if digest(source.path) != manifest["source_sha256"]: raise ToolError("用于验证的原版不匹配")
            untouched = 0
            for name, entry in source.entries():
                if name not in manifest["files"]:
                    if patched.entry(name) != entry: raise ToolError(f"原资源条目改变：{name}")
                    untouched += 1
            length = source.size - source.base
            if payload_hash(source, length) != payload_hash(patched, length): raise ToolError("原数据区校验失败")
        result = {"passed": True, "locale": locale, "patched_files": len(manifest["files"]),
                  "source_compared": source is not None, "untouched_entries": untouched, "original_payload_bytes_verified": length}
        save_json(output / "verification.json", result)
        self.log(f"验证通过：{len(manifest['files'])} 项资源回读一致，原数据区比较：{source is not None}。")
        return result

    @staticmethod
    def copy_atomic(source, destination, expected, current_expected=None):
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=destination.name + ".", suffix=".copying", dir=destination.parent)
        os.close(fd)
        temporary = Path(name)
        try:
            shutil.copy2(source, temporary)
            if digest(temporary) != expected: raise ToolError("复制后的文件校验失败")
            if current_expected is not None and digest(destination) != current_expected:
                raise ToolError("复制过程中目标资源发生变化，已停止替换。")
            os.replace(temporary, destination)
        finally: temporary.unlink(missing_ok=True)

    def install(self, value=None, locale=None):
        locale = locale or DEFAULT_LOCALE
        if not __import__("re").fullmatch(r"[A-Za-z][A-Za-z0-9-]{1,39}", locale): raise ToolError("语言代码无效")
        target = self.target(value)
        with operation_lock(self.root):
            ensure_stopped(target)
            check_install_constraints(target)
            package = load_prepared(self.root, locale, Archive(target.archive).version())
            current = digest(target.archive)
            existing = self.journal(target)
            if existing and existing.get("package_sha256") == package.sha256 and current == existing["installed_sha256"]:
                if existing.get("pending"):
                    existing["pending"] = False
                    existing.pop("previous_installed_sha256",None)
                    save_json(self.journal_path(target),existing)
                self.log("该语言包已经安装。")
                return
            source = self.original(target, package.recipe)
            self.log(f"应用成品语言包：{package.manifest['name']} {package.manifest['package_version']}。")
            patched, audit = patch_bundle(source.read(package.recipe["main"]), package.recipe)
            replacements = dict(package.resources)
            replacements[package.recipe["main"]] = patched
            manifest = {"schema_version": 2, "mod": "NEODITRONIX locales", "mod_version": __version__,
                        "locale": locale, "locale_name": package.manifest["name"], "game_version": source.version(),
                        "package_version": package.manifest["package_version"], "package_sha256": package.sha256,
                        "source_layout": target.layout, "source_sha256": digest(source.path),
                        "files": {name: hashlib.sha256(data).hexdigest() for name, data in replacements.items()}, "patch_audit": audit}
            replacements[MARKER] = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
            folder = self.root / "work/install" / self.journal_path(target).stem
            try:
                self.log("正在应用资源并校验，完成后将自动安装…")
                repack(source, folder / "app.asar", replacements)
                manifest.update(output_sha256=digest(folder / "app.asar"), output_size=(folder / "app.asar").stat().st_size)
                save_json(folder / "manifest.json", manifest)
                self._install_candidate(target, locale, source, folder, manifest, current, package.sha256)
            finally:
                (folder / "app.asar").unlink(missing_ok=True)

    def _install_candidate(self, target, locale, source, folder, manifest, current, package_sha256):
        self.verify(locale, source, folder=folder)
        backup = self.root / "backups/originals" / (manifest["source_sha256"] + ".asar")
        if not backup.exists(): self.copy_atomic(source.path, backup, manifest["source_sha256"])
        if digest(backup) != manifest["source_sha256"]: raise ToolError("原版备份校验失败")
        if digest(target.archive) != current: raise ToolError("安装过程中游戏资源发生变化，已停止。")
        ensure_stopped(target)
        state = {"schema_version": 2, "archive": str(target.archive), "locale": locale,
                 "backup": str(backup.relative_to(self.root / "backups")), "source_sha256": manifest["source_sha256"],
                 "package_sha256": package_sha256,
                 "installed_sha256": manifest["output_sha256"],"pending":True,"previous_installed_sha256":current}
        save_json(self.journal_path(target), state)
        self.copy_atomic(folder / "app.asar", target.archive, manifest["output_sha256"],current)
        state["pending"] = False
        state.pop("previous_installed_sha256",None)
        save_json(self.journal_path(target),state)
        self.log(f"已安装 {locale}。可使用 restore 还原，或选择其他成品语言包直接切换。")

    def restore(self, value=None):
        target = self.target(value)
        with operation_lock(self.root):
            ensure_stopped(target)
            state = self.journal(target)
            if not state: raise ToolError("没有找到该游戏位置的安装记录")
            current = digest(target.archive)
            if current == state["source_sha256"]:
                self.log("当前已经是原版。")
                return
            accepted = {state["installed_sha256"]}
            if state.get("pending"):accepted.add(state.get("previous_installed_sha256"))
            if current not in accepted: raise ToolError("游戏已更新或被其他工具修改，拒绝用旧备份覆盖。")
            backup = Path(state["backup"])
            if not backup.is_absolute(): backup = self.root / "backups" / backup
            if digest(backup) != state["source_sha256"]: raise ToolError("原版备份校验失败")
            self.copy_atomic(backup, target.archive, state["source_sha256"],current)
            self.log("已还原安装前的原版资源。")

    def status(self, value=None):
        target = self.target(value)
        archive = Archive(target.archive)
        marker = self.marker(archive)
        return {"archive": str(target.archive), "layout": target.layout, "game_version": archive.version(),
                "installed": bool(marker), "locale": (marker.get("locale", "zh-CN") if marker else None),
                "mod_version": marker.get("mod_version") if marker else None, "tool_version": __version__}
