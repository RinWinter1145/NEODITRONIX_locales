from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
from . import __version__
from .common import ToolError, operation_lock
from .languages import list_packs, load_pack, init_pack
from .platforms import discover_games
from .project import Project, DEFAULT_LOCALE
from .packages import available_packages, publish_package

def parser():
    result = argparse.ArgumentParser(description="NEODITRONIX 跨平台本地化工具")
    result.add_argument("--version", action="version", version=__version__)
    result.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parents[1], help=argparse.SUPPRESS)
    commands = result.add_subparsers(dest="command")
    descriptions = {"status": "查看游戏和安装状态", "install": "安装或切换成品语言包", "restore": "还原原版备份",
                    "inspect": "维护者：检查版本并提取原图", "build": "维护者：构建开发预览资源",
                    "verify": "维护者：验证开发构建", "render": "维护者：重新嵌字教程及图标"}
    for name in ("status", "inspect", "build", "verify", "install", "restore", "render"):
        command = commands.add_parser(name, help=descriptions[name])
        command.add_argument("--game-dir", required=name!="verify",
                             help="可选；与指定游戏原版对照" if name=="verify" else "游戏目录、可执行文件、macOS .app 或 app.asar")
        command.add_argument("--locale", help="语言代码，例如 zh-CN、ja-JP")
        command.add_argument("--json", action="store_true", help="输出 JSON")
        if name in ("build", "render"):
            command.add_argument("--allow-incomplete", action="store_true", help="允许构建尚未完成的语言模板")
        if name == "build": command.add_argument("--render", action="store_true", help="使用包内字体重新嵌字")
    discovery = commands.add_parser("discover")
    discovery.add_argument("--json",action="store_true")
    packages = commands.add_parser("packages", help="列出仓库中的成品语言包")
    packages.add_argument("--game-version")
    packages.add_argument("--json", action="store_true")
    publish = commands.add_parser("pack", help="维护者：发布成品语言包到 packages 目录")
    publish.add_argument("--locale", required=True)
    publish.add_argument("--game-version", required=True)
    publish.add_argument("--package-version", default="1.0.0")
    publish.add_argument("--json", action="store_true")
    locales = commands.add_parser("locales").add_subparsers(dest="locale_command",required=True)
    listing = locales.add_parser("list")
    listing.add_argument("--all",action="store_true")
    listing.add_argument("--json",action="store_true")
    creation = locales.add_parser("init")
    creation.add_argument("code");creation.add_argument("--name",required=True);creation.add_argument("--native-locale")
    validation = locales.add_parser("validate")
    validation.add_argument("code");validation.add_argument("--allow-incomplete",action="store_true")
    font = commands.add_parser("font")
    font.add_argument("--locale",required=True);font.add_argument("--source",type=Path,required=True)
    font.add_argument("--license",type=Path,required=True);font.add_argument("--face-index",type=int,default=0)
    return result

def main(argv=None):
    for stream in (sys.stdin,sys.stdout,sys.stderr):
        if hasattr(stream,"reconfigure"):stream.reconfigure(encoding="utf-8",errors="replace")
    command_parser = parser()
    arguments = command_parser.parse_args(argv)
    logs = (lambda line:print(line,file=sys.stderr)) if getattr(arguments,"json",False) else print
    try:
        project = Project(arguments.project_root,logs)
        if not arguments.command:
            from .wizard import run_wizard
            return run_wizard(project)
        command = arguments.command
        locale = getattr(arguments,"locale",None) or DEFAULT_LOCALE
        game = getattr(arguments,"game_dir",None)
        result = None
        if command == "packages":
            result = available_packages(project.root, arguments.game_version)
        elif command == "pack":
            result = publish_package(project.root, locale, arguments.game_version, arguments.package_version)
            logs("成品包已写入 packages/，请将语言包文件和 index.json 一起提交到仓库。")
        elif command == "discover":
            result = [{"root":str(target.root),"archive":str(target.archive),"layout":target.layout} for target in discover_games()]
        elif command == "locales":
            if arguments.locale_command == "list":
                result = [{"code":item["code"],"name":item["name"],"status":item.get("status","ready")} for item in list_packs(project.root,arguments.all)]
            elif arguments.locale_command == "init":
                folder = init_pack(project.root,arguments.code,arguments.name,arguments.native_locale)
                logs(f"已建立语言模板：{folder}；空译文会回退到英文。")
            else:
                pack = load_pack(project.root,arguments.code,arguments.allow_incomplete)
                result = {"valid":True,"locale":pack.code,"dictionary_entries":len(pack.dictionary),
                          "translated_entries":sum(k != v for k,v in pack.dictionary.items()),"untranslated_entries":len(pack.untranslated)}
        elif command == "font":
            from .authoring import make_fonts
            pack = load_pack(project.root,locale,True,check_font=False)
            make_fonts(pack,arguments.source,arguments.license,arguments.face_index,logs)
        elif command == "render":
            from .authoring import render_images
            pack = load_pack(project.root,locale,arguments.allow_incomplete)
            target = project.target(game)
            with operation_lock(project.root): result = render_images(pack,project.original(target),project.root,logs)
        elif command == "status": result = project.status(game)
        elif command == "inspect": result = project.inspect(game)
        elif command == "build": result = project.build(game,locale,arguments.render,arguments.allow_incomplete)
        elif command == "verify":
            source = project.original(project.target(game)) if game else None
            result = project.verify(locale,source=source)
        elif command == "install":
            project.install(game,locale)
        elif command == "restore": project.restore(game)
        if result is not None:
            if not getattr(arguments,"json",False) and command=="build":
                result = {key:result[key] for key in ("locale","game_version","translated_entries","untranslated_entries","output_size")}
            if not getattr(arguments,"json",False) and command=="render":result={"rendered_tutorials":len(result)}
            print(json.dumps(result,ensure_ascii=False,indent=2))
        return 0
    except KeyboardInterrupt:
        print("\n操作已中止。", file=sys.stderr)
        return 130
    except (ToolError,OSError,ValueError,KeyError) as error:
        print(f"操作失败：{error}",file=sys.stderr)
        return 1
