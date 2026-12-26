"""Terminal guidance for an argument-free launch; paths are never remembered."""
import sys
from .common import ToolError
from .packages import available_packages
from .picker import choose_game_directory, PickerUnavailable


def _path(value):
    value = value.strip()
    # Accept pasted quoted paths without interpreting Windows backslashes.
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return value


def _show_status(project, game):
    status = project.status(game)
    project.log(f"\n游戏资源：{status['archive']}")
    project.log(f"游戏版本：{status['game_version']}；当前语言：{status['locale'] or '原版'}")
    return status


def _select_game(project):
    # Piped input keeps CLI automation usable and must never open a dialog.
    if sys.stdin.isatty():
        project.log("正在打开游戏文件夹选择窗口…")
        try:
            value = choose_game_directory()
        except PickerUnavailable as error:
            project.log(f"{error}，请在终端手动输入游戏位置。")
        else:
            if value is None:
                project.log("已取消选择。")
                return None
            target = project.target(value)
            _show_status(project, target.archive)
            return target.archive
    while True:
        value = _path(input("\n游戏位置（q 返回或退出）："))
        if value.lower() == "q":
            return None
        if not value:
            project.log("请明确输入游戏位置；不会自动选择或读取配置文件。")
            continue
        target = project.target(value)
        _show_status(project, target.archive)
        return target.archive


def run_wizard(project):
    project.log("NEODITRONIX 本地化工具 · 终端引导")
    project.log("请选择游戏文件夹，再在终端选择操作。安装会自动保存原版备份。")
    project.log("手动输入也支持可执行文件、macOS .app 或 app.asar；输入 q 可返回或退出。")
    game = None
    while True:
        try:
            if game is None:
                game = _select_game(project)
                if game is None:
                    return 0
            project.log("\n1. 安装 / 切换语言\n2. 还原原版\n3. 查看状态\n4. 更换游戏位置\n0. 退出")
            action = input("选择操作：").strip().lower()
            if action in {"0", "q"}:
                return 0
            if action == "4":
                selected = _select_game(project)
                if selected is not None:
                    game = selected
            elif action == "3":
                _show_status(project, game)
            elif action == "2":
                project.restore(game)
                _show_status(project, game)
            elif action == "1":
                status = project.status(game)
                choices = available_packages(project.root, status["game_version"])
                if not choices:
                    project.log(f"仓库中没有适用于游戏 {status['game_version']} 的成品语言包，请更新工具及 packages 目录。")
                    continue
                project.log("\n可用的成品语言包：")
                for index, item in enumerate(choices, 1):
                    project.log(f"{index}. {item['name']} ({item['locale']}) · {item['package_version']}")
                selection = input("选择语言编号或代码（q 返回）：").strip()
                if selection.lower() == "q":
                    continue
                selected = next((item for index, item in enumerate(choices, 1)
                                 if selection in {str(index), item["locale"]}), None)
                if selected is None:
                    project.log("无效的语言选择，尚未安装。")
                    continue
                project.install(game, selected["locale"])
                _show_status(project, game)
            else:
                project.log("请输入菜单中的编号。")
        except (ToolError, OSError, ValueError, KeyError) as error:
            project.log(f"操作失败：{error}")
        except EOFError:
            project.log("\n已退出引导。")
            return 0
        except KeyboardInterrupt:
            project.log("\n已中止引导。")
            return 130
