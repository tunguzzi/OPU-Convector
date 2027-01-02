"""Plan finished print sizes once, then use the same placements for preview and output."""
import io
import math
from dataclasses import dataclass, replace
from functools import lru_cache

from PIL import Image, ImageCms
import pypdfium2 as pdfium
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject as Name, RectangleObject, TextStringObject
import engine as e
import quality
import rolllayout

PT = e.POINTS


def mm(w, h):
    return f"{round(w, 2):g} × {round(h, 2):g} мм"


def profile_name(data):
    if not data:
        return "нет"
    try:
        return ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(data))).strip()
    except Exception:
        return "есть, название недоступно"


@lru_cache(maxsize=256)
def inspect_page(path, stamp, pdf, n):
    if not pdf and e.tiffio.matches(path):
        page=e.tiffio.describe(path,n)
        dpi=page.dpi
        report=f"{dpi[0]:.1f} × {dpi[1]:.1f}" if dpi else "нет данных, принято 96"
        return *page.mm,min(dpi or (96,96)),report,profile_name(page.icc),page.model
    if not pdf:
        with Image.open(path, formats=e.IMAGE_TYPES) as image:
            image.seek(n)
            w, h = e.measure(image)
            px, py = image.size
            if image.format != 'TIFF' and image.getexif().get(274, 1) >= 5:
                w, h, px, py = h, w, py, px
            density = min(px*25.4/w, py*25.4/h)
            dpi = f"{px*25.4/w:.1f} × {py*25.4/h:.1f}" if image.info.get('dpi') else "нет данных, принято 96"
            return w, h, density, dpi, profile_name(image.info.get("icc_profile")), e.color_name(image)
    unit=e.pdf_unit(path,n)
    with pdfium.PdfDocument(path) as doc:
        page = doc[n]
        w, h = page.get_size()
        levels = []
        # Nested form objects are used throughout press layouts and roll PDFs.
        # The image matrix alone does not include their placement/scale.
        parents={0:pdfium.PdfMatrix()}
        for i,obj in enumerate(page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE,pdfium.raw.FPDF_PAGEOBJ_FORM])):
            if not i%128:e.checkpoint()
            try:
                m = obj.get_matrix().multiply(parents[obj.level])
                if obj.type==pdfium.raw.FPDF_PAGEOBJ_FORM:
                    parents[obj.level+1]=m
                    continue
                px, py = obj.get_px_size()
                points_x, points_y = math.hypot(m.a, m.b), math.hypot(m.c, m.d)
                if points_x and points_y:
                    levels.append(72 / unit * min(px/points_x, py/points_y))
            except Exception:
                continue
        page.close()
    density = min(levels, default=0)
    dpi = f"от {density:.0f} (оценка по изображениям)" if density else "нет данных о растре"
    return w*unit/PT, h*unit/PT, density, dpi, None, "PDF"


@lru_cache(maxsize=128)
def pdf_profile(path, stamp, n):
    try:
        with path.open('rb') as stream:
            doc = PdfReader(stream)
            for ref in doc.root_object.get("/OutputIntents", []):
                intent = ref.get_object()
                if "/DestOutputProfile" in intent:
                    return profile_name(intent["/DestOutputProfile"].get_data())
            def scan(resources, depth):
                if not resources or depth>6:
                    return
                for item in resources.get("/ColorSpace", DictionaryObject()).get_object().values():
                    cs = item.get_object()
                    if isinstance(cs, ArrayObject) and cs and cs[0]=="/ICCBased":
                        return profile_name(cs[1].get_object().get_data())
                for ref in resources.get('/XObject', DictionaryObject()).get_object().values():
                    obj = ref.get_object()
                    cs = obj.get('/ColorSpace')
                    if cs:
                        cs = cs.get_object()
                        if isinstance(cs, ArrayObject) and cs and cs[0]=="/ICCBased":
                            return profile_name(cs[1].get_object().get_data())
                    if '/Resources' in obj:
                        found = scan(obj['/Resources'],depth+1)
                        if found:
                            return found
            return scan(doc.pages[n].get('/Resources', DictionaryObject()).get_object(),0) or 'не обнаружен'
    except Exception:
        return 'определить не удалось'


@dataclass
class Piece:
    source: e.Source
    index: int
    width: float
    height: float
    margins: tuple
    dpi: float
    model: str
    original: tuple = ()
    x: float = 0
    y: float = 0
    instance: int = 0
    creep: float = 0

    @property
    def place_key(self):
        return self.key + (f'_{self.instance}' if self.instance else '')

    @property
    def key(self):
        return f"{self.source.key}_{self.index}"

    @property
    def size(self):
        l,t,r,b = self.margins
        return self.width+l+r, self.height+t+b


@dataclass
class Sheet:
    width: float
    height: float
    pieces: list
    bleed: float = 0


def piece(src,n,opt):
    cfg = opt.cfg
    w,h,dpi,_,_,model = inspect_page(src.path,src.path.stat().st_mtime_ns,src.pdf,n)
    original=w,h
    if src.angle(n)%180:
        w,h = h,w
    a,b,dw,dh = opt.geometry(w,h)
    effective = dpi/max(dw/w,dh/h)
    if quality.native(src,opt):
        if e.tiffio.matches(src.path):
            meta=e.tiffio.describe(src.path,n)
            nx,ny=(meta.height,meta.width) if src.angle(n)%180 else (meta.width,meta.height)
            effective=min(nx/dw,ny/dh)*25.4
    elif opt.quality or opt.color!='auto' or opt.fmt!='PDF' or not src.pdf:
        limit = min(300 if opt.width or src.pdf else 12000,
                    math.sqrt(e.MAX_PIXELS/(a*b))*25.4,32000/max(a,b)*25.4,
                    {75:180,50:100}.get(opt.quality,12000))
        effective = min(effective or limit,limit)
    margins = [0]*4
    if cfg['mode'] in ('wide','roll'):
        edge = 5 if cfg.get('marks')=='1' else 0
        l,t,r,bottom=folds(opt)
        extra_w,extra_h=l+r,t+bottom
        effective /= max((a+extra_w)/a,(b+extra_h)/b)
        a,b = a+extra_w,b+extra_h
        margins = [edge]*4
    return Piece(src,n,a,b,tuple(margins),effective,model,original=original)


def grid(item,c):
    w,h = float(c['sheetW']),float(c['sheetH'])
    rows,cols = int(c['rows']),int(c['cols'])
    gap,bleed = float(c['gap']),float(c['bleed'])
    if bleed and sorted((w,h)) not in ([225,320],[320,450]):
        raise ValueError("Для вылетов выберите бумагу SRA3 или SRA4.")
    dx,dy = item.width+2*bleed+gap,item.height+2*bleed+gap
    x0,y0 = (w-cols*dx+gap)/2,(h-rows*dy+gap)/2
    if min(x0,y0)<-0.01:
        raise ValueError("Копии не помещаются на листе. Нужно "+mm(cols*dx-gap,rows*dy-gap)+". Измените размер, ориентацию или число копий.")
    if c.get('marks')=='1' and (min(x0,y0)<2 or (rows*cols>1 and gap<4)):
        raise ValueError("Для меток реза оставьте по 2 мм с краёв и 4 мм между вылетами.")
    copies = [replace(item,x=x0+i*dx+bleed,y=y0+j*dy+bleed) for j in range(rows) for i in range(cols)]
    return Sheet(w,h,copies,bleed)


def tile_rects(w,h,c):
    """One shared plan for the modal proof, workspace and exported page boxes."""
    axis=int(c.get('axis',0))
    overlap=float(c['overlap'])
    if c.get('byCount')=='1':
        cols=1 if axis==2 else int(c['tileCols'])
        rows=1 if axis==1 else int(c['tileRows'])
        if min(cols,rows)<1:
            raise ValueError("Укажите хотя бы одну часть по каждой оси.")
        tw,th=w/cols,h/rows
    else:
        tw=w if axis==2 else float(c['tileW'])
        th=h if axis==1 else float(c['tileH'])
        if min(tw,th)<=0:
            raise ValueError("Размер части должен быть больше нуля.")
        # Keep up to 0.1 mm of DPI rounding excess on the last sheet, never crop.
        cols=max(1,math.ceil((w-.1-1e-8)/tw))
        rows=max(1,math.ceil((h-.1-1e-8)/th))
    if cols*rows>2000:
        raise ValueError("Допустимо до 2000 частей. Уменьшите их количество.")
    from seams import boundaries
    xs=boundaries(w,cols,tw,overlap,c.get('seamX'))
    ys=boundaries(h,rows,th,overlap,c.get('seamY'))
    for j in range(rows):
        for i in range(cols):
            x,y=xs[i],ys[j]
            ox=overlap if i+1<cols else 0
            oy=overlap if j+1<rows else 0
            yield x,y,xs[i+1]-x+ox,ys[j+1]-y+oy,ox,oy


def tile_targets(w,h,c):
    return [f't,{x},{y},{pw},{ph},{ox},{oy}' for x,y,pw,ph,ox,oy in tile_rects(w,h,c)]


def tiles(item,c):
    for x,y,pw,ph,_,_ in tile_rects(*item.size,c):
        yield Sheet(pw,ph,[replace(item,x=-x,y=-y)])


EYE_STROKE=.28
EYE_RADIUS=(6+EYE_STROKE)/2  # 6 mm clear inside the black ring.


def eyelets(item,c,counts=None):
    if c.get('eyes')!='1':
        return []
    offset=float(c['offset'])
    radius=EYE_RADIUS+EYE_STROKE/2
    w,h=item.width,item.height
    if offset<radius or 2*offset>=min(w,h):
        raise ValueError("Измените отступ люверсов. Кольца должны помещаться в макет.")
    points={}
    for side in 'TBLR':
        if c.get('eye'+side)!='1':
            continue
        horizontal=side in 'TB'
        length=(w if horizontal else h)-offset*2
        step=float(c['stepX' if horizontal else 'stepY'])
        count=max(1,math.ceil(length/step-1e-7))
        if count>3000 or length/count<radius*2:
            raise ValueError("Люверсы расположены слишком близко. Увеличьте шаг.")
        if counts is not None:
            counts.append(dict(T="Верх",B="Низ",L="Лево",R="Право")[side]+" "+str(count+1))
        for i in range(count+1):
            t=offset+length*i/count
            x,y=(t,offset if side=='T' else h-offset) if horizontal else (offset if side=='L' else w-offset,t)
            points[round(x,4),round(y,4)]=(x,y)
    if not points:
        raise ValueError("Выберите стороны для люверсов.")
    result=[]
    for i,(x,y) in enumerate(points.values()):
        key=f'g{item.key}_{i}'
        if key in c:
            x,y=map(float,c[key].split(':'))
        result.append((max(radius,min(w-radius,x)),max(radius,min(h-radius,y))))
    return result


def plan(sources,opt,preview=False,checking=False,unreadable=None):
    c=opt.cfg
    items=[]
    for src in sources:
        start=len(items)
        local=src.settings or opt
        for n in src.pages:
            e.checkpoint(src if checking else None)
            try:
                items.append(piece(src,n,local))
            except (InterruptedError, MemoryError):
                raise
            except (OSError, EOFError, IndexError, pdfium.PdfiumError) as error:
                if unreadable is None:
                    raise
                reason="исходник недоступен" if isinstance(error,FileNotFoundError) else str(error)
                unreadable.append(f"{src.name} · стр. {n+1} — {reason}")
                if local.fmt in ('PDF','TIFF'):
                    # Multiple pages of one document are an indivisible export.
                    del items[start:]
                    break
            if checking: e.checkpoint(src,True)
    base=opt
    sheets=[]
    warnings=set()
    threshold=int(c['threshold'])
    for p in items:
        opt=p.source.settings or base
        c=opt.cfg
        w,h=p.size
        if p.dpi and p.dpi<threshold-.5:
            warnings.add(f"{p.source.name} · стр. {p.index+1} · {p.dpi:.0f} DPI при печати, ориентир {threshold} DPI")
        if p.source.pdf and (opt.color!='auto' or opt.quality or opt.fmt!='PDF'):
            warnings.add("Текст и графика PDF будут растрированы.")
        if c['mode']=='grid':
            sheets.append(grid(p,c))
        elif c['mode']=='digital':
            sheets.append(Sheet(w,h,[p]))
        else:
            eyelets(p,c)
            if opt.cut and int(c.get('cutStyle',0))!=2 and 2*float(c['inset'])+float(c['stroke'])>=min(w,h)-(10 if c.get('marks')=='1' else 0):
                raise ValueError('Уменьшите отступ линии реза.')
            if c['mode']=='wide':
                if c.get('tiles')=='1':
                    if preview:
                        sheets.append(Sheet(w,h,[p]))
                    else:
                        sheets.extend(tiles(p,c))
                else:
                    sheets.append(Sheet(w,h,[p]))
    opt=base
    c=base.cfg
    if c['mode']=='roll':
        sheets.append(rolllayout.arrange(items,c,warnings,opt))
    for sheet in sheets:
        local=sheet.pieces[0].source.settings or opt
        if local.fmt!='PDF' and not plain(local) and not quality.native(sheet.pieces[0].source,local):
            w,h=sheet.width,sheet.height
            limit=min(math.sqrt(e.MAX_PIXELS/(w*h)),32000/max(w,h))*25.4
            if limit<threshold-.5:
                warnings.add(f"Лимит растра для {mm(w,h)} — {limit:.0f} DPI.")
    return sheets,items,sorted(warnings,key=lambda msg:(not bool(rolllayout.blocking([msg])),msg))


def circle(x,y,r):
    a=.55228475*r
    return (f"{x+r} {y} m {x+r} {y+a} {x+a} {y+r} {x} {y+r} c "
            f"{x-a} {y+r} {x-r} {y+a} {x-r} {y} c "
            f"{x-r} {y-a} {x-a} {y-r} {x} {y-r} c "
            f"{x+a} {y-r} {x+r} {y-a} {x+r} {y} c S")


def markings(p,opt,bleed,visibility=None,min_stroke=0):
    c=opt.cfg
    visibility=visibility or {}
    l,t,r,b=p.margins
    x,y=p.x+l,p.y+t
    w,h=p.width,p.height
    if opt.cut and visibility.get('hideCut')!='1':
        style=int(c.get('cutStyle',0))
        stroke=max(float(c['stroke']),min_stroke)
        line=f'0 0 0 1 K {stroke} w '
        if style==2:
            import contour
            src=p.source
            path=contour.trace(src.path,src.path.stat().st_mtime_ns,p.index,src.angle(p.index),
                               src.pdf,opt.width,opt.height,opt.fit,w,h)
            line+=f'1 j 1 0 0 1 {x} {y} cm '+path
        else:
            inset=float(c['inset'])+(5 if c.get('marks')=='1' else 0)
            if style==0:
                line+=f"[{c['dash']} {c['interval']}] 0 d "
            line+=f"{p.x+inset} {p.y+inset} {p.size[0]-2*inset} {p.size[1]-2*inset} re S"
        yield 'Линия реза',line
    if c.get('marks')=='1' and visibility.get('hideCut')!='1':
        span=1.9 if c['mode']=='grid' else 4
        lines=['0 0 0 1 K 0.16 w']
        for sx in (-1,1):
            for sy in (-1,1):
                u=x+(w if sx>0 else 0)
                v=y+(h if sy>0 else 0)
                lines.append(f"{u+sx*(bleed+.25)} {v} m {u+sx*(bleed+span)} {v} l S")
                lines.append(f"{u} {v+sy*(bleed+.25)} m {u} {v+sy*(bleed+span)} l S")
        yield 'Метки реза',' '.join(lines)
    points=[] if visibility.get('hideEye')=='1' else eyelets(p,c)
    if points:
        rings=' '.join(circle(x+u,y+v,EYE_RADIUS) for u,v in points)
        yield 'Люверсы','0 0 0 0 K 0.8 w '+rings+f' 0 0 0 1 K {EYE_STROKE} w '+rings


def pdf_numbers(command):
    # PDF operands cannot use exponential notation.
    import re
    return re.sub(r'-?\d+(?:\.\d+)?[eE][+-]?\d+',lambda m:f'{float(m[0]):.8f}',command).encode('ascii')


@lru_cache(maxsize=18)
def preview_raster(path,stamp,index,angle,pdf,width,height,fit,color):
    """Retain thumbnails only for this process. Moves reuse the same pixels."""
    src=e.Source(path,[index],pdf,rotations={index:angle})
    options=e.Options("JPEG",color,width,height,fit,0)
    image,w,h=e.render(src,index,options,True)
    image=e.convert(image,'RGB')
    image.thumbnail((840,840),Image.Resampling.BILINEAR)
    return image


def folds(opt):
    if opt.cfg.get("mode") in ("wide","roll"):
        return tuple(float(opt.cfg.get('hem'+side,0)) for side in 'LTRB')
    return (0,0,0,0)


def artwork(writer,profiles,p,opt,preview,track=True):
    """Wrap one normalized artwork in a reusable form for copies and overlaps."""
    src,n=p.source,p.index
    # Lay out once at the requested trim size, then scale that entire composition
    # to the outer fold dimensions. The same transform keeps PDF text vector.
    left,top,right,bottom=folds(opt)
    trim_w,trim_h=p.width-left-right,p.height-top-bottom
    base=replace(opt,cut=False,trim=False,width=trim_w,height=trim_h,cfg={})
    if preview:
        im=preview_raster(src.path,src.path.stat().st_mtime_ns,n,src.angle(n),src.pdf,
                          opt.width,opt.height,opt.fit,opt.color)
        e.add_image(writer,profiles,im,p.width,p.height,92,form=True)
    elif e.fullres.eligible(src,opt):
        e.fullres.add(writer,profiles,src,n,base,(p.width,p.height),track)
    elif src.pdf and opt.color=='auto' and not opt.quality:
        with src.path.open('rb') as f:
            original=PdfReader(f)
            page=original.pages[n]
            if src.angle(n):
                page.rotate(src.angle(n))
            e.add_original(writer,page,base,form=True)
    else:
        im,w,h=e.render(src,n,replace(opt,cut=False,cfg={}),preview)
        e.add_image(writer,profiles,im,p.width,p.height,opt.quality,form=True)
        im.close()
    page=writer.pages[-1]
    contents=page.get_contents()
    data=contents.get_data() if contents is not None else b''
    if src.pdf and not preview and opt.color=='auto' and not opt.quality and (trim_w!=p.width or trim_h!=p.height):
        data=pdf_numbers(f'q {p.width/trim_w} 0 0 {p.height/trim_h} 0 0 cm 0 0 {trim_w*PT} {trim_h*PT} re W n ')+data+b'\nQ'
    form=e.pdf_stream(writer,data,Type=Name('/XObject'),
                      Subtype=Name('/Form'),BBox=RectangleObject((0,0,p.width*PT,p.height*PT)),
                      Resources=page['/Resources'])
    del writer.pages[-1]
    return form


def paint_form(p,name,bleed):
    # Work in millimetres from the upper left. Mirror edge strips into bleed.
    w,h=p.width,p.height
    x,y=p.x+p.margins[0],p.y+p.margins[1]
    scale=1/PT
    if p.creep:
        yield f'q {x} {y} {w} {h} re W n {scale} 0 0 {-scale} {x+p.creep} {y+h} cm {name} Do Q'
        return
    yield f'q {scale} 0 0 {-scale} {x} {y+h} cm {name} Do Q'
    if not bleed:
        return
    if bleed>min(w,h):
        raise ValueError("Уменьшите вылеты до размера изделия.")
    for col in (-1,0,1):
        for row in (-1,0,1):
            if col==row==0:
                continue
            left=x+(-bleed if col<0 else w if col else 0)
            top=y+(-bleed if row<0 else h if row else 0)
            dx=x+(2*w if col>0 else 0)
            dy=y+(h if row==0 else -h if row<0 else 3*h)
            yield (f'q {left} {top} {bleed if col else w} {bleed if row else h} re W n '
                   f'{-scale if col else scale} 0 0 {scale if row else -scale} {dx} {dy} cm {name} Do Q')


def document(sheets,opt,destination,preview=False,track=True):
    writer=PdfWriter()
    writer.pdf_header='%PDF-1.7'
    profiles,forms,layers={},{},{}
    for sheet in sheets:
        e.checkpoint()
        objects=DictionaryObject()
        properties=DictionaryObject()
        unit=max(1,math.ceil(max(sheet.width,sheet.height)/5080))
        factor=PT/unit
        commands=[f'q {factor} 0 0 {-factor} 0 {sheet.height*factor} cm']
        overlays=[]
        for p in sheet.pieces:
            local=p.source.settings or opt
            if p.key not in forms:
                if not preview and track: e.checkpoint(p.source)
                forms[p.key]=(Name(f'/Art{len(forms)}'),artwork(writer,profiles,p,local,preview,track))
                if not preview and track and not e.fullres.eligible(p.source,local): e.checkpoint(p.source,True)
            name,ref=forms[p.key]
            objects[name]=ref
            commands.extend(paint_form(p,name,sheet.bleed))
            for title,draw in markings(p,local,sheet.bleed,opt.cfg if preview else None,
                                       max(sheet.width,sheet.height)/800 if preview else 0):
                if title not in layers:
                    group=DictionaryObject({Name('/Type'):Name('/OCG'),Name('/Name'):TextStringObject(title),
                        Name('/Usage'): DictionaryObject({Name('/Print'):DictionaryObject({Name('/PrintState'):Name('/ON')})})})
                    layers[title]=(Name(f"/Mark{len(layers)}"),writer._add_object(group))
                tag,layer=layers[title]
                properties[tag]=layer
                overlays.append(f'/OC {tag} BDC q {draw} Q EMC')
        commands.extend(overlays)
        commands.append('Q')
        page=writer.add_blank_page(width=sheet.width*factor,height=sheet.height*factor)
        if unit>1:
            page[Name('/UserUnit')]=e.NumberObject(unit)
        page[Name('/Resources')]=DictionaryObject({Name('/XObject'):objects,Name('/Properties'):properties})
        page[Name('/Contents')]=e.pdf_stream(writer,pdf_numbers('\n'.join(commands)))
        if len(sheet.pieces)==1 and local.cfg['mode']=='grid' and not opt.cfg.get('press'):
            p=sheet.pieces[0]
            box=(p.x,sheet.height-p.y-p.height,p.x+p.width,sheet.height-p.y)
            page.trimbox=RectangleObject([v*factor for v in box])
            margin=sheet.bleed
            page.bleedbox=RectangleObject([(v+(-margin if i<2 else margin))*factor for i,v in enumerate(box)])
    if layers:
        refs=ArrayObject([ref for _,ref in layers.values()])
        writer.root_object[Name('/OCProperties')]=DictionaryObject({Name('/OCGs'):refs,
            Name('/D'):DictionaryObject({Name('/Order'):refs,Name('/ON'):refs})})
    e.fullres.write(writer,destination)


def plain(opt):
    return opt.cfg['mode'] in ('digital','wide') and not opt.cut and not any(
        float(opt.cfg.get(k,0)) for k in ('marks','eyes','hemL','hemT','hemR','hemB','tiles'))


def output_pdf(sources,opt,destination):
    if opt.cfg.get('press'):
        import imposition
        sheets=imposition.layout(sources,opt)[0]
        with open(destination,'wb') as stream:document(sheets,opt,stream)
        return
    if plain(opt) and all(src.settings is None or src.settings==opt for src in sources):
        return e.save_pdf(sources,replace(opt,cfg={}),destination)
    sheets,_,warnings=plan(sources,opt)
    if issue:=rolllayout.blocking(warnings):
        raise ValueError(issue)
    with open(destination,'wb') as stream:
        document(sheets,opt,stream)


def sheet_image(sheet,opt,preview):
    if preview:
        import zoomview
        return zoomview.render(sheet,opt),sheet.width,sheet.height
    data=io.BytesIO()
    document([sheet],opt,data,preview)
    w,h=sheet.width,sheet.height
    density=1350/max(w,h) if preview else {75:180,50:100}.get(opt.quality,300)/25.4
    width,height=e.pixel_size(w,h,density)
    with pdfium.PdfDocument(data.getvalue()) as pdf:
        page=pdf[0]
        bm=page.render(scale=min(width/page.get_width(),height/page.get_height()))
        im=bm.to_pil().convert("RGB")
        bm.close()
        page.close()
    color=opt.color
    if color=='auto':
        color='CMYK' if sheet.pieces[0].model=='CMYK' else 'RGB'
    if not preview:
        im=e.convert(im,color)
    im.info={'dpi':(im.width*25.4/w,im.height*25.4/h),'icc_profile':e.PROFILE[im.mode]}
    return im,w,h


def bitmap(src,n,opt):
    if plain(opt):
        return e.render(src,n,opt)
    sheets,_,_=plan([replace(src,pages=[n])],opt)
    if len(sheets)!=1:
        raise ValueError('Для частей выберите PDF.')
    return sheet_image(sheets[0],opt,False)


def details(src):
    n=src.pages[0]
    w,h,_,dpi,profile,model=inspect_page(src.path,src.path.stat().st_mtime_ns,src.pdf,n)
    if src.pdf: profile=pdf_profile(src.path,src.path.stat().st_mtime_ns,n)
    kind,length,total,detail,_=e.info(src.path)
    size=f"{length/1024:.1f} КБ" if length<1048576 else f"{length/1048576:.2f} МБ"
    if length>=1073741824: size=f"{length/1073741824:.2f} ГБ"
    if kind=='TIFF':
        meta=e.tiffio.describe(src.path,n)
        detail=f'{meta.width} × {meta.height} px'
    rows=["Формат    "+kind+"  ·  "+size,f"Страница    {n+1} из {total}", "Исходный размер    "+mm(w,h)]
    if not src.pdf:
        rows.extend(["Габариты    "+detail,"Цвет    "+model])
    if kind=='TIFF':
        rows.append(f'Глубина    {meta.bits} бит на канал')
        if any(c in (1,2) for c in meta.extras): rows.append('Прозрачность    Есть')
        if meta.extras.count(0): rows.append(f'Дополнительных каналов    {meta.extras.count(0)}')
        if meta.layers: rows.append('Данные Photoshop    Есть')
    rows.extend(["DPI    "+dpi,"Встроенный ICC    "+profile,f"Поворот страницы    {src.angle(n)}°"])
    return rows


def report(action,sources,opt):
    # Independent exports can proceed if another input vanished after import.
    # A single document, roll or imposed sheet must always remain complete.
    separate=action=='check-folder' and not opt.cfg.get('press') and opt.cfg.get('mode')!='roll'
    if action=='check-folder':
        action='check'
    if opt.cfg.get('press') and action in ('preview','check'):
        import imposition
        return imposition.report(action,sources,opt)
    if action=='detail':
        return details(sources[0])
    c=opt.cfg
    preview=action=='preview'
    unreadable=[] if separate else None
    sheets,items,warnings=plan(sources,opt,preview,not preview,unreadable)
    if unreadable:
        if not items:
            return ['0', 'Нет доступных файлов для сохранения.', '\n'.join(unreadable)]
        warnings[:0]=['Не удалось проверить. Эти файлы можно повторить через отчёт.', *unreadable]
        sources=list({id(p.source):p.source for p in items}.values())
        opt=sources[0].settings or opt
        c=opt.cfg
    if action=='estimate':
        return estimate(sheets,items,opt,warnings)
    sheet=sheets[0]
    if not preview:
        sizes=list(dict.fromkeys(mm(s.width,s.height) for s in sheets))
        dims=', '.join(sizes[:4])+(' …' if len(sizes)>4 else '')
        colors={'RGB':'RGB · sRGB','CMYK':'CMYK · FOGRA39'}
        color=colors.get(opt.color)
        if not color:
            color=', '.join(dict.fromkeys('Исходные цвета PDF' if p.source.pdf and not opt.quality and opt.fmt=='PDF'
                 else p.model+' · исходный' if not p.source.pdf and quality.native(p.source,p.source.settings or opt) else colors['CMYK' if p.model=='CMYK' else 'RGB'] for p in items))
        rows=[f"Формат    {opt.fmt}",f"Страниц    {len(sheets)}", "Размер    "+dims, "Цвет    "+color]
        local_opts=[src.settings or opt for src in sources]
        if any((item.source.settings or opt).cfg.get('tiles')=='1' and
               float((item.source.settings or opt).cfg.get('overlap',0))>0 and
               len(list(tile_rects(*item.size,(item.source.settings or opt).cfg)))>1
               for item in items):
            rows.append('Карта сборки    отдельный PDF рядом с результатом')
        if len(set(q.fmt for q in local_opts))>1:
            rows[0]="Форматы    "+", ".join(dict.fromkeys(q.fmt for q in local_opts))
        if len(set(q.color for q in local_opts))>1:
            rows[3]="Цвет    "+", ".join(dict.fromkeys(colors.get(q.color,'Исходный') for q in local_opts))
        uniform=all(q==local_opts[0] for q in local_opts)
        if not uniform:
            rows.append("Настройки    Индивидуально для каждого файла")
        if uniform and c['mode']=='grid':
            rows.append(f"Копий на листе    {c['cols']} × {c['rows']}    ·    Вылеты {c['bleed']} мм")
        if c['mode']=='roll':
            left,usable,right=rolllayout.margins(c)
            rows.extend([f"Макетов на рулоне    {len(sheet.pieces)}",f"Рабочая ширина    {usable:g} мм    ·    поля {left:g} и {right:g} мм"])
            rows.append(f"Расход    {sheet.height/1000:.3f} м    ·    {sheet.width*sheet.height/1e6:.2f} м²")
        if c['mode']=='wide' and 'rollW' in c:
            usable=rolllayout.margins(c)[1]
            oversized=[i for i,s in enumerate(sheets,1) if s.width>usable+.001]
            if oversized:
                which=', '.join(map(str,oversized[:12]))+('…' if len(oversized)>12 else '')
                warnings.insert(0,f'Шире рабочей зоны рулона ({usable:g} мм) · страницы {which}. Проверьте ширину частей с нахлёстом или выберите другой материал.')
        if uniform and c.get('tiles')=='1':
            rows.append(f"Нахлёст    {c['overlap']} мм    ·    слева направо, сверху вниз")
        if any(q.cfg.get('separate')=='1' and q.cfg.get('tiles')=='1' for q in local_opts) and action=="check":
            rows.append("Части    Отдельные PDF в выбранной папке")
        if c['mode'] in ('wide','roll') and all(q.fmt=='PDF' for q in local_opts):
            layers=[]
            if any(q.cut for q in local_opts):layers.append("Линия реза")
            if any(q.cfg.get('marks')=='1' for q in local_opts):layers.append("Метки реза")
            if any(q.cfg.get('eyes')=='1' for q in local_opts):layers.append("Люверсы")
            if layers:rows.append("Слои PDF    "+", ".join(layers))
        if uniform and c.get('eyes')=='1':
            counted=sheet.pieces if c['mode']=='roll' else items
            rows.append(f"Люверсов    {sum(len(eyelets(p,c)) for p in counted)}")
        quality.inspect(rows,warnings,items,sheets,opt)
        valid=not rolllayout.blocking(warnings)
        return ['1' if valid else '0', '\n'.join(rows),'\n'.join(warnings)]
    p=items[0]
    if c.get('viewTile'):
        import zoomview
        tile=zoomview.render(sheet,opt,c['viewTile'])
        out=io.BytesIO()
        tile.save(out,format='PNG',compress_level=1)
        return [e.pack(out.getvalue())]
    if plain(opt):
        w,h=p.width,p.height
        im=preview_raster(p.source.path,p.source.path.stat().st_mtime_ns,p.index,p.source.angle(p.index),
                          p.source.pdf,opt.width,opt.height,opt.fit,opt.color)
    else:
        im,w,h=sheet_image(sheet,opt,True)
    targets=[]
    counts=[]
    if c['mode']=='roll':
        for item in sheet.pieces:
            targets.append(f'p{item.place_key},{item.x},{item.y},{item.size[0]},{item.size[1]},{item.dpi:.1f}')
    elif c['mode']=='wide':
        for i,(x,y) in enumerate([] if c.get('hideEye')=='1' else eyelets(p,c,counts)):
            targets.append(f'g{p.key}_{i},{x+p.margins[0]},{y+p.margins[1]},0,0,{x},{y}')
        if c.get('tiles')=='1':
            targets.extend(tile_targets(*p.size,c))
    for item in (sheet.pieces if c['mode']=='roll' else items):
        src=item.source
        ow,oh=item.original
        if not item.instance:
            targets.append(f'd{item.key},0,0,{ow},{oh}')
        l,t,r,b=folds(src.settings or opt)
        if l+t+r+b:
            targets.append(f'h,{item.x+item.margins[0]+l},{item.y+item.margins[1]+t},{item.width-l-r},{item.height-t-b}')
    out=io.BytesIO()
    im.save(out,format='JPEG',quality=93)
    dpi=f'{p.dpi:.0f} DPI' if p.dpi else 'PDF'
    return [e.pack(out.getvalue()),str(w),str(h),dpi, warnings[0] if warnings else '',"  ·  ".join(counts),*targets]

def estimate(sheets,items,opt,warnings):
    c=opt.cfg
    count=int(c['copies'])
    extra=int(c['spare'])
    qty=count+extra
    if issue:=rolllayout.blocking(warnings):
        raise ValueError(issue)
    rows=[f"Тираж    {count} + {extra} запасных = {qty} экз."]
    if c['mode']=='roll':
        length=sheets[0].height*qty+float(c['space'])*(qty-1)
        rows += [f"Экземпляров в раскладке    {len(sheets[0].pieces)}    ·    за тираж {len(sheets[0].pieces)*qty}",f"Один повтор    {mm(sheets[0].width,sheets[0].height)}",
                 f"Материал    {length/1000:.3f} м   ·   {length*sheets[0].width/1e6:.3f} м²",
                 f"Расчёт    {qty} повторов текущей раскладки"]
    elif c['mode']=='wide':
        width=float(c['rollW'])
        gap=float(c['space'])
        length=0
        for sheet in sheets:
            per=int((rolllayout.margins(c)[1]+gap+.001)//(sheet.width+gap))
            if not per:
                raise ValueError("Часть не помещается в рабочую ширину рулона. Проверьте поля и нахлёст.")
            length+=math.ceil(qty/per)*(sheet.height+gap)
        length-=gap
        rows += [f"Рулон    {width:g} мм, интервал {gap:g} мм",f"Всего частей    {qty*len(sheets)}",
                 f"Материал    {length/1000:.3f} м   ·   {length*width/1e6:.3f} м²","Расчёт    Каждая страница отдельными рядами"]
    else:
        total=sum(math.ceil(qty/len(s.pieces)) for s in sheets)
        noun='листов' if 11<=total%100<=14 else {1:'лист',2:'листа',3:'листа',4:'листа'}.get(total%10,'листов')
        rows += [f"Исходных страниц    {len(items)}",f"Потребуется    {total} {noun}",
                 "Расчёт    Указанный тираж для каждой страницы"]
    return ['1','\n'.join(rows),'']
