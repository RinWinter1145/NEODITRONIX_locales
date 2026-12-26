#!/usr/bin/env python3
"""Package portable source and language assets, excluding local game/user data."""
from pathlib import Path
import sys
import zipfile
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from ndnx_locales import __version__

def main():
    output=ROOT/"release"/f"NEODITRONIX_locales_{__version__}_python.zip"
    output.parent.mkdir(parents=True,exist_ok=True)
    filenames=[ROOT/name for name in ["README.md","localize.py","pyproject.toml","requirements.txt","requirements-authoring.txt",".gitignore"]]
    for folder in ("ndnx_locales","packages","locales","supported","schemas","docs","src","scripts","tests","preview",".github"):
        filenames.extend(p for p in (ROOT/folder).rglob("*") if p.is_file() and "__pycache__" not in p.parts and p.suffix not in {".pyc",".log"})
    with zipfile.ZipFile(output,"w",zipfile.ZIP_DEFLATED) as archive:
        for filename in sorted(filenames):archive.write(filename,Path("NEODITRONIX_locales")/filename.relative_to(ROOT))
    with zipfile.ZipFile(output) as archive:
        assert archive.testzip() is None
        assert not any("node_modules" in n or "config.local.json" in n or "/work/" in n or "/build/" in n or "/backups/" in n for n in archive.namelist())
        assert not any(Path(n).name in {"config.json","config.local.json"} for n in archive.namelist())
        assert "NEODITRONIX_locales/packages/index.json" in archive.namelist()
        assert any(n.endswith(".ndnxlang") for n in archive.namelist())
    print(output)
    print(f"{len(filenames)} files; {output.stat().st_size} bytes; no Node.js or game archive included")
if __name__=="__main__":main()
