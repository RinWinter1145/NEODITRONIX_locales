"""Optional image typesetting and font authoring, using pack-relative fonts."""
from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path
import shutil
from .common import ToolError, read_json, save_json

def make_fonts(pack, source, license_file, face_index=0, log=print):
    try:
        from fontTools import subset
        from fontTools.ttLib import TTFont
    except ImportError as error:
        raise ToolError("制作字体需要 fonttools：python -m pip install -r requirements-authoring.txt") from error
    source, license_file = Path(source).expanduser().resolve(), Path(license_file).expanduser().resolve()
    if not source.is_file() or not license_file.is_file(): raise ToolError("请选择字体源文件和随附的许可文件")
    ui_characters = {ord(c) for c in pack.glyphs()}
    typesetting = "".join(pack.dictionary.values())
    for key in ("tutorial", "icons"):
        if pack.manifest.get(key): typesetting += json.dumps(read_json(pack.file(pack.manifest[key])), ensure_ascii=False)
    typeset_characters = {ord(c) for c in typesetting} | set(range(32,127))
    output = pack.root / "assets/font"
    output.mkdir(parents=True, exist_ok=True)
    family = f"NDNX Locale {pack.code}"
    for filename, wanted, suffix in [("ui-font.otf", ui_characters, "UI"), ("typesetting.otf", typeset_characters, "Typeset")]:
        font = TTFont(source, fontNumber=face_index)
        missing = wanted - set(font.getBestCmap()) - {0xfe0f, 0x2705, 10, 13, 9}
        if missing: raise ToolError("字体源缺少字形：" + "".join(chr(c) for c in sorted(missing)))
        options = subset.Options()
        options.name_IDs = ["*"]
        options.name_languages = ["*"]
        options.name_legacy = True
        options.layout_features = ["*"]
        sub = subset.Subsetter(options=options)
        sub.populate(unicodes=wanted)
        sub.subset(font)
        full_family = family + " " + suffix
        names = {1:full_family, 2:"Regular", 3:full_family+"-0.2", 4:full_family+" Regular",
                 6:"NDNXLocale-"+pack.code+"-"+suffix,16:full_family,17:"Regular"}
        for record in font["name"].names:
            if record.nameID in names: record.string = names[record.nameID].encode(record.getEncoding())
        if "CFF " in font:
            cff=font["CFF "].cff
            cff.fontNames[0]=names[6]
            top=cff.topDictIndex[0]
            top.FamilyName=full_family
            top.FullName=full_family+" Regular"
        path = output / filename
        font.save(path)
        if suffix == "UI":
            save_json(output / "coverage.json", {"font_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
                                                  "codepoints":sorted(font.getBestCmap())})
        log(f"{filename}: {len(wanted)} 个字符，{path.stat().st_size} 字节")
    if license_file!=(output/"OFL.txt").resolve():shutil.copyfile(license_file, output / "OFL.txt")
    (output / "NOTICE.txt").write_text(f"Renamed subsets of {source.name}, face {face_index}.\nOriginal copyright and license notices are retained in the fonts.\nSee OFL.txt for the source font license.\n", encoding="utf-8")
    pack.manifest["font"] = {"file":"assets/font/ui-font.otf", "family":family+" UI", "coverage":"assets/font/coverage.json",
                             "license":"assets/font/OFL.txt", "notice":"assets/font/NOTICE.txt"}
    pack.manifest["typesetting"] = {"file":"assets/font/typesetting.otf", "index":0}
    save_json(pack.root / "manifest.json", pack.manifest)

def render_images(pack, archive, project: Path, log=print):
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageChops
    except ImportError as error:
        raise ToolError("重新嵌字需要 Pillow：python -m pip install -r requirements-authoring.txt") from error
    spec = pack.manifest.get("typesetting")
    if not spec: raise ToolError("该语言包没有嵌字字体；请先使用 font 命令准备字体。")
    font_file = pack.file(spec["file"])
    if not font_file.is_file(): raise ToolError("找不到包内嵌字字体，请先使用 font 命令。")

    def typeset(image, box, lines, size, fill="white", stroke=False, align="center"):
        if not lines or not all(isinstance(line,str) for line in lines) or not any(lines):
            raise ToolError("不能将空的教程译文嵌入图片")
        left, top, right, bottom = box
        while size >= 10:
            font = ImageFont.truetype(str(font_file), size, index=spec.get("index",0))
            if max(font.getlength(line) for line in lines) <= right-left-8 and (size+7)*len(lines) <= bottom-top+5: break
            size -= 1
        if size < 10: raise ToolError(f"译文无法放入文字框：{lines}")
        overlay = Image.new("RGBA", image.size)
        draw = ImageDraw.Draw(overlay)
        line_height = size+7
        y = top+(bottom-top-len(lines)*line_height)/2
        for line in lines:
            x = left+6 if align=="left" else (left+right-font.getlength(line))/2
            draw.text((x+2,y+3),line,font=font,fill=(20,20,20,145),stroke_width=1)
            y += line_height
        image.alpha_composite(overlay.filter(ImageFilter.GaussianBlur(2)))
        draw = ImageDraw.Draw(image)
        y = top+(bottom-top-len(lines)*line_height)/2
        for line in lines:
            x = left+6 if align=="left" else (left+right-font.getlength(line))/2
            draw.text((x,y),line,font=font,fill=fill,stroke_width=1 if stroke else 0,stroke_fill="#593e81" if stroke else None)
            y += line_height

    report = []
    if pack.manifest.get("tutorial"):
        tutorial = read_json(pack.file(pack.manifest["tutorial"]))
        for number,item in tutorial["images"].items():
            if not str(number).isdigit() or not 1 <= int(number) <= 15: raise ToolError("教程图片编号无效")
            import io
            original = Image.open(io.BytesIO(archive.read(f"dist/tutorial/mousekb/{number}.png"))).convert("RGBA")
            image = original.copy()
            mask = Image.new("L",image.size);md = ImageDraw.Draw(mask)
            patch = original.crop(item["sample"])
            def erase(box, transparent=False):
                l,t,r,b = box
                if transparent: image.paste((0,0,0,0),(l,t,r,b))
                else:
                    tile = Image.new("RGBA",(r-l,b-t))
                    for y in range(0,b-t,patch.height):
                        for x in range(0,r-l,patch.width): tile.paste(patch,(x,y))
                    image.paste(tile,(l,t))
                md.rectangle((l,t,r-1,b-1),fill=255)
            for box in item["erase"]: erase(box)
            if "header" in item:
                erase(item["header"],True)
                typeset(image,item["header"],[tutorial["labels"]["header"]],26,align="left")
            for text in item["text"]:
                typeset(image,text["box"],text["lines"],text["size"])
                md.rectangle(text["box"],fill=255)
            for l,t,r,b,n in item.get("lanes",[]):
                erase((l,t,r,b))
                typeset(image,(l,t,r,b),[tutorial["labels"]["lanes"][str(n)]],14,
                        fill=["#ffffff","#9391ff","#ff8dd9","#dfaddc"][n-1],stroke=True)
                md.rectangle((l-3,t-3,r+3,b+3),fill=255)
            channels = ImageChops.difference(original,image).split()
            changed = channels[0]
            for channel in channels[1:]: changed = ImageChops.lighter(changed,channel)
            changed = changed.point(lambda value:255 if value else 0)
            allowed = mask.filter(ImageFilter.MaxFilter(25))
            outside = ImageChops.multiply(changed,ImageChops.invert(allowed))
            if outside.getbbox(): raise ToolError(f"{number}.png 的编辑超出了指定区域")
            output = pack.root / f"assets/tutorial/{number}.png"
            output.parent.mkdir(parents=True,exist_ok=True)
            image.save(output,optimize=True)
            pack.manifest.setdefault("assets",{})[f"dist/tutorial/mousekb/{number}.png"] = str(output.relative_to(pack.root)).replace("\\","/")
            report.append({"image":number,"size":list(image.size),"outside_edit_regions":0,
                           "sha256":hashlib.sha256(output.read_bytes()).hexdigest()})
            log(f"教程 {number}.png：{image.width}×{image.height}")
    if pack.manifest.get("icons"):
        import io
        for name,item in read_json(pack.file(pack.manifest["icons"])).items():
            if name not in {"settings.png","changewallpaper.png"}: raise ToolError("未知的主菜单图标")
            original = Image.open(io.BytesIO(archive.read("dist/"+name))).convert("RGBA")
            image = original.copy();top = item["top"]
            image.paste((0,0,0,0),(0,top,image.width,image.height))
            typeset(image,(0,top,image.width,image.height-4),[item["text"]],item["size"])
            if ImageChops.difference(original.crop((0,0,image.width,top)),image.crop((0,0,image.width,top))).getbbox():
                raise ToolError("图标图形被意外修改")
            output = pack.root / "assets/ui" / name
            output.parent.mkdir(parents=True,exist_ok=True);image.save(output)
            pack.manifest.setdefault("assets",{})["dist/"+name] = str(output.relative_to(pack.root)).replace("\\","/")
    save_json(pack.root / "manifest.json",pack.manifest)
    save_json(project / "work" / pack.code / "tutorial-validation.json",report)
    return report
