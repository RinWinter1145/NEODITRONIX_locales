import json
from .common import atomic_bytes
from .languages import list_packs

def write_gallery(root):
    packs=[{"code":p["code"],"name":p["name"],"assets":p.get("assets",{})} for p in list_packs(root)]
    template=(root/"src/gallery.html").read_text(encoding="utf-8")
    content=template.replace("__PACKS__",json.dumps(packs,ensure_ascii=False).replace("<","\\u003c"))
    atomic_bytes(root/"preview/index.html",content.encode("utf-8"))
