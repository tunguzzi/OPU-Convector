"""Independent, user-initiated print tools. Never save a source or a preview over the original."""
import io, math, tempfile, contextlib
from pathlib import Path
from dataclasses import replace
from functools import lru_cache
import engine as e
import production as p
import zoomview
import officefonts
from PIL import Image,ImageDraw
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from pypdf import PdfWriter, PdfReader
from pypdf.generic import NameObject as N, DictionaryObject as D, RectangleObject as Box

@contextlib.contextmanager
def output(encoded,inputs):
    dest=Path(e.unpack(encoded))
    if dest.suffix.lower()!='.pdf':
        raise ValueError('Укажите имя файла с расширением .pdf.')
    if dest.exists() and any(dest.samefile(src) for src in inputs):
        raise ValueError('Выберите другое имя. Исходный файл сохраняется.')
    with tempfile.TemporaryDirectory(dir=dest.parent,prefix='.opu-') as d:
        path=Path(d)/'result.pdf'
        yield path
        e.checkpoint()
        with path.open('rb') as f:
            if not PdfReader(f).pages:raise ValueError('Не удалось создать PDF.')
        e.checkpoint()
        path.replace(dest)

def encoded(im):
    stream=io.BytesIO()
    im.save(stream,'PNG',compress_level=1)
    return e.pack(stream.getvalue())

def progress(total):
    e._done=0
    e._total=total

def contact(c,x,y,width,text,size=10,bold=False):
    font='OpuBold' if bold else 'Opu'
    c.setFont(font,size)
    text=' '.join(str(text).split())
    while text:
        if stringWidth(text,font,size)<width*mm:
            c.drawString(x*mm,y*mm,text)
            break
        size-=.5
        if size<7:
            while len(text)>1 and stringWidth(text+'…',font,7)>width*mm:text=text[:-1]
            c.setFont(font,7)
            c.drawString(x*mm,y*mm,text+'…')
            break
        c.setFont(font,size)

def doc(path,title):
    officefonts.register()
    c=Canvas(str(path),pagesize=(210*mm,297*mm),pageCompression=1,initialFontName='Opu')
    c.setTitle(title)
    c.setAuthor('ОПУ Конвектор')
    return c

def head(c,title,subtitle,wide):
    c.setFillColorRGB(*((.57,.055,.09) if wide else (.32,.23,.62)))
    c.rect(0,263*mm,210*mm,34*mm,fill=1,stroke=0)
    c.setFillColorRGB(1,1,1)
    contact(c,14,278,182,title,17,True)
    contact(c,14,268.5,182,subtitle)
    c.setFillColorRGB(.12,.12,.15)
    contact(c,14,10,160,'ОПУ Конвектор    /    Служебный лист    /    Не входит в тираж',8)
    contact(c,184,10,13,c.getPageNumber(),8,True)

def card(path,opt,sources,material,qty,names):
    wide=opt.cfg['mode'] in ('wide','roll')
    sheets,items,warnings=p.plan(sources,opt)
    c=doc(path,'Карточка заказа')
    title='Широкоформатная печать' if wide else 'Цифровая печать'
    subtitle=f'{title}   /   Файлов — {len(sources)}   /   Исходных страниц — {len(items)}'
    def new():
        head(c,'Карточка заказа',subtitle,wide)
        return 249
    y=new()
    def row(s,bold=False):
        nonlocal y
        if y<22:
            c.showPage()
            y=new()
        contact(c,14,y,182,s,11 if bold else 10,bold)
        y-=8 if bold else 6
    row('Материал    '+(material or '______________________________'),True)
    row(f'Тираж по заявке    {qty}      /      Страниц в раскладке    {len(sheets)}')
    if opt.cfg['mode']=='roll':
        w,h=sheets[0].width,sheets[0].height
        row(f'Рулон    {w:g} мм    /    {len(sheets[0].pieces)} макетов    /    {h/1000:.3f} м    /    {w*h/1e6:.3f} м² за раскладку')
    y-=6
    for i,src in enumerate(sources):
        e.checkpoint(src)
        local=src.settings or opt
        cfg=local.cfg
        if y<47:c.showPage();y=new()
        row(f'{i+1:02}    {names[i]}',True)
        color={'auto':'Исходный','CMYK':'CMYK · FOGRA39','RGB':'RGB · sRGB'}[local.color]
        row(f'{local.fmt}    /    {color}    /    Страниц    {len(src.pages)}')
        if cfg['mode']=='grid':
            row(f"Лист    {cfg['sheetW']} × {cfg['sheetH']} мм    /    Сетка    {cfg['cols']} × {cfg['rows']}    /    Вылет    {cfg['bleed']} мм")
        if cfg['mode']=='roll':row(f"Копий каждой страницы на рулоне    {cfg.get('rollQty','1')}")
        if wide:
            marks=[label for active,label in ((local.cut,'рез'),(cfg.get('marks')=='1','метки'),(cfg.get('eyes')=='1','люверсы'),(cfg.get('tiles')=='1','деление')) if active]
            row('Разметка    '+(', '.join(marks) or 'нет')+'    /    Подгиб слева, сверху, справа, снизу    '+' / '.join(f'{v:g}' for v in p.folds(local))+' мм')
        for q in items:
            if q.source is src:
                row(f'Стр. {q.index+1}     {p.mm(*q.size)}    с полями и разметкой     /     Поворот {src.angle(q.index)}°')
        y-=4
        e.checkpoint(src,True)
    if warnings:
        row('Проверить перед печатью',True)
        for msg in warnings:row(msg)
    c.save()

def assembly(path,opt,src,name,start=0,automatic=False):
    cfg=opt.cfg
    if cfg.get('mode')!='wide' or cfg.get('tiles')!='1':
        raise ValueError('Во вкладке «Макет» включите деление на части и задайте нахлёст.')
    c=doc(path,'Карта сборки')
    k=start
    for n in src.pages:
        e.checkpoint(None if automatic else src)
        item=p.piece(src,n,opt)
        w,h=item.size
        parts=list(p.tile_rects(w,h,cfg))
        if automatic and len(parts)<2:
            k+=1
            continue
        subtitle=f'{name}    /    Стр. {n+1}    /    {p.mm(w,h)}    /    Частей — {len(parts)}'
        head(c,'Карта сборки',subtitle,True)
        contact(c,14,251,181,'Сборка по рядам слева направо, начиная с верхнего левого угла.',11,True)
        contact(c,14,243,182,'Золотым отмечена повторная полоса на правом или нижнем крае предыдущей части.')
        contact(c,14,235,182,f"Нахлёст на стыках    {float(cfg['overlap']):g} мм    /    Нумерация в порядке экспорта")
        scale=min(181/w,135/h)
        X,Y=(210-w*scale)/2,225
        cols=sum(1 for r in parts if r[1]==0)
        for i,(x,y,a,b,ox,oy) in enumerate(parts):
            left,bottom=(X+x*scale)*mm,(Y-(y+b-oy)*scale)*mm
            cw,ch=(a-ox)*scale*mm,(b-oy)*scale*mm
            c.setStrokeColorRGB(.46,.13,.16)
            c.setFillColorRGB(.985,.94,.94)
            c.rect(left,bottom,cw,ch,fill=1)
            c.setFillColorRGB(.98,.75,.22)
            if x:c.rect(left,bottom,float(cfg['overlap'])*scale*mm,ch,fill=1,stroke=0)
            if y:c.rect(left,bottom+ch-float(cfg['overlap'])*scale*mm,cw,float(cfg['overlap'])*scale*mm,fill=1,stroke=0)
            c.setFillColorRGB(.24,.08,.08)
            size=min(14,cw/3,ch*.65)
            if size>=3:
                c.setFont('OpuBold',size)
                c.drawCentredString(left+cw/2,bottom+ch/2-size*.33,str(k+i+1))
        row=80
        for i,(x,y,a,b,ox,oy) in enumerate(parts):
            if row<22:
                c.showPage()
                head(c,'Размеры частей',subtitle,True)
                row=248
            contact(c,14,row,182,f'{k+i+1:03}     Ряд {i//cols+1}   ·   Место {i%cols+1}     /     {p.mm(a,b)}     /     X {x:.2f}     Y {y:.2f} мм')
            row-=6.5
        k+=len(parts)
        c.showPage()
        if not automatic:e.checkpoint(src,True)
    c.save()

def handle(fields):
    action=fields[1]
    args=fields[2:]
    if action in ('card','map'):
        dest,material,qty,settings,*lines=args
        opt=e.Options.parse(settings)
        sources=[e.Source.parse(line) for line in lines[::2]]
        names=[e.unpack(s) for s in lines[1::2]]
        progress(len(sources) if action=='card' else len(sources[0].pages))
        with output(dest,[s.path for s in sources]) as path:
            if action=='card':card(path,opt,sources,e.unpack(material),int(qty),names)
            else:assembly(path,opt,sources[0],names[0])
        return ['1']
    if action=='compare':return compare(*args)
    if action=='scan':return scan(args)
    if action=='headers':return headers(*args)
    if action in ('vdp','sample'):return variable(action,*args)
    if action in ('bleed','bleedProof'):return bleed(action,*args)
    raise ValueError('Неизвестный инструмент.')


def compare(line,crop):
    src=e.Source.parse(line)
    rect=tuple(map(float,crop.split(',')))
    n=src.pages[0]
    stamp=src.path.stat().st_mtime_ns
    w,h=p.inspect_page(src.path,stamp,src.pdf,n)[:2]
    angle=src.angle(n)
    if angle%180:w,h=h,w
    x,y,r,b=rect
    if not (0<=x<r<=1+1e-8 and 0<=y<b<=1+1e-8):
        raise ValueError('Выберите область внутри макета.')
    ratio=(r-x)*w/((b-y)*h)
    size=(max(1,round(min(940,1000*ratio))),max(1,round(min(1000,940/ratio))))
    key=(src.path,stamp,n,angle,src.pdf,0,0,'fit','auto')
    im=zoomview._detail(key,rect,size)
    return [encoded(im),p.mm(w,h)]

def inspect_pdf(pg,angle,drawn,trim,threshold):
    from pypdfium2 import PdfMatrix,PdfPosConv,raw
    pos=PdfPosConv(pg,(0,0,10000,10000,angle//90))
    transforms={0:PdfMatrix()}
    for k,obj in enumerate(pg.get_objects()):
        if not k%128:e.checkpoint()
        parent=transforms[obj.level]
        if obj.type==raw.FPDF_PAGEOBJ_FORM:
            transforms[obj.level+1]=obj.get_matrix().multiply(parent)
            continue
        if obj.type not in (raw.FPDF_PAGEOBJ_IMAGE,raw.FPDF_PAGEOBJ_TEXT):continue
        x,y,u,v=parent.on_rect(*obj.get_bounds())
        a,b=pos.to_bitmap(x,y)
        d,f=pos.to_bitmap(u,v)
        box=[max(0,min(a,d))/10000,max(0,min(b,f))/10000,min(10000,max(a,d))/10000,min(10000,max(b,f))/10000]
        left,top,right,bottom=box
        if right<=left or bottom<=top:continue
        dw,dh=drawn
        tw,th=trim
        if obj.type==raw.FPDF_PAGEOBJ_IMAGE:
            px,py=obj.get_px_size()
            matrix=obj.get_matrix().multiply(parent)
            def point(u,v):return pos.to_bitmap(*matrix.on_point(u,v))
            x0,y0=point(0,0)
            def span(pt):return math.hypot((pt[0]-x0)*dw,(pt[1]-y0)*dh)/10000
            w,h=span(point(1,0)),span(point(0,1))
            if min(w,h)>0 and (dpi:=25.4*min(px/w,py/h))<threshold-.5:
                yield f'Изображение · {dpi:.0f} DPI при печати, порог {threshold:g}',box
        else:
            font=obj.get_font()
            if not font.is_embedded:
                yield 'Шрифт не встроен · '+font.get_base_name(),box
            edge=min((tw-dw)/2+dw*min(left,1-right),(th-dh)/2+dh*min(top,1-bottom))
            if edge<2:
                yield ('Текст за обрезом' if edge<0 else 'Текст ближе 2 мм к краю'),box

def missing_bleed(pg, angle, opt, unit):
    # Compare declared boxes only. No assumption about artwork beyond the trim.
    if opt.cfg['mode'] not in ('digital','grid'):return
    required=float(opt.cfg.get('bleed',0)) if opt.cfg['mode']=='grid' else 0
    trim=pg.get_trimbox(False)
    if not trim and not required:return
    trim=trim or pg.get_cropbox()
    bleed=pg.get_bleedbox(False) or trim
    from pypdfium2 import PdfPosConv
    pos=PdfPosConv(pg,(0,0,10000,10000,angle//90))
    l,b,r,t=trim
    for gap,line in zip((l-bleed[0],b-bleed[1],bleed[2]-r,bleed[3]-t),
                        ((l,b,l,t),(l,b,r,b),(r,b,r,t),(l,t,r,t))):
        available=max(0,gap*unit/e.POINTS)
        if available>0 and available+.01>=required:continue
        x,y=pos.to_bitmap(*line[:2])
        a,d=pos.to_bitmap(*line[2:])
        box=[max(0,min(x,a)/10000-.012),max(0,min(y,d)/10000-.012),
             min(1,max(x,a)/10000+.012),min(1,max(y,d)/10000+.012)]
        if box[2]<=box[0] or box[3]<=box[1]:continue
        side=('слева' if x<5000 else 'справа') if x==a else ('сверху' if y<5000 else 'снизу')
        yield f'Вылет PDF {side} · {available:.2f} мм'+(f' из {required:g} мм' if required else ' · не задан'),box


def scan(lines):
    sources=[e.Source.parse(s) for s in lines]
    progress(sum(len(s.pages) for s in sources))
    rows=[]
    for i,src in enumerate(sources):
        opt=src.settings
        threshold=float(opt.cfg['threshold'])
        first=None
        for n in src.pages:
            e.checkpoint(src)
            def issue(msg,box=(0,0,1,1)):
                rows.extend([i,n,msg,','.join(str(v) for v in box)])
            try:
                item=p.piece(src,n,opt)
                angle=src.angle(n)
                size=item.original[::-1] if angle%180 else item.original
                if first and any(abs(a-b)>.1 for a,b in zip(size,first)):
                    issue('Размер отличается от первой выбранной страницы')
                first=first or size
                a,b,dw,dh=opt.geometry(*size)
                if dw>a+.01 or dh>b+.01:issue('Часть макета выходит за обрез')
                if src.pdf:
                    with e.pdfium.PdfDocument(src.path) as doc:
                        pg=doc[n]
                        try:
                            for msg,box in missing_bleed(pg,angle,opt,e.pdf_unit(src.path,n)):issue(msg,box)
                            for msg,box in inspect_pdf(pg,angle,(dw*item.width/a,dh*item.height/b),
                                    (item.width,item.height),threshold):
                                issue(msg,box)
                                if len(rows)>=4000:break
                        finally:pg.close()
                else:
                    if item.dpi and item.dpi<threshold-.5:issue(f'{item.dpi:.0f} DPI при печати, порог {threshold:g}')
                    meta=e.fullres.describe(src,n)
                    if meta.extras:issue(f'Дополнительные каналы · {meta.extras}')
                    if meta.alpha is not None:issue('Есть прозрачность · проверьте фон при экспорте')
            except InterruptedError:raise
            except Exception as exc:issue('Проверка неполная · '+str(exc))
            e.checkpoint(src,True)
            if len(rows)>=4000:
                issue('Показаны первые 1000 замечаний. Уточните выбор страниц.')
                return rows
    return rows

@lru_cache(maxsize=2)
def table(path,stamp,length):
    import tablelayout as t
    import officeimport
    officefonts.register()
    officeimport.limits(path)
    with path.open('rb') as f:kind=officeimport.detect(path,f.read(16))
    job=t.Job(e.checkpoint)
    if kind in ('xlsx','xltx','xlsm','xltm'):sheets=t._xlsx(job,path)
    elif kind=='xls':sheets=t._xls(job,path)
    elif kind in ('csv','tsv'):sheets=t._delimited(job,path,kind)
    else:raise ValueError('Выберите XLSX, XLS, CSV или TSV.')
    sheet=next(sheets,None)
    if not sheet:raise ValueError('В книге нет видимых листов.')
    rows=[(r,{i:' '.join(cell[0].split()) for i,cell in cells.items() if cell[0].strip()})
        for r,cells in sorted(sheet.cells.items()) if any(v[0].strip() for v in cells.values())]
    if len(rows)<2:raise ValueError('Нужны заголовки столбцов и хотя бы одна строка данных.')
    if len(rows)>2 and len(rows[0][1])==1 and len(rows[1][1])>1 and any(r==rows[0][0] and b>col for (r,col),(a,b) in sheet.merges.items()):
        rows.pop(0)
    titles=rows.pop(0)[1]
    cols=sorted(titles)
    return [titles[i] for i in cols],[(r+1,[row.get(i,'') for i in cols]) for r,row in rows],sheet.name

def get_table(code):
    path=Path(e.unpack(code))
    meta=path.stat()
    return table(path,meta.st_mtime_ns,meta.st_size)

def headers(code):
    titles,rows,name=get_table(code)
    return [name,len(rows),*titles]

def variable(action,line,options,code,fields,index,dest):
    src=e.Source.parse(line)
    opt=e.Options.parse(options)
    titles,rows,tab=get_table(code)
    fields=[tuple(map(float,s.split(','))) for s in fields.split(';') if s]
    if not fields:raise ValueError('Выберите столбец для печати.')
    for col,x,y,pt,bold,white,center in fields:
        if not col.is_integer() or not 0<=col<len(titles):
            raise ValueError('Проверьте столбцы таблицы. Если она изменилась, откройте её заново.')
        if not all(math.isfinite(n) for n in (pt,x,y)) or pt<=0:
            raise ValueError('Проверьте координаты и размер текста.')
    base=replace(opt,fmt='PDF',color='auto',cut=False,quality=0,cfg={'mode':'digital'})
    item=p.piece(src,src.pages[0],base)
    w,h=item.width,item.height
    if max(w,h)>5080:raise ValueError('Для персонализации уменьшите размер изделия до 5080 мм.')
    progress(len(rows))
    officefonts.register()
    def overlay(c,row):
        number,values=row
        for col,x,y,pt,bold,white,center in fields:
            text=values[int(col)]
            font='OpuBold' if bold else 'Opu'
            size=stringWidth(text,font,pt)/mm
            start=x-size/2 if center else x
            if min(start,y-pt/mm,w-start-size,h-y-.3*pt/mm)<-.001:
                raise ValueError(f'Строка {number} · {titles[int(col)]} выходит за границу. Измените координаты или кегль.')
            c.setFillColorCMYK(0,0,0,0 if white else 1)
            c.setFont(font,pt)
            c.drawString(start*mm,(h-y)*mm,text)
        c.showPage()
    # One canvas shares the embedded font subsets across the entire run.
    # Creating a separate PDF per row duplicates the same fonts thousands of times.
    mem=io.BytesIO()
    canvas=Canvas(mem,pagesize=(w*mm,h*mm),initialFontName='Opu',pageCompression=1)
    if action=='sample':
        idx=max(0,min(int(index),len(rows)-1))
        overlay(canvas,rows[idx])
        canvas.save()
        image=zoomview.render(p.Sheet(w,h,[item]),base).copy()
        with e.pdfium.PdfDocument(mem.getvalue()) as docpdf:
            page=docpdf[0]
            bitmap=page.render(scale=image.width/(w*mm),fill_color=(0,0,0,0))
            try:
                top=bitmap.to_pil().convert('RGBA').resize(image.size)
                image.paste(top,(0,0),top)
            finally:bitmap.close();page.close()
        return [encoded(image),f'Строка {rows[idx][0]}    /    {p.mm(w,h)}']
    with output(dest,[src.path,Path(e.unpack(code))]) as path:
        e.checkpoint(src)
        for row in rows:
            e.checkpoint()
            overlay(canvas,row)
        canvas.save()
        e.checkpoint()
        overlays=PdfReader(mem)
        writer=PdfWriter()
        form=p.artwork(writer,{},item,base,False,False)
        # Each page references the same original artwork, including vector text.
        for layer in overlays.pages:
            e.checkpoint()
            page=writer.add_page(layer)
            resources=page['/Resources']
            resources[N('/XObject')]=D({N('/Base'):form})
            page[N('/Contents')]=e.pdf_stream(writer,b'q /Base Do Q\n'+page.get_contents().get_data())
            e.checkpoint(src,True)
        with path.open('wb') as stream:e.fullres.write(writer,stream)
    return [len(rows)]


def edge_band(item,opt,margin):
    """Only the new strip is rasterized. The original form keeps its source data."""
    import contour,pyvips as v
    w,h=item.width,item.height
    scale=min(300/25.4,3072/max(w+2*margin,h+2*margin))
    margin_px=round(scale*margin)
    if margin_px<1:raise ValueError('Вылет слишком мал для такого размера. Увеличьте его или выберите отражение.')
    size=max(1,round(w*scale)),max(1,round(h*scale))
    src=item.source
    n=item.index
    key=(src.path,src.path.stat().st_mtime_ns,n,src.angle(n),src.pdf,opt.width,opt.height,opt.fit,'auto')
    im=Image.new('RGB',size,'white')
    zoomview._draw(im,key,item.original,(0,0,w,h),(0,0,w,h),0,True,{})
    mask,pw,ph=contour._source(*key[:5])
    tw,th,dw,dh=opt.geometry(pw,ph)
    full=Image.new('L',size)
    cw,ch=min(1,tw/dw),min(1,th/dh)
    roi=((1-cw)*mask.width/2,(1-ch)*mask.height/2,(1+cw)*mask.width/2,(1+ch)*mask.height/2)
    mw,mh=max(1,round(size[0]*min(dw/tw,1))),max(1,round(size[1]*min(dh/th,1)))
    full.paste(mask.resize((mw,mh),Image.Resampling.NEAREST,box=roi),((size[0]-mw)//2,(size[1]-mh)//2))
    if full.getextrema()[0]==full.getextrema()[1]:
        raise ValueError('Чёткий контур не найден. Попробуйте прозрачный фон или зеркальный вылет.')
    exterior=Image.new('L',size)
    pen=ImageDraw.Draw(exterior)
    try:
        for ring in contour._boundaries(full):pen.polygon(ring,fill=255)
    except contour._Dense:raise ValueError('Слишком много контуров. Используйте макет на прозрачном фоне.')
    if not exterior.getbbox():raise ValueError('Не найден внешний край макета.')
    # Sample just inside the artwork to avoid interpolating white fringes.
    from PIL import ImageFilter
    inner=full.filter(ImageFilter.MinFilter(3))
    if not inner.getbbox():inner=full
    im.putalpha(inner)
    im.paste((0,0,0,0),(0,0,*size),Image.eval(inner,lambda a:255-a))
    img=v.Image.new_from_memory(im.tobytes(),*size,4,'uchar')
    ext=v.Image.new_from_memory(exterior.tobytes(),*size,1,'uchar')
    ww,hh=size[0]+2*margin_px,size[1]+2*margin_px
    def pad(image):return image.embed(margin_px,margin_px,ww,hh,extend='black')
    e.checkpoint()
    pixels,extras=pad(img).fill_nearest(distance=True)
    visible=(extras['distance']<=margin_px+1)&(pad(ext)==0)
    return (Image.frombytes('RGB',(ww,hh),bytes(pixels[:3].write_to_memory())),
            Image.frombytes('L',(ww,hh),bytes(visible.write_to_memory())))

def bleed(action,line,options,margin,style,dest):
    import zlib
    from pypdf.generic import NumberObject as Num
    src=e.Source.parse(line)
    opt=replace(e.Options.parse(options),fmt='PDF',color='auto',cut=False,quality=0,cfg={'mode':'digital'})
    item=p.piece(src,src.pages[0],opt)
    d=float(margin)
    if style not in ('mirror','shape'):raise ValueError('Укажите способ восстановления вылета.')
    w,h=item.size
    if not 0<d<=min(w,h,100):raise ValueError('Уменьшите вылет до размера изделия.')
    W,H=w+2*d,h+2*d
    proof=action=='bleedProof'
    writer=PdfWriter()
    art=p.artwork(writer,{},item,opt,proof,False)
    refs=D({N('/Art'):art})
    page,unit=e.output_page(writer,W,H,form=False)
    commands=[f'q {unit} 0 0 {-unit} 0 {H*unit} cm']
    item.x=item.y=d
    commands.extend(p.paint_form(item,'/Art',d if style=='mirror' else 0))
    if style=='shape':
        image,mask=edge_band(item,opt,d)
        params=dict(Type=N('/XObject'),Subtype=N('/Image'),Width=Num(image.width),Height=Num(image.height),
                    BitsPerComponent=Num(8),Filter=N('/FlateDecode'))
        smask=e.pdf_stream(writer,zlib.compress(mask.tobytes(),2),ColorSpace=N('/DeviceGray'),**params)
        refs[N('/Edge')]=e.pdf_stream(writer,zlib.compress(image.tobytes(),2),ColorSpace=N('/DeviceRGB'),SMask=smask,**params)
        commands.append(f'q {W} 0 0 {-H} 0 {H} cm /Edge Do Q')
    commands.append('Q')
    page[N('/Resources')]=D({N('/XObject'):refs})
    page[N('/Contents')]=e.pdf_stream(writer,p.pdf_numbers('\n'.join(commands)))
    page.trimbox=Box([x*unit for x in (d,d,d+w,d+h)])
    page.bleedbox=Box([0,0,W*unit,H*unit])
    if proof:
        mem=io.BytesIO()
        writer.write(mem)
        with e.pdfium.PdfDocument(mem.getvalue()) as pdf:
            pg=pdf[0]
            bitmap=pg.render(scale=1024/max(pg.get_size()))
            try:im=bitmap.to_pil().convert('RGB')
            finally:bitmap.close();pg.close()
        if style=='mirror':
            x,y=d/W*im.width,d/H*im.height
            ImageDraw.Draw(im).rectangle((x,y,im.width-x,im.height-y),outline='#a064dd',width=2)
        else:
            import contour
            path=contour.trace(src.path,src.path.stat().st_mtime_ns,item.index,src.angle(item.index),src.pdf,opt.width,opt.height,opt.fit,w,h)
            cmds=p.pdf_numbers(f'q {im.width/W} 0 0 {-im.height/H} {d/W*im.width} {(1-d/H)*im.height} cm 0.9 0.1 0.36 RG {1.6*W/im.width} w '+path+' Q')
            overlay=PdfWriter()
            layer=overlay.add_blank_page(width=im.width,height=im.height)
            layer[N('/Contents')]=e.pdf_stream(overlay,cmds)
            data=io.BytesIO()
            overlay.write(data)
            with e.pdfium.PdfDocument(data.getvalue()) as pdf:
                pg=pdf[0]
                bm=pg.render(fill_color=(0,0,0,0))
                try:
                    alpha=bm.to_pil()
                    im.paste(alpha,(0,0),alpha)
                finally:bm.close();pg.close()
        return [encoded(im),p.mm(W,H)]
    with output(dest,[src.path]) as path:
        with path.open('wb') as stream:e.fullres.write(writer,stream)
    return [1]

