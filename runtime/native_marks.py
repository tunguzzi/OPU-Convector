"""Compose print marks at the original sample density without a PDF round trip."""
from dataclasses import dataclass, replace
from math import isfinite

import bitmapexport as b
import production as p
import tiffio


@dataclass(frozen=True)
class MarkedPlan(b.Plan):
    base: b.Plan
    sheet: p.Sheet


def plan(src,n,opt):
    mode=opt.cfg.get('mode')
    if (src.pdf or opt.quality or opt.fmt not in ('TIFF','PNG')
            or mode not in ('wide','grid') or p.plain(opt) or opt.cfg.get('tiles')=='1'):
        return None
    base=b._plan(src,n,replace(opt,cfg={},cut=False))
    if base is None:
        return None
    edge=5 if mode=='wide' and opt.cfg.get('marks')=='1' else 0
    left,top,right,bottom=p.folds(opt)
    item=p.Piece(src,n,base.mm[0]+left+right,base.mm[1]+top+bottom,(edge,)*4,0,base.model)
    sheet=p.grid(item,opt.cfg) if mode=='grid' else p.Sheet(*item.size,[item])
    pixels=(max(1,round(sheet.width/item.width*base.pixels[0])),
            max(1,round(sheet.height/item.height*base.pixels[1])))
    if max(pixels)>10000000:
        raise ValueError('Габариты растра слишком велики. Сохраните раскладку в PDF.')
    warnings=list(base.warnings)
    if opt.cut or opt.cfg.get('marks')=='1' or opt.cfg.get('eyes')=='1':
        warnings.append('Разметка будет частью изображения. Для отдельных слоёв выберите PDF.')
    return MarkedPlan(**dict(vars(base),identity=False,mm=(sheet.width,sheet.height),
                             pixels=pixels,warnings=tuple(warnings)),base=base,sheet=sheet)


def _paths(data):
    """Translate only the numeric path primitives emitted by production.markings."""
    operands=[]
    path=[]
    stroke='black'
    width=.2
    dashed=''
    offset=(0,0)
    for token in data.replace('[',' ').replace(']',' ').split():
        if token=='K':
            stroke='white' if operands[-1]==0 else 'black'
        elif token=='w':
            width=operands[0]
        elif token=='d':
            dashed=f' stroke-dasharray="{operands[0]} {operands[1]}"'
        elif token=='cm':
            offset=operands[-2:]
        elif token in ('m','l','c'):
            path.append(token.upper()+' '.join(map(str,operands)))
        elif token=='h':
            path.append('Z')
        elif token=='re':
            x,y,w,h=operands
            path.append(f'M{x} {y}h{w}v{h}h{-w}Z')
        elif token=='S':
            yield (f'<path transform="translate({offset[0]} {offset[1]})" '
                   f'stroke="{stroke}" stroke-width="{width}"{dashed} d="{" ".join(path)}"/>')
            path.clear()
        elif token!='j':
            x=float(token)
            if not isfinite(x):
                raise ValueError('Проверьте координаты разметки.')
            operands.append(x)
            continue
        operands.clear()


def _overlay(plan,opt):
    v=tiffio._library()
    sheet=plan.sheet
    tags=[]
    for item in sheet.pieces:
        for _,cmd in p.markings(item,opt,sheet.bleed):
            tags.extend(_paths(cmd))
    if not tags:
        return None
    w,h=plan.pixels
    # The SVG is generated exclusively from our internal numeric paths.
    svg=(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
         f'viewBox="0 0 {sheet.width} {sheet.height}" preserveAspectRatio="none" '
         f'fill="none" stroke-linejoin="round">{"".join(tags)}</svg>')
    return v.Image.svgload_buffer(svg.encode('ascii'))


def _layout(im,plan,white):
    v=tiffio._library()
    sheet=plan.sheet
    first=sheet.pieces[0]
    width,height=plan.pixels
    if len(sheet.pieces)==1 and (width,height)==(im.width,im.height):
        return im
    if len(sheet.pieces)>1 or sheet.bleed:
        # Mirrored edges and repeated rows require random access to the master.
        # Hard bound on the in-memory copy; larger ones use a session temp file.
        if im.width*im.height*im.bands*8<=64*1024**2:
            im=im.copy_memory()
        else:
            import engine as e
            tmp=v.Image.new_temp_file('%s.v')
            def cancel(image,progress):
                if e._active and (e.ROOT/'cancel.job').exists():
                    image.set_kill(True)
            im.set_progress(True)
            im.signal_connect('eval',cancel)
            try:
                im.write(tmp)
            finally:
                e.checkpoint()
            im=tmp
    sx,sy=width/sheet.width,height/sheet.height
    bx,by=round(sheet.bleed*sx),round(sheet.bleed*sy)
    if bx or by:
        im=im.embed(bx,by,im.width+2*bx,im.height+2*by,extend='mirror')
    if len(sheet.pieces)==1:
        return im.embed(round((width-im.width)/2),round((height-im.height)/2),
                        width,height,extend='background',background=white)
    # Round each absolute position independently so spacing errors cannot accumulate.
    background=im.new_from_image(white).crop(0,0,1,1).embed(0,0,width,height,extend='copy')
    for item in sheet.pieces:
        x=round((item.x+item.width/2)*sx-im.width/2)
        y=round((item.y+item.height/2)*sy-im.height/2)
        background=background.insert(im,x,y,expand=False)
    return background


def image(src,n,opt,plan):
    im,model,alpha,profile=b._image(src,n,replace(opt,cfg={},cut=False),plan.base)
    maximum={'uchar':255,'ushort':65535,'char':127,'short':32767,'uint':4294967295,
             'int':2147483647,'float':1,'double':1}[im.format]
    base={'Gray':1,'RGB':3,'CMYK':4}[model]
    white=[maximum if (model!='CMYK' and i<base) or i==alpha else 0 for i in range(im.bands)]
    black=[maximum if (model=='CMYK' and i==3) or i==alpha else 0 for i in range(im.bands)]
    im=_layout(im,plan,white)
    mask=_overlay(plan,opt)
    if mask is not None:
        coverage=mask[3]
        ink=mask[0].ifthenelse(im.new_from_image(white),im.new_from_image(black),blend=True)
        if alpha is not None:
            # Straight alpha over transparent art. Untouched samples stay byte exact.
            opacity=coverage/255
            visible=im[alpha]/maximum*(1-opacity)
            combined=opacity+visible
            painted=(ink*opacity+im*visible)/(combined>0).ifthenelse(combined,1)
            channels=[painted[i] if i!=alpha else combined*maximum for i in range(im.bands)]
            painted=channels[0].bandjoin(channels[1:])
            if im.format not in ('float','double'):
                painted=painted.rint()
            im=coverage.ifthenelse(painted.cast(im.format),im)
        else:
            im=coverage.ifthenelse(ink,im,blend=True)
    im=im.copy(xres=plan.pixels[0]/plan.mm[0],yres=plan.pixels[1]/plan.mm[1])
    if profile:
        im.set_type(tiffio._library().GValue.blob_type,'icc-profile-data',profile)
    return im,model,alpha,profile
