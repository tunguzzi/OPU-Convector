"""Plan booklet, duplex and cut-and-stack sheets for both proof and export."""
import io
import math
from dataclasses import replace
import engine as e
import production as p
import quality

def recipes(count,c):
    if count<1:raise ValueError('Добавьте страницы для печати.')
    if c['press']=='book':
        total=(count+3)//4*4
        for leaf in range(total//4):
            i=2*leaf
            for pair in ((total-1-i,i),(i+1,total-2-i)):
                yield tuple(value if value<count else None for value in pair)
        return
    if c['press']=='stack':
        # Read each cut pile from the top, then move to the next grid cell.
        slots=int(c['cols'])*int(c['rows'])
        depth=(count+slots-1)//slots
        for level in range(depth):
            yield tuple(n if n<count else None for n in range(level,depth*slots,depth))
        return
    mode=int(c.get('pairMode','0'))
    slots=int(c['cols'])*int(c['rows'])
    if count%2:
        raise ValueError('Последняя страница без пары. Добавьте оборот или выберите лицо и оборот вручную.')
    if mode==0:
        if count!=2:raise ValueError('Выберите лицо и оборот.')
        yield (0,)*slots
        yield (1,)*slots
        return
    pairs=count//2
    for start in range(0,pairs,slots):
        for side in (0,1):
            yield tuple((2*i+side if mode==1 else i+pairs*side) for i in range(start,min(start+slots,pairs)))

def layout(sources,opt,preview=False,checking=False):
    c=opt.cfg
    if c['press']=='mixed':
        import mixed
        return mixed.layout(sources,opt,preview,checking)
    book=c['press']=='book'
    stack=c['press']=='stack'
    sw,sh=float(c['sheetW']),float(c['sheetH'])
    iw,ih=opt.width,opt.height
    cols,rows=int(c['cols']),int(c['rows'])
    if not all(math.isfinite(v) and v>0 for v in (sw,sh,iw,ih)) or not (1<=cols<=50 and 1<=rows<=50):
        raise ValueError('Проверьте размер изделия и число копий.')
    thickness=float(c.get('caliper',0)) if book else 0
    if not 0<=thickness<=2:
        raise ValueError('Толщина листа должна быть от 0 до 2 мм.')
    if book and (cols!=2 or rows!=1 or float(c['bleed'])!=0 or float(c['gap'])!=0 or c.get('marks')=='1'):
        raise ValueError('Для брошюры нужны две страницы вплотную на каждом развороте.')
    if float(c['bleed'])>min(iw,ih):
        raise ValueError('Уменьшите вылеты до размера изделия.')
    # Use the same centre offsets and safety checks as the single-sided mode.
    pages=[(src,n) for src in sources for n in src.pages]
    if not pages:raise ValueError('Нет страниц для раскладки.')
    regular=list(recipes(len(pages),c))
    if book and (len(regular)//2-1)*thickness>=iw:
        raise ValueError('Компенсация превышает ширину страницы. Проверьте толщину листа.')
    base=p.Piece(pages[0][0],0,iw,ih,(0,0,0,0),0,'')
    sheet=p.grid(base,c)
    flip=int(c.get('flip',0))
    vertical=(sh>=sw)==(flip==0)
    dx,dy=(0,0) if book or stack else (float(c.get('backX',0)),float(c.get('backY',0)))
    if not all(math.isfinite(v) and abs(v)<=20 for v in (dx,dy)):
        raise ValueError('Укажите поправку оборота в пределах 20 мм.')
    safe=sheet.bleed+(2 if c.get('marks')=='1' else 0)
    if (dx and abs(dx)>sheet.pieces[0].x-safe+.000001) or (dy and abs(dy)>sheet.pieces[0].y-safe+.000001):
        raise ValueError('Сдвиг оборота выводит изделие или разметку за край листа. Уменьшите поправку или сетку.')
    subset=range(len(regular))
    if preview:
        side=max(0,min(int(c.get('proofSide',0)),len(regular)-1))
        subset=[side,side^1] if not book and not stack and c.get('pairProof')=='1' else [side]
    originals={}
    sheets=[]
    warnings=[]
    for i in subset:
        e.checkpoint()
        pieces=[]
        for slot,index in enumerate(regular[i]):
            if index is None:continue
            if index not in originals:
                src,n=pages[index]
                if checking:e.checkpoint(src)
                item=p.piece(src,n,opt)
                originals[index]=item
                if checking:e.checkpoint(src,True)
                if item.dpi and item.dpi<float(c['threshold'])-.5:
                    warnings.append(f'{src.name} · стр. {n+1} · {item.dpi:.0f} DPI при печати')
            x,y=sheet.pieces[slot].x,sheet.pieces[slot].y
            if i%2 and not book and not stack:
                if vertical:x=sw-x-iw
                else:y=sh-y-ih
                x+=dx
                y+=dy
            # Inner leaves move towards the fold. The trim and sheet stay fixed.
            shift=thickness*(i//2)*(1 if slot==0 else -1)
            pieces.append(replace(originals[index],x=x,y=y,creep=shift))
        sheets.append(p.Sheet(sw,sh,pieces,sheet.bleed))
    return sheets,list(originals.values()),warnings,regular

def report(action,sources,opt):
    c=opt.cfg
    if c['press']=='mixed':
        import mixed
        return mixed.report(action,sources,opt)
    proof=action=='preview'
    sheets,items,warnings,pairs=layout(sources,opt,proof,not proof)
    book=c['press']=='book'
    stack=c['press']=='stack'
    pages=sum(len(s.pages) for s in sources)
    sheet=sheets[0]
    blanks=(-pages)%4 if book else 0
    flip='короткой' if (sheet.width>sheet.height if book else c.get('flip')=='1') else 'длинной'
    hint=f'Переворот по {flip} стороне'
    if stack:hint='Сложите стопки слева направо, по рядам сверху вниз.'
    if proof:
        import zoomview
        n=max(0,min(int(c.get('proofSide',0)),len(pairs)-1))
        label=f'Лист {1+n//2} из {len(pairs)//2}   ·   '+('Оборот' if n%2 else 'Лицо')
        if stack:
            label=f'Лист {1+n} из {len(pairs)}'
            content='По списку    '+'  ·  '.join('—' if j is None else str(j+1) for j in pairs[n][:8])+(' …' if len(pairs[n])>8 else '')
            summary=f'Изделий {pages}    ·    Листов {len(pairs)}'
        elif book:
            shift=n//2*float(c.get("caliper",0))
            hint=f'К сгибу {shift:.3f} мм   ·   {hint}'
            content='     |     '.join('Пусто' if idx is None else 'Стр. '+str(idx+1) for idx in pairs[n])
            summary=f'{pages} стр.   ·   Пустых {blanks}   ·   Листов {len(pairs)//2}'
        else:
            content=f'{c["cols"]} × {c["rows"]}   ·   Изделий на листе {len(sheet.pieces)}'
            summary='Лицо и оборот' if c.get('pairMode')=='0' else f'Пар {pages//2}   ·   Листов {len(pairs)//2}'
        def jpeg(page):
            stream=io.BytesIO()
            image=zoomview.render(page,opt)
            if book:
                from PIL import ImageDraw
                image=image.copy()
                pen=ImageDraw.Draw(image)
                sx,sy=image.width/page.width,image.height/page.height
                x,y=round((page.width/2-opt.width)*sx),round((page.height-opt.height)*sy/2)
                r,b=image.width-1-x,image.height-1-y
                for pos in (x,r,image.width//2):
                    for j in range(y,b,12):
                        pen.line((pos,j,pos,min(j+6,b)),fill='#873ccd' if pos==image.width//2 else '#ee4052',width=3)
                for pos in (y,b):
                    for j in range(x,r,12):pen.line((j,pos,min(j+6,r),pos),fill='#ee4052',width=3)
            image.save(stream,format='JPEG',quality=94)
            return e.pack(stream.getvalue())
        return [jpeg(sheet),str(len(pairs)),label,content,summary,hint]+[jpeg(page) for page in sheets[1:]]
    rows=['Брошюра' if book else 'Двусторонняя раскладка',f'Лист    {p.mm(sheet.width,sheet.height)}',
          f'Готовый формат    {p.mm(opt.width,opt.height)}',f'Листов    {len(sheets)//2}    ·    Страниц в PDF    {len(sheets)}']
    if stack:
        rows[0]='Печать стопками под резку'
        rows[3]=f'Листов    {len(sheets)}    ·    Изделий    {pages}    ·    Сетка    {c["cols"]} × {c["rows"]}'
        blanks=int(c['cols'])*int(c['rows'])*len(sheets)-pages
        rows.append(f'Односторонняя печать    ·    Пустых мест    {blanks}')
        rows.append(f'Вылеты    {c["bleed"]} мм    ·    Интервал    {c["gap"]} мм')
    elif book:
        shift=float(c.get('caliper',0))*(len(sheets)//2-1)
        rows.append(f'Компенсация к сгибу    до {shift:.3f} мм на сторону')
        if shift>0:
            warnings.append('После сдвига у внешнего края может появиться белая полоса, а у сгиба — обрезаться часть изображения. Проверьте внутренний разворот.')
        rows.extend([f'Исходных страниц    {pages}    ·    Пустых добавлено    {blanks}','Сгиб    по центру листа'])
    else:
        rows.extend([f'Сетка    {c["cols"]} × {c["rows"]}    ·    Изделий    {sum(len(s.pieces) for s in sheets[::2])}',
                     f'Вылеты    {c["bleed"]} мм    ·    Интервал    {c["gap"]} мм'])
        if float(c.get('backX',0)) or float(c.get('backY',0)):
            rows.append(f'Сдвиг оборота в PDF    X {c.get("backX",0)} мм   ·   Y {c.get("backY",0)} мм')
    rows.extend([hint+'    ·    Масштаб при печати 100%', 'Цвет    '+{'auto':'Исходный','CMYK':'CMYK · FOGRA39','RGB':'RGB · sRGB'}[opt.color]])
    quality.inspect(rows,warnings,items,sheets,opt)
    if opt.fit=='fill':warnings.append('При заполнении края макета могут быть обрезаны.')
    return ['1','\n'.join(rows),'\n'.join(dict.fromkeys(warnings))]

