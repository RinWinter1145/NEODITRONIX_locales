# 添加或维护语言

本文面向维护者。普通用户运行 `python localize.py`，从终端菜单安装仓库中已准备好的成品包，无需执行本文中的构建或打包命令。

每种语言独占 `locales/<语言代码>/`。语言包接口版本为 1；JSON Schema 位于 `schemas/language-pack.schema.json`。文件统一使用 UTF-8，读取时也接受 Windows 编辑器保存的 UTF-8 BOM。

当前提供：

- `zh-CN`：261 条操作界面译文、15 张教程图片、2 个图标标签、运行字体与嵌字字体。
- `en`：英文基准，仅作为缺失条目的回退来源。
- `ja-JP`：日语空模板，状态为 `draft`。

## 新建

```text
python localize.py locales init ko-KR --name 한국어
python localize.py locales list --all
python localize.py locales validate ja-JP --allow-incomplete
```

日语模板已经建立。也可以删除未编辑的模板后重新运行：

```text
python localize.py locales init ja-JP --name 日本語 --native-locale jp
```

`native_game_locale` 映射到游戏原有的资源代码，例如简体中文为 `zh-Hans`、游戏当前日语目录为 `jp`。它用于开场两条自带提示；工具不会改写玩家保存的语言或按键设置。

## 内容

| 文件 / 字段 | 用途 |
| --- | --- |
| `manifest.json` | 名称、代码、状态、回退语言、素材和字体索引 |
| `ui.json` | 英文显示原文 → 译文；空值沿回退链查找，最后保留原文 |
| `rules.json` | 动态文本的基本正则和替换字符串 |
| `native.json` | 游戏原生分类 → 键 → 译文，例如覆盖 `gameplay.warning1` |
| `assets` | 游戏内图片路径 → 语言包内相对路径 |
| `font` | 游戏运行时使用的字体、字符覆盖表和许可 |
| `typesetting` | 图片重新嵌字时使用的字体及 TTC 字体索引 |
| `tutorial.json` | 15 张图的译文、文字框、字号、擦除区域和底纹取样区域 |
| `icons.json` | 图标标签的译文及嵌字位置 |

复制中文的 `tutorial.json` 和 `icons.json` 到新语言目录时，先替换所有中文内容，再在新语言清单中声明这两个文件。模板默认没有图片覆盖，构建时会保留原版图片。

`assets` 示例：

```json
{
  "dist/tutorial/mousekb/1.png": "assets/tutorial/1.png",
  "dist/settings.png": "assets/ui/settings.png"
}
```

图片可以来自编辑器，也可以使用 Python 嵌字。没有声明的图片始终来自原版备份，切换语言时不会残留上一种语言的图片。

## 动态文本与原生文本

`rules.json` 使用 JavaScript / Python 均支持的基本正则，捕获组的替换使用 `$1`、`$2`。支持标志 `i`、`m`。不要使用 Python 专有命名组、内联标志或 Python 专有锚点。

```json
[
  {"pattern": "^Lane ([1-4])$", "replacement": "レーン$1"}
]
```

`native.json` 示例：

```json
{
  "gameplay": {
    "warning1": "这里填写该语言的完整开场说明"
  }
}
```

`preserve` 中的词优先保留原文。简体中文包保留 `AUTOPLAY`、`Autoplay`、`CPU` 和 `RAM`。

## 字体与图片

普通构建只读取语言包内的字体，不需要系统字体或字体制作依赖。新增字符时，安装制作依赖，并提供允许使用的源字体与其许可文件：

```text
python -m pip install -r requirements-authoring.txt
python localize.py font --locale ja-JP --source "NotoSansCJKjp-Regular.otf" --license "OFL.txt"
```

若源字体是 TTC，使用 `--face-index` 指定其中的字体。工具生成两个重命名的子集：运行时子集包含译文所需的非 ASCII 字符，嵌字子集包含教程、图标和基本拉丁字符。字体许可与原版权信息会保留。

如果已声明教程 / 图标描述文件，重新嵌字：

```text
python localize.py render --locale ja-JP --game-dir "游戏位置" --allow-incomplete
```

将 `status` 改为 `ready` 之前，请完成译文、图片和字体覆盖检查。草稿可显式构建用于开发：

```text
python localize.py build --locale ja-JP --game-dir "游戏位置" --allow-incomplete
```

发布成品包：

```text
python localize.py locales validate ja-JP
python localize.py build --locale ja-JP --game-dir "游戏位置"
python localize.py pack --locale ja-JP --game-version 3.0.4 --package-version 1.0.0
python localize.py install --locale ja-JP --game-dir "游戏位置"
```

`build` 用于开发资源检查，`install` 只安装 `packages/` 中的成品包。`pack` 要求源语言状态为 `ready`，读取已完成的素材和运行时模板，不要求用户提供游戏路径。首次发布后，将 `.ndnxlang` 文件及更新后的 `packages/index.json` 一起提交到仓库。后续内容变更递增 `--package-version`，旧版文件不会被不同内容覆盖。新游戏版本单独发布，菜单仅显示与用户游戏版本相符的包。

## 成品格式

`packages/<语言>/<游戏版本>/<包版本>.ndnxlang` 是 ZIP 文件：`manifest.json` 保存格式版本 1、语言、游戏版本、包版本、资源 SHA256 及适配规则；`payload/` 保存预先生成的显示钩子、翻译图片、运行字体和许可。它不包含原版主程序或完整游戏归档，也不需要用户本机有 `locales/`、`src/`、`supported/` 或 `build/`。

`packages/index.json` 记录每种语言 / 游戏版本当前采用的成品文件及 SHA256。安装会校验目录、包内清单、每项资源，以及本地游戏主程序。适配锚点在本机应用到原版；临时 ASAR 在安装后清理。语言包格式与译文源格式分别版本化，日语等语言可以复用相同接口。

## 版本适配

`supported/<游戏版本>.json` 独立保存主程序路径、原文 SHA256 和补丁锚点。语言作者不需要修改这些内容。新的平台构建只有在主程序与已验证版本一致时才会应用补丁。
