import os
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch
import zipfile
from helpers import Fixture, ROOT
from ndnx_locales.archive import Archive, repack
from ndnx_locales.common import ToolError, digest, read_json, save_json
from ndnx_locales.packages import available_packages, load_prepared
from ndnx_locales.wizard import run_wizard, _path
from ndnx_locales.picker import PickerUnavailable


class PreparedPackageAcceptance(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()
        self.addCleanup(self.f.close)

    def test_consumer_installs_switches_and_restores_without_authoring_sources(self):
        before = digest(self.f.archive)
        self.f.make_locale("fr-FR", {"Settings": "Reglages"})
        self.f.publish("fr-FR")
        for folder in ("locales", "src", "supported"):
            shutil.rmtree(self.f.tool / folder)
        self.assertFalse((self.f.tool / "build").exists())
        with patch.object(self.f.project, "build", side_effect=AssertionError("consumer called build")):
            self.f.project.install(self.f.game, "xx")
            installed = digest(self.f.archive)
            self.f.project.install(self.f.game, "xx")
            self.assertEqual(digest(self.f.archive), installed)
            self.f.project.install(self.f.game, "fr-FR")
        self.assertEqual(Archive(self.f.archive).read("dist/settings.png"), b"original-image")
        self.f.project.restore(self.f.game)
        self.assertEqual(digest(self.f.archive), before)
        self.assertFalse((self.f.tool / "build").exists())
        self.assertFalse(list((self.f.tool / "work/install").glob("*/app.asar")))

    def test_package_is_reproducible_and_version_is_immutable(self):
        item = self.f.publish("xx")
        self.assertEqual(item["sha256"], available_packages(self.f.tool)[0]["sha256"])
        save_json(self.f.tool / "locales/xx/ui.json", {"Settings": "Changed"})
        with self.assertRaisesRegex(ToolError, "递增"):
            self.f.publish("xx")
        self.f.publish("xx", "1.0.1")
        self.assertEqual(available_packages(self.f.tool)[0]["package_version"], "1.0.1")
        self.assertEqual(len(available_packages(self.f.tool)), 1)

    def test_drafts_and_unavailable_versions_cannot_be_installed(self):
        before = digest(self.f.archive)
        self.f.make_locale("ja-JP", {}, status="draft")
        with self.assertRaises(ToolError):
            self.f.publish("ja-JP")
        with self.assertRaisesRegex(ToolError, "成品语言包"):
            self.f.project.install(self.f.game, "ja-JP")
        with self.assertRaises(ToolError):
            load_prepared(self.f.tool, "xx", "9.9.9")
        self.assertEqual(digest(self.f.archive), before)

    def test_modified_main_is_refused_without_mutation(self):
        source = Archive(self.f.archive)
        main = load_prepared(self.f.tool, "xx", "3.0.4").recipe["main"]
        changed = self.f.base / "changed.asar"
        repack(source, changed, {main: source.read(main) + b"changed"})
        shutil.copy2(changed, self.f.archive)
        before = digest(self.f.archive)
        with self.assertRaisesRegex(ToolError, "主程序"):
            self.f.project.install(self.f.game, "xx")
        self.assertEqual(digest(self.f.archive), before)

    def test_internal_payload_hash_is_verified_even_if_catalog_hash_matches(self):
        item = available_packages(self.f.tool)[0]
        filename = self.f.tool / "packages" / item["file"]
        with zipfile.ZipFile(filename) as archive:
            files = {n: archive.read(n) for n in archive.namelist()}
        payload = next(n for n in files if n.startswith("payload/"))
        files[payload] += b"damage"
        with zipfile.ZipFile(filename, "w") as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        item["sha256"] = digest(filename)
        save_json(self.f.tool / "packages/index.json", {"schema_version": 1, "packages": [item]})
        before = digest(self.f.archive)
        with self.assertRaisesRegex(ToolError, "资源校验"):
            self.f.project.install(self.f.game, "xx")
        self.assertEqual(digest(self.f.archive), before)


class WizardAcceptance(unittest.TestCase):
    def setUp(self):
        self.f = Fixture()
        self.addCleanup(self.f.close)
        terminal = patch("ndnx_locales.wizard.sys.stdin.isatty", return_value=False)
        terminal.start()
        self.addCleanup(terminal.stop)

    def test_dialog_selection_installs_and_restore_cancel_keeps_current_target(self):
        before = digest(self.f.archive)
        with patch("ndnx_locales.wizard.sys.stdin.isatty", return_value=True), \
             patch("ndnx_locales.wizard.choose_game_directory", side_effect=[str(self.f.game), None]) as chooser, \
             patch("builtins.input", side_effect=["1", "1", "2", "4", "3", "0"]):
            self.assertEqual(run_wizard(self.f.project), 0)
        self.assertEqual(chooser.call_count, 2)
        self.assertIsNotNone(self.f.project.journal(self.f.project.target(self.f.game)))
        self.assertEqual(digest(self.f.archive), before)

    def test_cancel_initial_dialog_exits_without_reading_path_or_changing_game(self):
        before = digest(self.f.archive)
        with patch("ndnx_locales.wizard.sys.stdin.isatty", return_value=True), \
             patch("ndnx_locales.wizard.choose_game_directory", return_value=None), \
             patch("builtins.input", side_effect=AssertionError("cancelled dialog asked for input")):
            self.assertEqual(run_wizard(self.f.project), 0)
        self.assertEqual(digest(self.f.archive), before)
        self.assertIsNone(self.f.project.journal(self.f.project.target(self.f.game)))

    def test_unavailable_dialog_falls_back_to_manual_path(self):
        with patch("ndnx_locales.wizard.sys.stdin.isatty", return_value=True), \
             patch("ndnx_locales.wizard.choose_game_directory", side_effect=PickerUnavailable("Tk 不可用")), \
             patch("builtins.input", side_effect=[str(self.f.game), "0"]):
            self.assertEqual(run_wizard(self.f.project), 0)

    def test_actual_no_argument_entry_installs_and_restores_without_source_or_node(self):
        before = digest(self.f.archive)
        shutil.copy2(ROOT / "localize.py", self.f.tool / "localize.py")
        shutil.copytree(ROOT / "ndnx_locales", self.f.tool / "ndnx_locales", ignore=shutil.ignore_patterns("__pycache__"))
        for folder in ("locales", "src", "supported"):
            shutil.rmtree(self.f.tool / folder)
        for name in ("config.json", "config.local.json"):
            (self.f.tool / name).write_text("invalid JSON", encoding="utf-8")
        result = subprocess.run([sys.executable, str(self.f.tool / "localize.py")],
                                input=f'\n"{self.f.game}"\n1\nwrong\n1\nq\n1\n1\n3\n2\n4\nq\n',
                                env=dict(os.environ, PATH="", PYTHONIOENCODING="ascii", PYTHONUTF8="0"),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("终端引导", result.stdout)
        self.assertIn("请明确输入游戏位置", result.stdout)
        self.assertIn("无效的语言选择", result.stdout)
        self.assertIn("已安装 xx", result.stdout)
        self.assertIn("已还原", result.stdout)
        self.assertNotIn("构建", result.stdout)
        self.assertEqual(digest(self.f.archive), before)
        self.assertFalse((self.f.tool / "build").exists())

    def test_invalid_path_eof_and_cancel_do_not_change_game(self):
        before = digest(self.f.archive)
        for entries in (["not-a-game", "q"], [EOFError], [KeyboardInterrupt]):
            with self.subTest(entries=entries), patch("builtins.input", side_effect=entries):
                code = run_wizard(self.f.project)
                self.assertIn(code, (0, 130))
        self.assertEqual(digest(self.f.archive), before)

    def test_pasted_windows_paths_do_not_lose_backslashes(self):
        self.assertEqual(_path(' "C:\\Steam Library\\NEODITRONIX" '), "C:\\Steam Library\\NEODITRONIX")


if __name__ == "__main__":
    unittest.main()
