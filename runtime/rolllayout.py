"""One physical roll; arrange only within the printable strip."""
from dataclasses import replace
from math import isfinite
import engine as e
import rollpack

EDGE = 'За рабочей шириной'
CLASH = 'Макеты на рулоне перекрываются'

def blocking(warnings):
    return next((message for message in warnings if message.startswith((EDGE,CLASH))),None)

def margins(c):
    full=float(c['rollW'])
    left,right=float(c.get('rollL',0)),float(c.get('rollR',0))
    if not all(map(isfinite,(full,left,right))) or min(left,right)<0 or full-left-right<1:
        raise ValueError('Непечатаемые поля заняли весь рулон. Оставьте хотя бы 1 мм для печати.')
    return left,full-left-right,right

def arrange(original,c,warnings,base):
    import production as p
    left,width,right=margins(c)
    gap=float(c['space'])
    if gap<0:raise ValueError('Промежуток должен быть неотрицательным.')
    pieces=[]
    for src in original:
        local=src.source.settings or base
        copies=int(local.cfg.get('rollQty',1))
        if not 1<=copies<=5000 or len(pieces)+copies>10000:
            raise ValueError('На рулоне допускается до 5000 копий страницы и 10 000 макетов за раз. Уменьшите число копий.')
        pieces.extend(replace(src,instance=i) for i in range(copies))
    sizes=[]
    pinned=[]
    positions={}
    for i,item in enumerate(pieces):
        if i%100==0:e.checkpoint()
        w,h=item.size
        # Invalid placements stay visible in the proof. Only the packing
        # algorithm sees a clipped footprint, never the printed artwork.
        sizes.append((min(width,w),h))
        pos=c.get('p'+item.place_key)
        x,y=left,0.
        if pos:
            x,y=map(float,pos.split(':'))
            if not (isfinite(x) and isfinite(y)) or y<0 or x<0:
                raise ValueError('Координаты макетов на рулоне должны быть положительными или нулевыми.')
            positions[i]=(x,y)
            pinned.append((i,(max(0,min(x-left,width-sizes[-1][0])),y)))
        if x<left-.001 or x+w>left+width+.001:
            label=f'{item.source.path.name} · стр. {item.index+1}'
            if w>width+.001:
                warnings.add(f'{EDGE} · {label} · нужно {w:.2f} мм, доступно {width:.2f} мм. Разделите или поверните макет.')
            else:
                warnings.add(f'{EDGE} · {label} · допустимый X от {left:g} до {left+width-w:.2f} мм. Переместите объект или нажмите «Авто».')
    coords=rollpack.pack(tuple(sizes),width,gap,tuple(pinned))
    active=[]
    length=0
    for i,((x,y),piece) in enumerate(zip(coords,pieces)):
        piece.x,piece.y=positions.get(i,(left+x,y))
        length=max(length,piece.y+piece.size[1])
    # Automatic positions already include the gap. Check pinned objects only.
    for i,(x,y) in sorted(positions.items(),key=lambda pair:pair[1][1]):
        w,h=pieces[i].size
        active=[a for a in active if a[2]>y+.001]
        if any(end>x+.001 and x+w>start+.001 for start,end,_ in active):
            warnings.add(CLASH+'. Переместите их или нажмите «Авто».')
            break
        active.append((x,x+w,y+h))
    return p.Sheet(float(c['rollW']),length,pieces)
