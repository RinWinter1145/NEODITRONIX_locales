from pathlib import Path
import hashlib
import json
import shutil
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from ndnx_locales.archive import Archive
from ndnx_locales.common import save_json
from ndnx_locales.project import Project
from ndnx_locales.packages import publish_package

class Fixture:
    def __init__(self,layout="linux"):
        self.temp=tempfile.TemporaryDirectory(prefix="ndnx locales ")
        self.base=Path(self.temp.name)/"中文 日本語 spaces"
        self.tool=self.base/"tool"
        if layout=="macos-app":
            self.game=self.base/"NEODITRONIX.app"
            resources=self.game/"Contents/Resources"
            self.executable=self.game/"Contents/MacOS/NEODITRONIX"
        else:
            self.game=self.base/"game"
            resources=self.game/"resources"
            self.executable=self.game/("NEODITRONIX.exe" if layout=="windows" else "NEODITRONIX")
        resources.mkdir(parents=True);self.executable.parent.mkdir(parents=True,exist_ok=True)
        self.executable.write_bytes(b"test executable placeholder")
        self.archive=resources/"app.asar"
        shutil.copy2(ROOT/"tests/fixtures/minimal.asar",self.archive)
        shutil.copytree(ROOT/"tests/fixtures/minimal.asar.unpacked",Path(str(self.archive)+".unpacked"))
        recipe=json.loads((ROOT/"supported/3.0.4.json").read_text(encoding="utf-8"))
        recipe["main_sha256"]=hashlib.sha256(Archive(self.archive).read(recipe["main"])).hexdigest()
        save_json(self.tool/"supported/3.0.4.json",recipe)
        (self.tool/"src").mkdir();shutil.copy2(ROOT/"src/runtime.js",self.tool/"src/runtime.js")
        save_json(self.tool/"locales/en/manifest.json",{"schema_version":1,"code":"en","name":"English","status":"reference","ui":"ui.json","assets":{}})
        save_json(self.tool/"locales/en/ui.json",{"Settings":"Settings","Play Tutorial":"Play Tutorial"})
        self.make_locale("xx",{"Settings":"XX settings"},override=True)
        self.project=Project(self.tool,log=lambda line:None)
        self.publish("xx")

    def make_locale(self,code,ui,status="ready",override=False):
        folder=self.tool/"locales"/code
        save_json(folder/"ui.json",ui)
        manifest={"schema_version":1,"code":code,"name":code,"status":status,"fallback":"en","ui":"ui.json","assets":{}}
        if override:
            (folder/"image.png").write_bytes(b"translated-image")
            manifest["assets"]={"dist/settings.png":"image.png"}
        save_json(folder/"manifest.json",manifest)
        return folder

    def close(self):self.temp.cleanup()

    def publish(self, code, version="1.0.0"):
        return publish_package(self.tool, code, "3.0.4", version)
