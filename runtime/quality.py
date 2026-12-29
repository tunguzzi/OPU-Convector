"""Per-page preflight uses the same dimensions, format and mode as the export."""
import math
import engine as e
import bitmapexport
import tiffio

def native(src,opt):
    return not src.pdf and not opt.trim and (not opt.quality or (opt.fmt=='JPEG' and opt.quality==95 and
            (not opt.cfg or e.production.plain(opt))))

def px(dims):
    return f'{dims[0]} × {dims[1]}'

def fallback_size(item,opt,sheet):
    w,h=item.original
    if item.source.angle(item.index)%180: w,h=h,w
    a,b,dw,dh=opt.geometry(w,h)
    if opt.fmt!='PDF' and not e.production.plain(opt):
        return e.pixel_size(sheet.width,sheet.height,{75:180,50:100}.get(opt.quality,300)/25.4)
    if item.source.pdf:
        return e.pixel_size(a,b,{75:180,50:100}.get(opt.quality,300)/25.4)
    m=e.fullres.describe(item.source,item.index)
    x,y=m.pixels(item.source.angle(item.index))
    if m.kind=='TIFF' and tiffio.describe(item.source.path,item.index).stream:
        k=min(1.,32000/max(x,y),math.sqrt(e.MAX_PIXELS/(x*y)))
        x,y=max(1,round(x*k)),max(1,round(y*k))
    density=min(x/dw,y/dh)
    if opt.width: density=min(300/25.4,max(density,150/25.4))
    return e.pixel_size(a,b,min(density,{75:180,50:100}.get(opt.quality,1e15)/25.4))

def inspect(rows,warnings,items,sheets,base):
    by_key={p.key:s for s in sheets for p in s.pieces}
    lines=[]
    for p in items:
        e.checkpoint()
        src,n=p.source,p.index
        opt=src.settings or base
        label=f'{src.path.name} · стр. {n+1}'
        def warn(msg):
            warnings.append(f'{label} · {msg}')
        if src.pdf:
            if opt.fmt!='PDF' or opt.quality or opt.color!='auto':
                dims=fallback_size(p,opt,by_key[p.key])
                lines.append(f'{label}    PDF → ≈ {px(dims)} px')
                warn('При переводе PDF в растр возможна потеря деталей. Для сохранения вектора выберите PDF, исходный цвет и «Без потерь».')
            else:
                lines.append(f'{label}    PDF без растеризации')
            continue
        m=e.fullres.describe(src,n)
        native_px=m.pixels(src.angle(n))
        meta=tiffio.describe(src.path,n) if m.kind=='TIFF' else None
        before=native_px
        result=bitmapexport.preflight(src,n,opt) if opt.fmt!='PDF' else None
        if e.fullres.eligible(src,opt):
            after=before
            if m.alpha is not None: rows.append(f'{label}    Прозрачность сохраняется в PDF')
            if m.extras: warn('Дополнительные каналы не переносятся в PDF. Для их сохранения выберите TIFF с исходным цветом.')
            if m.floating or (m.bits>8 and e.fullres.convert_needed(m,opt)):
                warn('Для этого преобразования в PDF будет использовано 8 бит на канал.')
            if opt.width:
                a,b,dw,dh=opt.geometry(*(p.original[::-1] if src.angle(n)%180 else p.original))
                if dw>a+.00001 or dh>b+.00001: warn('Часть макета выходит за границы листа и при печати будет обрезана.')
        elif result:
            before,after,notes=result
            for note in notes: warn(note)
        else:
            after=fallback_size(p,opt,by_key[p.key])
            if min(after[0]/before[0],after[1]/before[1])<1:
                warn(f'Разрешение снизится с {px(before)} до ≈ {px(after)} px. Для сохранения пикселей выберите PDF без потерь.')
            if m.alpha is not None: warn('Прозрачность будет сведена на белый фон.')
            if m.extras: warn('Дополнительные каналы не сохранятся.')
            if m.bits>8: warn('Результат будет содержать 8 бит на канал.')
        if meta and meta.layers and not (opt.fmt=='TIFF' and len(items)==meta.count and opt.color=='auto' and not opt.width
            and not opt.quality and not any(src.angle(i) for i in src.pages) and src.pages==list(range(meta.count)) and e.production.plain(opt)):
            warn('В TIFF обнаружены данные Photoshop. Слои редактора отдельно не переносятся.')
        if opt.quality and not (opt.fmt=='JPEG' and result): warn('Выбрано сжатие с потерями.')
        prefix='' if result or e.fullres.eligible(src,opt) else '≈ '
        lines.append(f'{label}    {px(before)} → {prefix}{px(after)} px')
    if lines:
        rows.append('Пиксели до и после обработки')
        rows.extend(lines)

