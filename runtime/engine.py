"""Local document processor for ОПУ Конвектор. Only pipes carry session data."""
import base64
import archives
import tiffio
import contextlib
import io
import math
import os
from pathlib import Path
import sys
import tempfile
import zlib
from dataclasses import dataclass, replace, field
from functools import lru_cache

from PIL import Image, ImageCms, ImageOps, TiffImagePlugin, ImageChops, ImageDraw
import pypdfium2 as pdfium
from pypdf import PdfReader, PdfWriter, Transformation
from pypdf.generic import (ArrayObject, DictionaryObject, NumberObject,
                            NameObject as Name, StreamObject, RectangleObject, TextStringObject)

ROOT = Path(__file__).parent
PROFILE = {"RGB": (ROOT / "sRGB.icc").read_bytes(),
           "CMYK": (ROOT / "FOGRA39L_coated.icc").read_bytes()}
POINTS = 72 / 25.4
MAX_PIXELS = 40_000_000
IMAGE_TYPES = ["JPEG", "PNG", "BMP", "GIF", "TIFF", "WEBP", "ICO", "PSD", "AVIF", "JPEG2000", "PPM", "PCX", "QOI", "DDS", "ICNS", "TGA"]


def unpack(text):
    return base64.b64decode(text).decode("utf8")


def pack(data):
    if isinstance(data, str):
        data = data.encode("utf8")
    return base64.b64encode(data).decode("ascii")


def is_pdf(path):
    with open(path, "rb") as stream:
        header = stream.read(1024)
    image = header.startswith((b"\xff\xd8", b"\x89PNG", b"II", b"MM", b"GIF", b"BM", b"RIFF"))
    return not image and b"%PDF-" in header


def color_name(im):
    if im.mode == "CMYK":
        return "CMYK"
    if im.mode in ("1", "L", "LA", "I", "F") or im.mode.startswith("I;"):
        return "Gray"
    return "RGB"


@lru_cache(maxsize=12)
def _pdf_units(path, size, stamp):
    # PDFium returns coordinates, ignoring the page's physical unit. Read
    # just the page dictionaries once, including for mixed-size documents.
    # Never keep a file handle or a reader with its source streams in cache.
    try:
        with path.open('rb') as stream:
            doc = PdfReader(stream)
            return tuple(float(page.user_unit) for page in doc.pages)
    except Exception:
        # Some imperfect files are readable only by PDFium. Preserve the
        # existing import path for those files.
        return ()


def pdf_unit(path, index):
    stat = path.stat()
    units = _pdf_units(path, stat.st_size, stat.st_mtime_ns)
    unit = units[index] if index < len(units) else 1.
    if not 0 < unit <= 75000:
        raise ValueError(f'Некорректный масштаб PDF на странице {index+1}.')
    return unit


def info(path):
    size = path.stat().st_size
    if is_pdf(path):
        with pdfium.PdfDocument(path) as doc:
            if len(doc) < 1:
                raise ValueError("В PDF нет страниц.")
            width, height = doc.get_page_size(0)
            unit = pdf_unit(path,0)
            return "PDF", size, len(doc), f"{width*unit/POINTS:.1f} × {height*unit/POINTS:.1f} мм", "—"
    if tiffio.matches(path):
        page=tiffio.describe(path)
        return 'TIFF',size,page.count,f"{page.width} × {page.height} px",page.model
    with Image.open(path, formats=IMAGE_TYPES) as image:
        width, height = image.size
        if image.format != "TIFF" and image.getexif().get(274, 1) >= 5:
            width, height = height, width
        count = image.n_frames if image.format == "TIFF" else 1
        return image.format, size, count, f"{width} × {height} px", color_name(image)


@dataclass
class Source:
    path: Path
    pages: list
    pdf: bool
    key: str = "0"
    rotations: dict = field(default_factory=dict)

    settings: object = None
    original_name: str = ''

    @property
    def name(self):
        return self.original_name or self.path.name

    @property
    def stem(self):
        return Path(self.name).stem

    def angle(self, index):
        return self.rotations.get(index, 0)

    @classmethod
    def parse(cls, line):
        line, _, params = line.partition("|")
        encoded, kind, pages, *extra = line.split(":")
        indices = [int(n) for n in pages.split(",")]
        key, angles = extra[:2] if extra else ("0", "")
        # Imported artwork uses an intermediate PDF or TIFF, but the operator
        # only sees the original basename in proofs, warnings and job reports.
        name = Path(unpack(extra[2])).name if len(extra)>2 else ""
        rotations = dict(zip(indices, map(int, angles.split(",")))) if angles else {}
        return cls(Path(unpack(encoded)), indices, kind == "PDF", key, rotations, Options.parse(params) if params else None, name)


@dataclass
class Options:
    fmt: str
    color: str
    width: float
    height: float
    fit: str
    quality: int
    trim: bool = False
    cut: bool = False
    plus: bool = False
    cfg: dict = field(default_factory=dict)

    @classmethod
    def parse(cls, line):
        line, *data = line.split(";")
        cfg = dict(pair.split("=", 1) for pair in data if pair)
        fmt, color, w, h, fit, quality, *extras = line.split(",")
        if fmt == "PNG":
            color = "RGB"
        return cls(fmt, color, float(w), float(h), fit, int(quality), *(n == "1" for n in extras), cfg=cfg)

    def paper(self, width, height):
        return (self.width, self.height) if self.width else (width, height)

    def geometry(self, width, height):
        w, h = self.paper(width, height)
        if self.fit == "stretch":
            return w, h, w, h
        factor = {"fit": min(w/width, h/height), "fill": max(w/width, h/height),
                  "actual": 1.0}[self.fit]
        return w, h, width*factor, height*factor


def measure(im):
    dpi = im.info.get("dpi", (96, 96))
    x, y = [float(v) if 5 <= float(v) <= 12000 else 96 for v in dpi[:2]]
    return im.width * 25.4 / x, im.height * 25.4 / y


@lru_cache(maxsize=6)
def transform(source, mode, target):
    return ImageCms.buildTransformFromOpenProfiles(
        ImageCms.ImageCmsProfile(io.BytesIO(source)),
        ImageCms.ImageCmsProfile(io.BytesIO(PROFILE[target])), mode, target,
        renderingIntent=ImageCms.Intent.RELATIVE_COLORIMETRIC,
        flags=ImageCms.Flags.BLACKPOINTCOMPENSATION)


def convert(im, target):
    profile = im.info.get("icc_profile")
    if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
        rgba = im.convert("RGBA")
        im = Image.new("RGB", rgba.size, "white")
        im.paste(rgba, mask=rgba.getchannel("A"))
    elif im.mode not in ("CMYK", "RGB", "L", "LAB"):
        im = im.convert("RGB")
    if not profile and im.mode == "L":
        im = im.convert("RGB")
    source = profile or PROFILE.get(im.mode)
    if source and source == PROFILE[target] and im.mode == target:
        return im
    if source:
        try:
            return ImageCms.applyTransform(im, transform(source, im.mode, target))
        except (ImageCms.PyCMSError, OSError, ValueError):
            if im.mode in PROFILE:
                return ImageCms.applyTransform(im, transform(PROFILE[im.mode], im.mode, target))
    return convert(im.convert("RGB"), target) if im.mode != "RGB" else im


def pixel_size(w, h, density):
    density = min(density, math.sqrt(MAX_PIXELS/(w*h)), 32000/max(w, h))
    return max(1, round(w*density)), max(1, round(h*density))


def compose(image, physical, opt, preview=False):
    """Use the same centered placement and clipping for preview and export."""
    w, h, dw, dh = opt.geometry(*physical)
    density = min(image.width / dw, image.height / dh)
    if preview:
        density = 1050 / max(w, h)
    elif opt.width:
        density = max(density, 150 / 25.4)
        density = min(density, 300 / 25.4)
    if opt.quality in (75, 50):
        density = min(density, (180 if opt.quality == 75 else 100)/25.4)
    width, height = pixel_size(w, h, density)
    target = opt.color if opt.color != "auto" else ("CMYK" if image.mode == "CMYK" else "RGB")
    # Crop in source coordinates first to avoid allocating oversized off-page pixels.
    fx, fy = min(w/dw, 1), min(h/dh, 1)
    crop_w, crop_h = max(1, round(image.width*fx)), max(1, round(image.height*fy))
    x, y = (image.width-crop_w)//2, (image.height-crop_h)//2
    if fx < 1 or fy < 1:
        image = image.crop((x, y, x+crop_w, y+crop_h))
    rw = min(width, max(1, round(dw * width/w)))
    rh = min(height, max(1, round(dh * height/h)))
    if image.size != (rw, rh):
        image = image.resize((rw, rh), Image.Resampling.LANCZOS)
    image = convert(image, target)
    if rw != width or rh != height:
        page = Image.new(target, (width, height), (0,0,0,0) if target == "CMYK" else "white")
        page.paste(image, ((width-rw)//2, (height-rh)//2))
        image = page
    image.info = {"icc_profile": PROFILE[target], "dpi": (width*25.4/w, height*25.4/h)}
    return image, w, h


def bounds(im):
    """Retain the bounding box of all non-white pixels, including detached marks."""
    if im.mode == "CMYK":
        c, m, y, k = im.split()
        mask = ImageChops.lighter(ImageChops.lighter(c, m), ImageChops.lighter(y, k))
        mask = mask.point([0]*5 + [255]*251)
    else:
        if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:
            rgba = im.convert("RGBA")
            im = Image.new("RGB", rgba.size, "white")
            im.paste(rgba, mask=rgba.getchannel("A"))
        r, g, b = im.convert("RGB").split()
        mask = ImageChops.darker(ImageChops.darker(r, g), b).point([255]*250 + [0]*6)
    return mask.getbbox() or (0, 0, im.width, im.height)


def pdf_box(page):
    # Shared normalized crop so that vector output and preview keep the same marks.
    w, h = page.get_size()
    bitmap = page.render(scale=min(3, 2400 / max(w, h)), draw_annots=True)
    try:
        im = bitmap.to_pil()
        a, b, c, d = bounds(im)
        return a/im.width, b/im.height, c/im.width, d/im.height
    finally:
        bitmap.close()


def dashed(im, w, h, plus, preview):
    pen = ImageDraw.Draw(im)
    black = (0, 0, 0, 255) if im.mode == "CMYK" else (0, 0, 0)
    px = min(im.width/w, im.height/h)
    inset = max(1 if preview else 0, round(px * (2 if plus else .4)))
    stroke = max(2 if preview else 1, round(px * .2))
    dash = max(7 if preview else 1, round(px*2))
    gap = max(4 if preview else 1, round(px*1.5))
    right, bottom = im.width-inset-1, im.height-inset-1
    for x in range(inset, right, gap+dash):
        for y in (inset, bottom):
            pen.line((x,y,min(right,x+dash-1),y),fill=black,width=stroke)
    for y in range(inset, bottom, gap+dash):
        for x in (inset, right):
            pen.line((x,y,x,min(bottom,y+dash-1)),fill=black,width=stroke)


def render(source, index, opt, preview=False):
    if source.pdf:
        with pdfium.PdfDocument(source.path) as doc:
            page = doc[index]
            angle = source.angle(index)
            pw, ph = page.get_size()
            if angle % 180:
                pw, ph = ph, pw
            a,b,c,d = pdf_box(page) if opt.trim else (0,0,1,1)
            unit = pdf_unit(source.path,index)
            physical = pw*(c-a)*unit/POINTS, ph*(d-b)*unit/POINTS
            w, h, dw, dh = opt.geometry(*physical)
            scale = (1050/max(w,h) if preview else 300/25.4) * max(dw/(pw*(c-a)), dh/(ph*(d-b)))
            scale = min(scale, math.sqrt(MAX_PIXELS/(pw*ph)), 32000/max(pw,ph))
            bitmap = page.render(scale=scale, rotation=angle, draw_annots=True)
            im = bitmap.to_pil().convert("RGB")
            bitmap.close()
            page.close()
            if opt.trim:
                l, t = int(a*im.width), int(b*im.height)
                im = im.crop((l, t, max(l+1,round(c*im.width)), max(t+1,round(d*im.height))))
            result, w, h = compose(im, physical, opt, preview)
    elif tiffio.matches(source.path):
        meta=tiffio.describe(source.path,index)
        angle=source.angle(index)
        original=meta.mm[::-1] if angle%180 else meta.mm
        w,h,dw,dh=opt.geometry(*original)
        limit=min(8000,math.ceil(1350*max(dw,dh)/max(w,h))) if preview else 32000
        image,physical=tiffio.read(source.path,index,limit,12000000 if preview else MAX_PIXELS)
        with image:
            if opt.trim:
                image=image.crop(bounds(image))
                physical=measure(image)
            if angle:
                image=image.rotate(-angle,expand=True)
                if angle%180: physical=physical[::-1]
            result,w,h=compose(image,physical,opt,preview)
            # Some conversions reuse the decoded input without copying it.
            if result is image: result=result.copy()
    else:
        with Image.open(source.path, formats=IMAGE_TYPES) as image:
            image.seek(index)
            # JPEG supports downsampling at decode time. Preserve original millimetres.
            original_mm=None
            if preview and image.format=='JPEG' and not opt.trim and max(image.size)>2100:
                original_mm=measure(image)
                if image.getexif().get(274,1)>=5: original_mm=original_mm[::-1]
                aw,ah,dx,dy=opt.geometry(*original_mm)
                span=1050*max(dx,dy)/max(aw,ah)
                ratio=min(1.,span/max(image.size))
                image.draft(None,tuple(max(1,math.ceil(dim*ratio)) for dim in image.size))
            image.load()
            if image.format != "TIFF":
                ImageOps.exif_transpose(image, in_place=True)
            if opt.trim:
                image = image.crop(bounds(image))
            physical = original_mm or measure(image)
            angle = source.angle(index)
            if angle:
                image = image.rotate(-angle, expand=True)
                if angle % 180:
                    physical = physical[::-1]
            result, w, h = compose(image, physical, opt, preview)
    if opt.cut and (preview or opt.fmt != "PDF"):
        dashed(result, w, h, opt.plus, preview)
    return result, w, h


def preview(source, opt):
    image, w, h = render(source, source.pages[0], opt, True)
    image = convert(image, "RGB")
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=94, icc_profile=PROFILE["RGB"])
    return pack(out.getvalue()), f"{w:.2f}", f"{h:.2f}"


def pdf_stream(writer, data, **props):
    obj = StreamObject()
    obj.set_data(data)
    for key, value in props.items():
        obj[Name("/"+key)] = value
    return writer._add_object(obj)


def output_page(writer, w, h, form):
    # A page may be at most 14,400 units per side. Forms are placed inside a
    # parent sheet, whose own UserUnit must be the only scale applied there.
    unit = 1 if form else max(1, math.ceil(max(w,h) / 5080))
    scale = POINTS / unit
    page = writer.add_blank_page(width=w*scale, height=h*scale)
    if unit > 1:
        writer.pdf_header = '%PDF-1.7'
        page[Name('/UserUnit')] = NumberObject(unit)
    return page, scale


def add_image(writer, profiles, im, w, h, quality, form=False):
    page, scale = output_page(writer, w, h, form)
    if im.mode not in profiles:
        profiles[im.mode] = pdf_stream(writer, PROFILE[im.mode], N=NumberObject(len(im.getbands())))
    space = ArrayObject([Name("/ICCBased"), profiles[im.mode]])
    extra = {}
    if quality:
        stream = io.BytesIO()
        im.save(stream, "JPEG", quality=quality, subsampling=0 if quality >= 90 else 2)
        data, codec = stream.getvalue(), "/DCTDecode"
        if im.mode == "CMYK":
            extra["Decode"] = ArrayObject([NumberObject(x) for x in [1, 0]*4])
    else:
        data, codec = zlib.compress(im.tobytes(), 5), "/FlateDecode"
    ref = pdf_stream(writer, data, Type=Name("/XObject"), Subtype=Name("/Image"),
                     Width=NumberObject(im.width), Height=NumberObject(im.height),
                     ColorSpace=space, BitsPerComponent=NumberObject(8), Filter=Name(codec), **extra)
    page[Name("/Resources")] = DictionaryObject({Name("/XObject"): DictionaryObject({Name("/Image1"): ref})})
    command = f"q {w*scale:.6f} 0 0 {h*scale:.6f} 0 0 cm /Image1 Do Q\n"
    page[Name("/Contents")] = pdf_stream(writer, command.encode("ascii"))


def add_original(writer, page, opt, crop=None, form=False):
    if page.rotation and (opt.width or crop is not None):
        owner = PdfWriter()
        page = owner.add_page(page)
    if crop is not None:
        if page.rotation:
            page.transfer_rotation_to_content()
        r = page.cropbox
        a,b,c,d = crop
        x,y,w,h = map(float, (r.left, r.bottom, r.width, r.height))
        rect = RectangleObject((x+a*w, y+(1-d)*h, x+c*w, y+(1-b)*h))
        page.mediabox = page.cropbox = page.trimbox = page.bleedbox = page.artbox = rect
    if not opt.width:
        writer.add_page(page)
        return
    if page.rotation:
        page.transfer_rotation_to_content()
    rect = page.cropbox
    unit = page.user_unit
    width, height = float(rect.width)*unit/POINTS, float(rect.height)*unit/POINTS
    w, h, dw, dh = opt.geometry(width, height)
    output, scale = output_page(writer, w, h, form)
    unit *= scale / POINTS
    matrix = (Transformation().translate(-float(rect.left), -float(rect.bottom))
              .scale(dw / width * unit, dh / height * unit).translate((w-dw)*scale/2, (h-dh)*scale/2))
    output.merge_transformed_page(page, matrix)


def cut_layer(writer, plus):
    """One printable optional-content group for all the cut lines."""
    if writer.pdf_header < "%PDF-1.5":
        writer.pdf_header = "%PDF-1.5"
    layer = writer._add_object(DictionaryObject({
        Name("/Type"): Name("/OCG"), Name("/Name"): TextStringObject("Линия реза"),
        Name("/Usage"): DictionaryObject({Name("/Print"): DictionaryObject({
            Name("/PrintState"): Name("/ON")})})}))
    writer.root_object[Name("/OCProperties")] = DictionaryObject({
        Name("/OCGs"): ArrayObject([layer]),
        Name("/D"): DictionaryObject({Name("/ON"): ArrayObject([layer]),
                                       Name("/Order"): ArrayObject([layer])})})
    for page in writer.pages:
        resources = DictionaryObject(page.get("/Resources", DictionaryObject()).get_object())
        props = DictionaryObject(resources.get("/Properties", DictionaryObject()).get_object())
        tag = "/OPUCut"
        while tag in props:
            tag += "X"
        props[Name(tag)] = layer
        resources[Name("/Properties")] = props
        page[Name("/Resources")] = resources
        unit = POINTS/float(page.user_unit)
        rect = page.cropbox
        w, h = float(rect.width), float(rect.height)
        gap = min((2 if plus else .4)*unit, min(w,h)/4)
        x, y = float(rect.left)+gap, float(rect.bottom)+gap
        tail = (f"\nQ\n/OC {tag} BDC\nq 0 0 0 1 K {unit*.2:.5f} w "
                f"[{unit*2:.5f} {unit*1.5:.5f}] 0 d "
                f"{x:.5f} {y:.5f} {w-2*gap:.5f} {h-2*gap:.5f} re S Q\nEMC\n")
        original = page.get("/Contents")
        parts = ArrayObject([pdf_stream(writer, b"q\n")])
        if original:
            plain = original.get_object()
            parts.extend(plain if isinstance(plain, ArrayObject) else [original])
        parts.append(pdf_stream(writer, tail.encode("ascii")))
        page[Name("/Contents")] = parts


# Cancellation is cooperative. Check before committing staged files.
_active = False
_done = 0
_total = 0
def checkpoint(src=None, finished=False):
    global _done
    if not _active:
        return
    if (ROOT / 'cancel.job').exists():
        raise InterruptedError("Операция отменена")
    if src is not None:
        _done += int(finished)
        print("progress", pack(src.name), _done, _total, sep="\t", flush=True)


def save_pdf(sources, opt, destination):
    if opt.cfg:
        return production.output_pdf(sources, opt, destination)
    writer = PdfWriter()
    profiles = {}
    with contextlib.ExitStack() as stack:
        for source in sources:
            if source.pdf and opt.color == "auto" and not opt.quality:
                original = PdfReader(stack.enter_context(source.path.open("rb")))
                doc = stack.enter_context(pdfium.PdfDocument(source.path)) if opt.trim else None
                for n in source.pages:
                    checkpoint(source)
                    crop = None
                    if opt.trim:
                        page = doc[n]
                        crop = pdf_box(page)
                        page.close()
                    page = original.pages[n]
                    page.rotate(source.angle(n))
                    add_original(writer, page, opt, crop)
                    checkpoint(source,True)
            else:
                for n in source.pages:
                    checkpoint(source)
                    if fullres.eligible(source,opt):
                        fullres.add(writer,profiles,source,n,opt)
                        continue
                    im, w, h = render(source, n, opt)
                    add_image(writer, profiles, im, w, h, opt.quality)
                    im.close()
                    checkpoint(source,True)
        if opt.cut:
            cut_layer(writer, opt.plus)
        with open(destination, "wb") as file:
            fullres.write(writer,file)


class TiffWriter(TiffImagePlugin.AppendingTiffWriter):
    # IOBase can close the writer again after Pillow has closed its file.
    def close(self):
        if not self.f.closed:
            super().close()


def bitmap_frame(src, n, opt):
    if opt.cfg:
        return production.bitmap(src, n, opt)
    return render(src, n, opt)


def save_bitmap(sources, opt, destination):
    import bitmapexport
    if bitmapexport.save(sources,opt,destination): return
    if opt.fmt == "TIFF":
        with TiffWriter(str(destination), new=True) as tif:
            for src in sources:
                for n in src.pages:
                    checkpoint(src)
                    local=src.settings or opt
                    im, _, _ = bitmap_frame(src, n, local)
                    compression = "tiff_adobe_deflate" if not local.quality else "jpeg"
                    params = {"quality": local.quality} if local.quality else {}
                    im.save(tif, "TIFF", compression=compression,
                            dpi=im.info["dpi"], icc_profile=PROFILE[im.mode], **params)
                    tif.newFrame()
                    checkpoint(src,True)
                    im.close()
        return
    src = sources[0]
    checkpoint(src)
    im, _, _ = bitmap_frame(src, src.pages[0], opt)
    args = {"quality": opt.quality or 95} if opt.fmt == "JPEG" else {"compress_level": 7}
    im.save(destination, opt.fmt, dpi=im.info["dpi"], icc_profile=PROFILE[im.mode], **args)
    checkpoint(src,True)


def result_name(stem, opt, part=None, wide_suffix=""):
    if opt.cfg.get("mode") in ("digital", "grid"):
        return stem + "_готовый" + (f"_{part}" if part is not None else "")
    return stem + wide_suffix


def jobs(sources, opt, mode):
    if mode == "merge":
        name = result_name(sources[0].stem, opt) if opt.cfg.get("mode") in ("digital", "grid") else "Документ"
        yield name, sources
    else:
        for src in sources:
            local = src.settings or opt
            if mode == "split" or local.fmt in ("JPEG", "PNG"):
                for index, page in enumerate(src.pages, 1):
                    suffix = f"_{page+1:03}" if len(src.pages)>1 or mode=="split" else ""
                    part = index if len(src.pages)>1 else None
                    yield result_name(src.stem, local, part, suffix), [replace(src, pages=[page])]
            else:
                yield result_name(src.stem, local), [src]


def auto_maps(group,opt):
    if opt.cfg.get('press') or not any((s.settings or opt).cfg.get('tiles')=='1' for s in group):
        return
    offset=0
    for src in group:
        local=src.settings or opt
        cfg=local.cfg
        if cfg.get('mode')=='wide' and cfg.get('tiles')=='1' and local.fmt=='PDF':
            total=sum(1 for n in src.pages for _ in production.tile_rects(*production.piece(src,n,local).size,cfg))
            if total>len(src.pages) and float(cfg['overlap'])>0:
                yield src,local,offset
            offset+=total
        else:
            offset+=len(src.pages)


def export(sources, opt, mode, dest, folder, report=False, retry=None):
    plan = list(jobs(sources, opt, mode))
    # A retry keeps the original job sequence, including page numbers and prefixes.
    # Names are unsuitable identifiers: several inputs may share the same stem.
    if retry is not None:
        if not report or not retry or min(retry)<0 or max(retry)>=len(plan):
            raise ValueError('Недействительный список повторной обработки.')
        global _total
        _total=sum(len(s.pages) for j in retry for s in plan[j][1])
    if mode == "split":
        opt = Options("PDF", "auto", 0, 0, "fit", 0)
    root = dest if folder else dest.parent
    if not plan or (not folder and len(plan)!=1):
        raise ValueError("Выберите папку для сохранения нескольких файлов.")
    reserved = set()
    with tempfile.TemporaryDirectory(dir=root, prefix=".opu-") as staging:
        tasks = []
        def reserve(name,ext,sidecar=False):
            target = root/(name+"."+ext) if folder or sidecar else dest
            if folder or sidecar:
                suffix = 2
                while str(target).casefold() in reserved or target.exists():
                    target = root/f"{name} ({suffix}).{ext}"
                    suffix += 1
            if target.exists() and any(target.samefile(src.path) for src in sources):
                raise ValueError("Задайте другое имя для результата.")
            reserved.add(str(target).casefold())
            tmp = Path(staging)/f"{len(tasks)}.{ext}"
            tasks.append((tmp,target))
            return tmp
        failed, retry_ids, written, batches = [], [], [], []
        def failure(index, label, error):
            reason = ' '.join(str(error).splitlines()) or type(error).__name__
            failed.append(label+' — '+reason)
            retry_ids.append(str(index))

        for job_index,(name,group) in enumerate(plan):
            if retry is not None and job_index not in retry:
                continue
            first = len(tasks)
            source=group[0]
            caption=source.name+'  ·  стр. '+','.join(str(v+1) for v in source.pages)
            label=caption if report else name
            try:
                # Merge consumes global roll positions. Each artwork keeps its own settings.
                local=opt if mode=="merge" else (group[0].settings or opt)
                ext={"PDF":"pdf","TIFF":"tiff","JPEG":"jpg","PNG":"png"}[local.fmt]
                # Stage maps first so an existing user-selected PDF is only replaced
                # after every sidecar has been committed successfully.
                for art,setting,offset in auto_maps(group,local):
                    import studio
                    base=name if folder else dest.stem
                    if len(group)>1:base+='_'+art.stem
                    tmp=reserve(base+'_карта_сборки','pdf',True)
                    studio.assembly(tmp,setting,art,art.name,offset,True)
                if (mode=="batch" and local.cfg.get("tiles")=="1" and local.cfg.get("separate")=="1"):
                    if not folder:
                        raise ValueError("Выберите папку для сохранения частей.")
                    sheets,_,_=production.plan(group,local)
                    for k,part in enumerate(sheets):
                        checkpoint(group[0])
                        tmp=reserve(f"{name}_часть_{k+1:03}","pdf")
                        with tmp.open("wb") as stream:
                            production.document([part],local,stream,track=False)
                        if k+1==len(sheets) or sheets[k+1].pieces[0].key != part.pieces[0].key:
                            checkpoint(group[0],True)
                    continue
                tmp=reserve(name,ext)
                if local.fmt == "PDF":
                    save_pdf(group, local, tmp)
                else:
                    save_bitmap(group, local, tmp)
            except InterruptedError:
                raise
            except Exception as error:
                if not folder or mode not in ('batch','split'):
                    raise
                for tmp,target in tasks[first:]:
                    tmp.unlink(missing_ok=True)
                    reserved.discard(str(target).casefold())
                del tasks[first:]
                failure(job_index, label, error)
            finally:
                if len(tasks)>first:
                    batches.append((job_index, label, tasks[first:]))
        checkpoint()
        count = 0
        # A banner's pieces form one retry unit. If the destination changed
        # during rendering, roll back only this unit and keep completed jobs.
        for job_index, label, outputs in batches:
            moved = []
            try:
                for tmp, target in outputs:
                    if (folder or target!=dest) and target.exists():
                        raise FileExistsError(f'Файл уже существует: {target.name}')
                    if folder or target!=dest:
                        tmp.rename(target)
                    else:
                        tmp.replace(target)
                    moved.append(target)
            except OSError as error:
                for path in moved:
                    path.unlink(missing_ok=True)
                if not folder or mode not in ('batch','split'):
                    raise
                failure(job_index, label, error)
            else:
                count += len(moved)
                if report:
                    written.extend(label+'   →   '+target.name for target in moved)
    if report:
        return [str(count), "\n".join(failed), "\n".join(written), ','.join(retry_ids)]
    return [str(count), "\n".join(failed)] if failed else [str(count)]


def archive(source, opt, separate, dest):
    if not source.pdf or not source.pages:
        raise ValueError("Выберите страницы PDF.")
    if dest.exists() and dest.samefile(source.path):
        raise ValueError("Задайте другое имя для результата.")
    opt = replace(opt, fmt="PDF")
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".opu-") as stage:
        root = Path(stage)
        output = root / "output.rar"
        files = []
        prefix = source.stem[:90].rstrip(" .") or "Документ"
        if separate:
            for index, n in enumerate(source.pages, 1):
                part = index if len(source.pages)>1 else None
                name = result_name(prefix, opt, part, f"_{n+1:03}")
                path = root / f"{name}.pdf"
                save_pdf([replace(source, pages=[n])], opt, path)
                files.append(path)
        else:
            path = root / f"{result_name(prefix, opt)}.pdf"
            save_pdf([source], opt, path)
            files.append(path)
        for art,setting,offset in auto_maps([source],opt):
            import studio
            diagram=root/(prefix+'_карта_сборки.pdf')
            studio.assembly(diagram,setting,art,art.name,offset,True)
            files.append(diagram)
        checkpoint()
        method = archives.create(files, output)
        checkpoint()
        output.replace(dest)
        return [len(files), method]


@lru_cache(maxsize=6)
def cached_preview(fields, stamps):
    # No disk cache. Include file identity so replacing a source refreshes the preview.
    return production.report('preview',[Source.parse(item) for item in fields[2:]],Options.parse(fields[1]))


def import_one(path,member=True):
    import officeimport, vectorimport
    with path.open('rb') as f:header=f.read(4096)
    if header[4:8]==b'ftyp':
        import photoimport
        kind=photoimport.detect(path,header)
        if kind:
            return photoimport.render(path,kind,info,member)
    kind=vectorimport.detect(path,header)
    if kind:
        return vectorimport.render(path,kind,info,member)
    kind=officeimport.detect(path,header[:16])
    if kind:
        return officeimport.render(path,kind,info,member)
    if not member:
        if header.startswith((b"PK\x03\x04", b"PK\x05\x06", b"7z\xbc\xaf\x27\x1c")):
            return archives.import_packed(path,import_one,header.startswith(b"7z"))
        if header.startswith(archives.SIGNATURE):
            return archives.read(path,import_one)
    return [str(path), *info(path)]


def retry_members(path, members):
    """Retry only previously failed slots, never an unrelated replacement file."""
    requested = set(members)
    if not requested or not all(item.partition('|')[0].isdecimal() and item.partition('|')[2] for item in requested):
        raise ValueError('Проверьте список файлов архива.')
    with path.open('rb') as stream:
        header = stream.read(16)
    if header.startswith(archives.SIGNATURE):
        return archives.read(path, import_one, requested)
    if header.startswith((b"PK\x03\x04", b"PK\x05\x06", b"7z\xbc\xaf\x27\x1c")):
        import officeimport
        if not officeimport.detect(path, header):
            return archives.import_packed(path, import_one, header.startswith(b'7z'), requested)
    raise ValueError('Формат изменился. Откройте архив заново.')


def handle(fields):
    global _active, _done, _total
    action = fields[0]
    _active = action in ('export','archive','check','check-folder','estimate')
    _done = 0
    if _active:
        pos={'archive':4,'export':5}.get(action,2)
        _total=sum(len(Source.parse(line).pages) for line in fields[pos:])
    if action == "info":
        if (ROOT / 'cancel.job').exists(): raise InterruptedError('Операция отменена')
        path = Path(unpack(fields[1]))
        if len(fields)>2:
            return retry_members(path,[unpack(m) for m in fields[2:]])
        return import_one(path,False)
    if action=='ink':
        import ink
        return ink.handle(fields)
    if action=='studio':
        import studio
        _active=True
        _total=0
        return studio.handle(fields)
    options = Options.parse(fields[1])
    if action=='preview' and options.cfg and len(fields)<80 and sum(map(len,fields))<120000:
        stamps=[]
        for item in fields[2:]:
            meta=Path(unpack(item.split(':',1)[0])).stat()
            stamps.append((meta.st_mtime_ns,meta.st_size))
        return cached_preview(tuple(fields),tuple(stamps))
    if action=='division':
        return production.tile_targets(float(fields[2]),float(fields[3]),options.cfg)
    if action=='measure':
        src=Source.parse(fields[2])
        n=src.pages[0]
        size=production.inspect_page(src.path,src.path.stat().st_mtime_ns,src.pdf,n)[:2]
        return size
    if action in ("preview", "check", "check-folder","detail","estimate") and options.cfg:
        return production.report(action, [Source.parse(item) for item in fields[2:]], options)
    if action == "archive":
        return archive(Source.parse(fields[4]), options, fields[2]=="split", Path(unpack(fields[3])))
    if action == "preview":
        return preview(Source.parse(fields[2]), options)
    target,_,indices=fields[4].partition(':')
    return export([Source.parse(item) for item in fields[5:]], options, fields[2],
                  Path(unpack(fields[3])), target in ('folder','folder-report'),
                  target=='folder-report',set(map(int,indices.split(','))) if indices else None)


if __name__ == "__main__":
    sys.modules["engine"] = sys.modules[__name__]
import production
import fullres

if __name__ == "__main__":
    for raw in sys.stdin.buffer:
        try:
            # Empty trailing fields are intentional for proof-only studio jobs.
            result = handle(raw.decode("ascii").rstrip("\r\n").split("\t"))
            print("ok", *[pack(str(item)) for item in result], sep="\t", flush=True)
        except Exception as error:
            print("error", pack(str(error) or type(error).__name__), sep="\t", flush=True)
