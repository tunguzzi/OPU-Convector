"""Lossless, native-resolution bitmap output. All writes target the job's staging area."""
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from struct import pack
import zlib

from PIL import Image, ImageOps

import tiffio


@dataclass(frozen=True)
class Plan:
    kind: str
    native: tuple
    pixels: tuple
    mm: tuple
    model: str
    channels: int
    alpha: int | None
    dtype: str
    profile: bytes | None
    identity: bool
    target: str
    warnings: tuple


def _plan(src, n, opt):
    import engine as e
    import production
    if (src.pdf or opt.trim or opt.cut or (opt.cfg and not production.plain(opt))
            or opt.fmt not in ('PNG', 'JPEG', 'TIFF')
            or opt.quality and (opt.fmt != 'JPEG' or opt.quality != 95)):
        return None
    warnings = []
    if tiffio.matches(src.path):
        kind = 'TIFF'
        page = tiffio.describe(src.path, n)
        native, original, model, profile = (page.width, page.height), page.mm, page.model, page.icc
        head = tiffio._open(src.path, n)
        dtype, channels = head.format, head.bands
        base = {'Gray': 1, 'RGB': 3, 'CMYK': 4}[model]
        alpha = tiffio._extra(src.path, n, base) if channels > base else None
        if head.interpretation not in ('srgb','rgb16','b-w','grey16','cmyk','scrgb'):
            warnings.append('Цветовое пространство TIFF будет преобразовано в RGB.')
    else:
        with Image.open(src.path, formats=e.IMAGE_TYPES) as image:
            image.seek(n)
            native, original, kind = image.size, e.measure(image), image.format
            model, profile = e.color_name(image), image.info.get('icc_profile')
            if image.getexif().get(274,1) >= 5:
                native, original = native[::-1], original[::-1]
            base = {'Gray': 1, 'RGB': 3, 'CMYK': 4}[model]
            alpha = base if 'A' in image.getbands() or 'transparency' in image.info else None
            channels = base + int(alpha is not None)
            dtype = 'ushort' if image.mode.startswith('I;16') else 'uchar'
            if kind == 'PNG':
                with src.path.open('rb') as f:
                    if f.read(25)[24:25] == b'\x10':
                        dtype = 'ushort'
    if src.angle(n) % 180:
        native, original = native[::-1], original[::-1]
    w,h,dw,dh = opt.geometry(*original)
    # Placement changes the canvas, never resamples the artwork. Independent
    # X/Y resolutions also encode "stretch" without throwing pixels away.
    pixels = max(1, round(native[0]*w/dw)), max(1, round(native[1]*h/dh))
    target = model if opt.color == 'auto' else opt.color
    identity = kind == opt.fmt and not src.angle(n) and not opt.width and (
        opt.color == 'auto' or (opt.fmt == 'PNG' and model == 'RGB'))
    if min(pixels[0]/native[0], pixels[1]/native[1]) < 1:
        warnings.append('Часть макета за пределами страницы будет обрезана.')
    if pixels[0]*pixels[1] > 4_000_000_000 and pixels != native:
        warnings.append('Большие поля существенно увеличат объём растра.')
    if opt.fmt=='JPEG' and not identity:
        warnings.append('JPEG использует сжатие с потерями. Для точной копии выберите TIFF или PNG.')
        if max(pixels)>65500:
            raise ValueError(f'{src.name} · Для размера свыше 65 500 px выберите TIFF или PNG.')
        if alpha is not None:
            warnings.append('В JPEG прозрачность будет сведена на белый фон.')
    if kind=='TIFF' and page.layers:
        warnings.append('Слои редактора сохраняются только при точном копировании всего TIFF без изменений.')
    if channels > base + int(alpha is not None):
        if opt.fmt!='TIFF' or target!=model or opt.color!='auto':
            warnings.append('Дополнительные каналы не переносятся при таком преобразовании.')
        else:
            warnings.append('В TIFF сохранятся данные дополнительных каналов. При пересборке имена каналов могут измениться.')
    if not identity and (dtype in ('float','double','int','uint','short','char') and
                         (opt.fmt!='TIFF' or target!=model) or dtype=='ushort' and opt.fmt=='JPEG'):
        warnings.append('Изменится глубина цвета. Для исходной глубины выберите TIFF и исходный цвет.')
    return Plan(kind,native,pixels,(w,h),model,channels,alpha,dtype,profile,identity,target,tuple(warnings))


def _output_plan(src,n,opt):
    plan=_plan(src,n,opt)
    if plan is not None:
        return plan
    import native_marks
    return native_marks.plan(src,n,opt)


def _output_image(src,n,opt,plan):
    import native_marks
    if isinstance(plan,native_marks.MarkedPlan):
        return native_marks.image(src,n,opt,plan)
    return _image(src,n,opt,plan)


def preflight(src,n,opt):
    plan = _output_plan(src,n,opt)
    if plan:
        return plan.native,plan.pixels,list(plan.warnings)


def _copy(path, destination):
    import engine as e
    with path.open('rb') as source, open(destination,'wb') as output:
        while data := source.read(2*1024*1024):
            e.checkpoint()
            output.write(data)


def _image(src,n,opt,plan):
    import engine as e
    v = tiffio._library()
    angle = src.angle(n) % 360
    if plan.kind == 'TIFF':
        im = tiffio._open(src.path,n)
        if angle or (im.get_typeof('orientation') and im.get('orientation') > 2):
            im = tiffio._open(src.path,n,access='random')
    elif plan.kind in ('JPEG','PNG','WEBP'):
        loader = {'JPEG':v.Image.jpegload, 'PNG':v.Image.pngload, 'WEBP':v.Image.webpload}[plan.kind]
        im = loader(str(src.path),access='sequential')
        if angle or (im.get_typeof('orientation') and im.get('orientation') > 2):
            im = loader(str(src.path),access='random')
    else:
        with Image.open(src.path, formats=e.IMAGE_TYPES) as source:
            source.seek(n)
            source = ImageOps.exif_transpose(source)
            mode = 'RGBA' if plan.alpha is not None else 'RGB'
            if plan.model=='Gray':
                mode = 'LA' if plan.alpha is not None else 'L'
            raw = source.convert(mode)
            im = v.Image.new_from_memory(raw.tobytes(),raw.width,raw.height,len(mode),'uchar')
            im = im.copy(interpretation='srgb' if len(mode)>2 else 'b-w')
    im = im.autorot()
    if angle:
        im = im.rot('d'+str(angle))
    if (im.width,im.height)!=plan.native:
        raise ValueError(f'{src.name} · Проверьте ориентацию изображения и размер макета.')
    model,profile = plan.model,plan.profile
    base = {'Gray':1,'RGB':3,'CMYK':4}[model]
    alpha = plan.alpha
    if im.interpretation not in ('srgb','rgb16','b-w','grey16','cmyk','scrgb'):
        im = im.colourspace('srgb')
        model,profile = 'RGB',e.PROFILE['RGB']
    if opt.fmt!='TIFF' or opt.color!='auto':
        if im.bands > base:
            visible = im.extract_band(0,n=base)
            if alpha is not None:
                visible = visible.bandjoin(im[alpha])
                alpha = base
            im = visible
        if im.interpretation=='scrgb':
            im = im.colourspace('rgb16' if opt.fmt!='JPEG' else 'srgb')
            profile = e.PROFILE['RGB']
        if im.format not in ('uchar','ushort'):
            im = im.cast('uchar')
        if model=='Gray' and plan.target!='Gray':
            grey = im[0]
            rgb = grey.bandjoin([grey,grey])
            if alpha is not None:
                rgb = rgb.bandjoin(im[1])
                alpha = 3
            im = rgb.copy(interpretation='rgb16' if im.format=='ushort' else 'srgb')
            im.remove('icc-profile-data')
            model,profile = 'RGB',None
        if model!=plan.target or (opt.color!='auto' and opt.fmt!='PNG' and profile and profile!=e.PROFILE[model]):
            profiles = {'RGB':e.ROOT/'sRGB.icc','CMYK':e.ROOT/'FOGRA39L_coated.icc'}
            im = im.icc_transform(str(profiles[plan.target]),input_profile=str(profiles[model]),
                                  embedded=bool(profile),intent='relative',black_point_compensation=True,
                                  depth=16 if im.format=='ushort' else 8)
            model,profile = plan.target,e.PROFILE[plan.target]
            if alpha is not None:
                alpha = im.bands-1
        if opt.color!='auto' and not profile:
            profile=e.PROFILE[model]
        base = {'Gray':1,'RGB':3,'CMYK':4}[model]
    w,h = plan.pixels
    cw,ch = min(w,im.width), min(h,im.height)
    if (cw,ch)!=(im.width,im.height):
        im = im.crop((im.width-cw)//2,(im.height-ch)//2,cw,ch)
    if (w,h)!=(cw,ch):
        white = {'uchar':255,'ushort':65535,'float':1,'double':1}.get(im.format,255)
        bg = [white if model!='CMYK' and i<base else 0 for i in range(im.bands)]
        if alpha is not None:
            bg[alpha] = white
        im = im.embed((w-cw)//2,(h-ch)//2,w,h,extend='background',background=bg)
    im = im.copy(xres=w/plan.mm[0],yres=h/plan.mm[1])
    if profile:
        im.set_type(v.GValue.blob_type,'icc-profile-data',profile)
    return im,model,alpha,profile


def _other(im,model,alpha,opt,destination):
    import engine as e
    if opt.fmt=='JPEG':
        if im.format=='ushort':
            im = im.cast('uchar',shift=True)
        if alpha is not None:
            im = im.flatten(background=[0 if model=='CMYK' else 255]*(im.bands-1))
    # Image evaluation can take minutes on large scans.
    def cancel(image,progress):
        if e._active and (e.ROOT/'cancel.job').exists():
            image.set_kill(True)
    im.set_progress(True)
    im.signal_connect('eval',cancel)
    try:
        if opt.fmt=='PNG':
            im.pngsave(str(destination),compression=5,bitdepth=16 if im.format=='ushort' else 8,keep=8)
        else:
            im.jpegsave(str(destination),Q=opt.quality or 95,subsample_mode='off',keep=9)
    finally:
        e.checkpoint()


class _Tiff:
    """Little-endian Deflate TIFF with independently sized and typed pages.

    Store a strip at a time, keeping only offsets and byte counts between
    writes. A 64-bit directory is used if Classic TIFF might overflow.
    """
    def __init__(self,out,big):
        self.out = out
        self.pointer = 'Q' if big else 'I'
        self.count = 'Q' if big else 'H'
        self.offtype = 16 if big else 4
        self.align = 8 if big else 4
        out.write(b'II+\0\x08\0\0\0' if big else b'II*\0')
        self.link = out.tell()
        out.write(bytes(self.align))

    def _align(self):
        self.out.write(bytes(-self.out.tell()%self.align))

    def _directory(self,tags):
        f=self.out
        records=[]
        for tag,(kind,count,data) in sorted(tags.items()):
            if len(data)>self.align:
                self._align()
                offset=f.tell()
                f.write(data)
                data=pack('<'+self.pointer,offset)
            records.append(pack('<HH'+self.pointer,tag,kind,count)+data.ljust(self.align,b'\0'))
        self._align()
        offset=f.tell()
        f.seek(self.link)
        f.write(pack('<'+self.pointer,offset))
        f.seek(offset)
        f.write(pack('<'+self.count,len(records)))
        f.writelines(records)
        self.link=f.tell()
        f.write(bytes(self.align))

    def append(self,im,model,alpha,profile,process_strip=None):
        import engine as e
        v=tiffio._library()
        width,height,bands = im.width,im.height,im.bands
        depth,sample={'uchar':(8,1),'ushort':(16,1),'uint':(32,1),
                      'char':(8,2),'short':(16,2),'int':(32,2),
                      'float':(32,3),'double':(64,3)}[im.format]
        stride = width*bands*(depth//8)
        rows = max(1,min(256,(2*1024*1024)//stride))
        region = v.Region.new(im)
        offsets,sizes = [],[]
        for y in range(0,height,rows):
            e.checkpoint()
            count=min(rows,height-y)
            data = region.fetch(0,y,width,count)
            if process_strip is not None:
                # Materialize the source just once before a multi-branch
                # transform, especially the relatively expensive ICC step.
                strip=v.Image.new_from_memory(data,width,count,bands,im.format)
                data=process_strip(strip).write_to_memory()
                if len(data)!=count*stride:
                    raise ValueError('Изменилось число каналов TIFF при обработке полосы.')
            encoded = zlib.compress(data,4)
            self._align()
            offsets.append(self.out.tell())
            sizes.append(len(encoded))
            self.out.write(encoded)
        def values(kind,*numbers):
            typ={3:'H',4:'I',16:'Q'}[kind]
            return kind,len(numbers),pack(f'<{len(numbers)}{typ}',*numbers)
        def dpi(ppmm):
            fraction=Fraction(ppmm*25.4).limit_denominator(max(1,min(1000000,int(4294967294/(ppmm*25.4)))))
            return 5,1,pack('<II',fraction.numerator,fraction.denominator)
        tags = {256:values(4,width),257:values(4,height),258:values(3,*([depth]*bands)),
                259:values(3,8),262:values(3,{'Gray':1,'RGB':2,'CMYK':5}[model]),
                273:values(self.offtype,*offsets),277:values(3,bands),278:values(4,rows),
                279:values(self.offtype,*sizes),282:dpi(im.xres),283:dpi(im.yres),
                284:values(3,1),296:values(3,2),339:values(3,*([sample]*bands))}
        base={'Gray':1,'RGB':3,'CMYK':4}[model]
        if bands>base:
            tags[338]=values(3,*[2 if i==alpha else 0 for i in range(base,bands)])
        if profile:
            tags[34675]=(7,len(profile),profile)
        self._directory(tags)


def save(sources,opt,destination):
    import engine as e
    destination=Path(destination)
    if destination.exists() and any(destination.samefile(s.path) for s in sources):
        raise ValueError('Задайте другое имя для результата. Перезапись оригинала отключена.')
    pages = [(s,n,s.settings or opt) for s in sources for n in s.pages]
    if opt.fmt not in ('TIFF','PNG','JPEG') or (opt.fmt!='TIFF' and len(pages)!=1):
        return False
    if len(sources)==1:
        src=sources[0]
        first=_plan(src,src.pages[0],src.settings or opt)
        if first and first.identity and (first.kind!='TIFF' or
                src.pages==list(range(tiffio.describe(src.path).count))) and not any(src.angle(n) for n in src.pages):
            e.checkpoint(src)
            _copy(src.path,destination)
            for _ in src.pages:
                e.checkpoint(src,True)
            return True
    plans=[_output_plan(s,n,o) for s,n,o in pages]
    if not any(plans):
        return False
    if any(o.fmt!=opt.fmt or (o.fmt=='TIFF' and o.quality) for s,n,o in pages):
        raise ValueError('Для общего TIFF выберите TIFF и «Без потерь» для всех файлов или сохраните их отдельно.')
    estimate=sum(p.pixels[0]*p.pixels[1]*max(p.channels,4+int(p.alpha is not None) if p.target=='CMYK' else 3+int(p.alpha is not None))*
                 {'ushort':2,'short':2,'float':4,'int':4,'uint':4,'double':8}.get(p.dtype,1)+
                 len(p.profile or b'')+65536 if p else 161000000 for p in plans)
    if opt.fmt=='TIFF':
        with open(destination,'wb') as out:
            tif = _Tiff(out,estimate>3900000000)
            for (s,n,o),plan in zip(pages,plans):
                e.checkpoint(s)
                if plan:
                    tif.append(*_output_image(s,n,o,plan))
                else:
                    with e.bitmap_frame(s,n,o)[0] as bitmap:
                        v=tiffio._library()
                        im=v.Image.new_from_memory(bitmap.tobytes(),bitmap.width,bitmap.height,len(bitmap.getbands()),'uchar')
                        dx,dy=bitmap.info['dpi']
                        tif.append(im.copy(xres=dx/25.4,yres=dy/25.4),bitmap.mode,None,e.PROFILE[bitmap.mode])
                e.checkpoint(s,True)
    else:
        s,n,o = pages[0]
        e.checkpoint(s)
        im,model,alpha,_ = _output_image(s,n,o,plans[0])
        _other(im,model,alpha,o,destination)
        e.checkpoint(s,True)
    return True

