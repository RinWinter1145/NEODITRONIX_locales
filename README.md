# NEODITRONIX 本地化工具 0.3.1

## 启动引导

下载完整仓库或解压发布包，在工具目录执行：

```text
python -m pip install -r requirements.txt
python localize.py
```

不传任何参数即进入引导：弹窗选择游戏文件夹 → 在终端选择安装 / 切换语言 → 选择成品语言包。菜单也提供还原原版、查看状态和更换游戏位置；更换位置时会再次弹出选择窗口。初次取消选择会退出引导，更换位置时取消则保留当前目标。输入 `q` 返回或退出，`Ctrl+C` 中止。

请保留工具目录中的 `backups/`，用于还原。

`游戏位置` 可以是：

- Windows / Linux 的游戏文件夹，或 `NEODITRONIX.exe` / `NEODITRONIX`。
- macOS 的 `NEODITRONIX.app`、其内部主程序，或 `Contents` 目录。
- 三个平台的 `app.asar` 文件。

路径弹窗选择游戏文件夹即可；macOS 也可选包含 `.app` 的文件夹。命令参数或手动输入支持上列所有位置.

## 直接使用命令

```text
python localize.py packages
python localize.py status --game-dir "游戏位置"
python localize.py install --game-dir "游戏位置" --locale zh-CN
python localize.py restore --game-dir "游戏位置"
python localize.py --help
```

## 语言包

- **zh-CN 简体中文**：适配游戏 3.0.4

## 维护者开发

译文、图片和字体在 `locales/<语言代码>/` 维护，详见 [语言包说明](docs/language-packs.md)。开发预览与发布命令：

```text
python localize.py locales validate zh-CN
python localize.py build --game-dir "游戏位置" --locale zh-CN
python localize.py verify --locale zh-CN
python localize.py pack --locale zh-CN --game-version 3.0.4 --package-version 1.0.0
python scripts/package_release.py
```

`build` / `verify` 用于维护者检查开发资源；`install` 始终使用仓库成品包，不会安装开发构建。`pack` 不读取游戏，只把已经完成的运行时、翻译素材、字体和适配规则打包。同一个包版本不能被不同内容覆盖，修改后递增 `--package-version`。

`verify` 默认只读取开发构建，不读取游戏或清单中的历史源路径。需要与原版比较时，显式传入 `--game-dir "游戏位置"`。

重新嵌字图片才需要 `requirements-authoring.txt`。`render`、`font`、`inspect` 也仅供维护者使用，说明见开发文档。

## 目录

```text
localize.py               Python 入口，无参数启动引导
ndnx_locales/             CLI、引导、成品包安装与维护者工具
packages/index.json       成品包目录及校验值
packages/<语言>/<版本>/   可直接安装的 .ndnxlang
locales/                  维护者使用的各语言源文件
supported/                游戏版本适配规则源文件
src/runtime.js            Electron 显示钩子模板
build/<语言>/             维护者开发构建
backups/originals/         原版资源
backups/targets/           按游戏位置保存的安装和恢复记录
```
