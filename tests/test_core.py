import hashlib
import contextlib
import io
import os
from pathlib import Path
import plistlib
import subprocess
import shutil
import sys
import unittest
from unittest.mock import patch
from helpers import Fixture,ROOT
from ndnx_locales.archive import Archive
from ndnx_locales.common import ToolError,digest,read_json,save_json
from ndnx_locales.languages import load_pack,init_pack,list_packs
from ndnx_locales.platforms import resolve_game,ensure_stopped,check_install_constraints,discover_games
from ndnx_locales.platforms import candidate_steam_roots
from ndnx_locales.patching import patch_bundle
from ndnx_locales.cli import parser
from ndnx_locales.project import Project

class CoreAcceptance(unittest.TestCase):
    def setUp(self):self.fixture=Fixture();self.addCleanup(self.fixture.close);self.p=self.fixture.project

    def test_independent_archive_fixture(self):
        source=Archive(self.fixture.archive)
        self.assertEqual(source.read("alias.txt"),source.read("untouched.txt"))
        self.assertEqual(source.read("native.bin"),b"native-sidecar")
        with self.assertRaises(ToolError):source.read("../outside")

    def test_build_install_restore(self):
        before=digest(self.fixture.archive)
        self.p.build(self.fixture.game,"xx")
        self.p.install(self.fixture.game,"xx")
        self.assertEqual(self.p.status(self.fixture.game)["locale"],"xx")
        self.assertEqual(Archive(self.fixture.archive).read("dist/settings.png"),b"translated-image")
        self.assertEqual(Archive(self.fixture.archive).read("native.bin"),b"native-sidecar")
        self.p.restore(self.fixture.game)
        self.assertEqual(digest(self.fixture.archive),before)

    def test_language_switch_uses_original_not_previous_images(self):
        self.p.install(self.fixture.game,"xx")
        self.fixture.make_locale("fr-FR",{"Settings":"Reglages"})
        self.fixture.publish("fr-FR");self.p.install(self.fixture.game,"fr-FR")
        self.assertEqual(Archive(self.fixture.archive).read("dist/settings.png"),b"original-image")
        runtime=Archive(self.fixture.archive).read("dist/ndnx-l10n/runtime.js").decode("utf-8")
        self.assertIn('"Play Tutorial": "Play Tutorial"',runtime)
        self.assertNotIn('"Settings": "XX settings"',runtime)
        self.p.restore(self.fixture.game)

    def test_damaged_patch_refused_without_mutation(self):
        before=digest(self.fixture.archive)
        package=self.fixture.tool/"packages/xx/3.0.4/1.0.0.ndnxlang"
        with package.open("ab") as stream:stream.write(b"damage")
        with self.assertRaises(ToolError):self.p.install(self.fixture.game,"xx")
        self.assertEqual(digest(self.fixture.archive),before)

    def test_changed_game_not_overwritten_by_restore(self):
        self.p.install(self.fixture.game,"xx")
        with self.fixture.archive.open("ab") as stream:stream.write(b"steam update")
        changed=digest(self.fixture.archive)
        with self.assertRaises(ToolError):self.p.restore(self.fixture.game)
        self.assertEqual(digest(self.fixture.archive),changed)

    def test_failed_language_switch_keeps_recoverable_journal(self):
        original=digest(self.fixture.archive)
        self.p.install(self.fixture.game,"xx")
        self.fixture.make_locale("fr-FR",{"Settings":"Reglages"})
        self.fixture.publish("fr-FR")
        actual_copy=self.p.copy_atomic
        def fail(source,destination,expected,*args):
            if destination==self.fixture.archive:raise PermissionError("simulated Windows file lock")
            return actual_copy(source,destination,expected,*args)
        with patch.object(self.p,"copy_atomic",side_effect=fail):
            with self.assertRaises(PermissionError):self.p.install(self.fixture.game,"fr-FR")
        self.p.restore(self.fixture.game)
        self.assertEqual(digest(self.fixture.archive),original)

    def test_draft_japanese_and_english_fallback(self):
        folder=init_pack(self.fixture.tool,"ja-JP","日本語","jp")
        data=read_json(folder/"ui.json");data["Settings"]="設定";save_json(folder/"ui.json",data)
        with self.assertRaises(ToolError):load_pack(self.fixture.tool,"ja-JP")
        self.p.build(self.fixture.game,"ja-JP",allow_incomplete=True)
        runtime=Archive(self.p.build_dir("ja-JP")/"app.asar").read("dist/ndnx-l10n/runtime.js").decode("utf-8")
        self.assertIn('"Settings": "設定"',runtime)
        self.assertIn('"Play Tutorial": "Play Tutorial"',runtime)
        self.assertNotIn("ja-JP",[p["code"] for p in list_packs(self.fixture.tool)])

    def test_recipe_refuses_unknown_source_and_missing_anchor(self):
        arc=Archive(self.fixture.archive);recipe=self.p.recipe(arc);source=arc.read(recipe["main"])
        with self.assertRaises(ToolError):patch_bundle(source+b"different version",recipe)
        recipe["patches"][0]["find"]="absent anchor"
        with self.assertRaises(ToolError):patch_bundle(source,recipe)

    def test_pack_path_escape_refused(self):
        path=self.fixture.tool/"locales/xx/manifest.json";manifest=read_json(path)
        manifest["assets"]={"dist/settings.png":"../../config.json"};save_json(path,manifest)
        with self.assertRaises(ToolError):load_pack(self.fixture.tool,"xx")

    def test_malformed_manifest_reports_validation_error(self):
        save_json(self.fixture.tool/"locales/xx/manifest.json",[])
        with self.assertRaises(ToolError):load_pack(self.fixture.tool,"xx")

    def test_cli_build_with_no_node_on_path_and_utf8(self):
        environment=dict(os.environ,PATH="",PYTHONIOENCODING="ascii",PYTHONUTF8="0")
        result=subprocess.run([sys.executable,str(ROOT/"localize.py"),"--project-root",str(self.fixture.tool),
                               "build","--game-dir",str(self.fixture.game),"--locale","xx","--json"],
                              env=environment,stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding="utf-8")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('"locale": "xx"',result.stdout)

    def test_config_files_are_not_read_even_if_malformed(self):
        for name in ("config.json","config.local.json"):
            (self.fixture.tool/name).write_text("not valid JSON",encoding="utf-8")
        project=Project(self.fixture.tool,log=lambda line:None)
        project.build(self.fixture.game,"xx")
        result=subprocess.run([sys.executable,str(ROOT/"localize.py"),"--project-root",str(self.fixture.tool),
                               "status","--game-dir",str(self.fixture.game),"--json"],
                              cwd=self.fixture.base,stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding="utf-8")
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn('"game_version": "3.0.4"',result.stdout)

    def test_game_commands_require_explicit_path_without_fallback(self):
        for name in ("config.json","config.local.json"):
            save_json(self.fixture.tool/name,{"game_dir":str(self.fixture.game)})
        with patch("ndnx_locales.platforms.discover_games",return_value=[resolve_game(self.fixture.game)]) as discovery:
            with self.assertRaisesRegex(ToolError,"--game-dir"):self.p.target()
            discovery.assert_not_called()
        for command in ("status","inspect","build","install","restore","render"):
            with self.subTest(command=command),contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:parser().parse_args([command])
                self.assertEqual(caught.exception.code,2)
        self.assertIsNone(parser().parse_args(["verify"]).game_dir)

    def test_artifact_verify_does_not_follow_saved_source_path(self):
        self.p.build(self.fixture.game,"xx")
        path=self.p.build_dir("xx")/"manifest.json"
        manifest=read_json(path);manifest["source_archive"]=str(self.fixture.archive);save_json(path,manifest)
        def guard(path):
            if Path(path).resolve()==self.fixture.archive.resolve():raise AssertionError("read a remembered game path")
            return digest(path)
        with patch("ndnx_locales.project.digest",side_effect=guard):result=self.p.verify("xx")
        self.assertFalse(result["source_compared"])

class PlatformContracts(unittest.TestCase):
    def test_steam_libraryfolders_with_unicode_spaces_and_bom(self):
        fixture=Fixture();self.addCleanup(fixture.close)
        home=fixture.base/"home";environment={"PROGRAMFILES(X86)":str(home/"Program Files (x86)")}
        library=fixture.base/"另一个 Steam Library"
        game=library/"steamapps/common/NEODITRONIX";shutil.copytree(fixture.game,game)
        for platform in ("linux","win32","darwin"):
            for root in candidate_steam_roots(home,platform,environment)[:1]:
                path=root/"steamapps/libraryfolders.vdf";path.parent.mkdir(parents=True,exist_ok=True)
                escaped=str(library).replace("\\","\\\\")
                path.write_text(f'"libraryfolders" {{ "0" {{ "path" "{escaped}" }} }}',encoding="utf-8-sig")
            found=discover_games(home,platform,environment)
            self.assertEqual([p.archive for p in found],[game.resolve()/"resources/app.asar"])

    def test_linux_windows_macos_layouts_and_executable_inputs(self):
        for layout in ("linux","windows","macos-app"):
            with self.subTest(layout=layout):
                fixture=Fixture(layout)
                try:
                    for value in [fixture.game,fixture.archive,fixture.executable]:
                        result=resolve_game(value);self.assertEqual(result.archive,fixture.archive.resolve());self.assertEqual(result.layout,layout)
                    fixture.project.build(fixture.executable,"xx")
                    fixture.project.install(fixture.archive,"xx")
                    fixture.project.restore(fixture.game)
                finally:fixture.close()

    def test_process_detection_uses_cross_platform_executable_path(self):
        fixture=Fixture();self.addCleanup(fixture.close)
        class FakeProcess:info={"pid":98765,"name":"NEODITRONIX","exe":str(fixture.executable)}
        with self.assertRaises(ToolError):ensure_stopped(resolve_game(fixture.game),lambda:[FakeProcess()])

    def test_mac_integrity_configuration_is_preserved(self):
        fixture=Fixture("macos-app");self.addCleanup(fixture.close)
        info=fixture.game/"Contents/Info.plist"
        with info.open("wb") as stream:plistlib.dump({"ElectronAsarIntegrity":{"Resources/app.asar":{"hash":"sample"}}},stream)
        before=info.read_bytes()
        with self.assertRaises(ToolError):check_install_constraints(resolve_game(fixture.game))
        self.assertEqual(info.read_bytes(),before)

if __name__=="__main__":unittest.main()
