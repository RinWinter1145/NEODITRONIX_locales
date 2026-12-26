from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import re
from .archive import archive_name
from .common import ToolError, read_json, save_json, digest

CODE = re.compile(r"^[A-Za-z][A-Za-z0-9-]{1,39}$")

def validate_manifest(manifest):
    if not isinstance(manifest,dict):raise ToolError("manifest.json 必须是对象")
    for key in ("code","name","ui"):
        if not isinstance(manifest.get(key),str) or not manifest[key]:raise ToolError(f"语言包缺少字符串字段：{key}")
    if manifest.get("schema_version")!=1 or not CODE.fullmatch(manifest["code"]):raise ToolError("语言包代码或接口版本无效")
    if manifest.get("status") not in {"ready","draft","reference"}:raise ToolError("语言包 status 应为 ready、draft 或 reference")
    if not isinstance(manifest.get("assets"),dict) or not all(isinstance(k,str) and isinstance(v,str) for k,v in manifest["assets"].items()):raise ToolError("assets 必须是路径映射")
    if not isinstance(manifest.get("preserve",[]),list):raise ToolError("preserve 必须是列表")
    for key in ("rules","native","tutorial","icons","fallback","native_game_locale"):
        if manifest.get(key) is not None and not isinstance(manifest[key],str):raise ToolError(f"{key} 必须是字符串")
    if manifest.get("font") is not None:
        font=manifest["font"]
        if not isinstance(font,dict) or not all(isinstance(font.get(k),str) and font[k] for k in ("file","family","coverage","license")):raise ToolError("font 需要 file、family、coverage 和 license")
    if manifest.get("typesetting") is not None:
        font=manifest["typesetting"]
        if not isinstance(font,dict) or not isinstance(font.get("file"),str) or not isinstance(font.get("index",0),int) or font.get("index",0)<0:raise ToolError("typesetting 需要字体路径及非负整数 index")

@dataclass
class LanguagePack:
    root: Path
    manifest: dict
    dictionary: dict[str, str]
    rules: list[dict]
    native: dict
    untranslated: list[str]

    @property
    def code(self): return self.manifest["code"]

    def file(self, relative):
        if not isinstance(relative, str) or not relative: raise ToolError("语言包文件名无效")
        target = (self.root / relative).resolve()
        if not target.is_relative_to(self.root.resolve()): raise ToolError(f"语言包文件越界：{relative}")
        return target

    def glyphs(self):
        text = "".join(self.dictionary.values()) + "".join(rule["replacement"] for rule in self.rules)
        for category in self.native.values(): text += "".join(category.values())
        return "".join(sorted({c for c in text if ord(c) > 127}))

    def runtime_config(self):
        return {"code": self.code, "dictionary": self.dictionary, "rules": self.rules,
                "nativeGameLocale": self.manifest.get("native_game_locale"), "nativeOverrides": self.native,
                "preserve": self.manifest.get("preserve", []), "glyphs": self.glyphs(),
                "font": ({"family": self.manifest["font"]["family"], "url": "/ndnx-l10n/ui-font.otf"}
                         if self.manifest.get("font") else None)}

def load_pack(project: Path, code: str, allow_draft=False, _seen=None, check_font=True) -> LanguagePack:
    if not CODE.fullmatch(code): raise ToolError(f"语言代码无效：{code}")
    seen = set() if _seen is None else _seen
    if code in seen: raise ToolError("语言包 fallback 存在循环")
    seen.add(code)
    folder = project / "locales" / code
    manifest = read_json(folder / "manifest.json")
    validate_manifest(manifest)
    if manifest.get("schema_version") != 1 or manifest.get("code") != code: raise ToolError(f"语言包版本或代码无效：{code}")
    if manifest.get("status") == "draft" and not allow_draft:
        raise ToolError(f"{code} 是未完成的语言模板；完成后将 status 改为 ready，或使用 --allow-incomplete 预览。")
    pack = LanguagePack(folder.resolve(), manifest, {}, [], {}, [])
    own = read_json(pack.file(manifest.get("ui", "ui.json")))
    if not isinstance(own, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in own.items()):
        raise ToolError("ui.json 必须是英文原文到译文的字符串映射")
    if manifest.get("fallback"):
        base = load_pack(project, manifest["fallback"], True, seen)
        pack.dictionary.update(base.dictionary)
    pack.untranslated = [key for key in pack.dictionary if not own.get(key)]
    pack.dictionary.update({key: value for key, value in own.items() if value})
    for word in manifest.get("preserve", []):
        if not isinstance(word, str): raise ToolError("preserve 必须是字符串列表")
        pack.dictionary.pop(word, None)
    if manifest.get("rules"):
        pack.rules = read_json(pack.file(manifest["rules"]))
        if not isinstance(pack.rules, list): raise ToolError("rules.json 必须是列表")
        for rule in pack.rules:
            if not isinstance(rule,dict):raise ToolError("每条动态规则必须是对象")
            if not isinstance(rule.get("pattern"), str) or not isinstance(rule.get("replacement"), str): raise ToolError("动态规则需要 pattern 和 replacement")
            if set(rule.get("flags", "")) - set("im"): raise ToolError("动态规则仅支持 i、m 标志")
            try: re.compile(rule["pattern"])
            except re.error as error: raise ToolError(f"动态翻译规则无效：{error}") from error
            if any(token in rule["pattern"] for token in ("(?P", "\\A", "\\Z", "(?i", "(?m", "(?s")):
                raise ToolError("动态规则不能使用 Python 专有正则语法")
    if manifest.get("native"):
        pack.native = read_json(pack.file(manifest["native"]))
        if not isinstance(pack.native, dict) or any(not isinstance(v, dict) or not all(isinstance(k, str) and isinstance(s, str) for k,s in v.items()) for v in pack.native.values()):
            raise ToolError("native.json 必须是 category -> key -> string 的映射")
    for target, relative in manifest.get("assets", {}).items():
        archive_name(target)
        if not target.startswith("dist/") or Path(target).suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
            raise ToolError(f"语言包素材只能替换 dist 下的图片：{target}")
        if not pack.file(relative).is_file(): raise ToolError(f"语言包缺少素材：{relative}")
    if manifest.get("font") and check_font:
        font = manifest["font"]
        for key in ("file", "coverage", "license"):
            if not pack.file(font[key]).is_file(): raise ToolError(f"语言包缺少字体文件：{font[key]}")
        coverage = read_json(pack.file(font["coverage"]))
        if coverage["font_sha256"] != digest(pack.file(font["file"])): raise ToolError("字体覆盖表与字体文件不匹配")
        missing = {ord(c) for c in pack.glyphs()} - set(coverage["codepoints"])
        if missing: raise ToolError("字体缺少译文字形：" + "".join(chr(c) for c in sorted(missing)) + "；请用 font 命令更新字体。")
    elif check_font and not manifest.get("font") and pack.glyphs() and manifest.get("status") == "ready":
        raise ToolError("包含非 ASCII 译文的正式语言包必须提供字体及覆盖表")
    return pack

def list_packs(project: Path, include_drafts=False):
    result = []
    for filename in sorted((project / "locales").glob("*/manifest.json")):
        item = read_json(filename)
        validate_manifest(item)
        if include_drafts or item.get("status") not in {"draft", "reference"}: result.append(item)
    return result

def init_pack(project: Path, code: str, name: str, native_locale=None):
    if not CODE.fullmatch(code): raise ToolError("请使用 ja-JP 这样的语言代码")
    folder = project / "locales" / code
    if folder.exists(): raise ToolError(f"语言包已存在：{code}")
    base = load_pack(project, "en", True)
    manifest = {"$schema":"../../schemas/language-pack.schema.json","schema_version": 1, "code": code, "name": name, "status": "draft", "fallback": "en",
                "native_game_locale": native_locale, "ui": "ui.json", "rules": "rules.json", "native": "native.json",
                "preserve": ["AUTOPLAY", "Autoplay", "CPU", "RAM"], "assets": {}}
    save_json(folder / "manifest.json", manifest)
    save_json(folder / "ui.json", {key: "" for key in base.dictionary})
    save_json(folder / "rules.json", [])
    save_json(folder / "native.json", {})
    return folder
