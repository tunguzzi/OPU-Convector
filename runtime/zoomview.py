"""Session-only preview compositor. Never used by export."""
from functools import lru_cache
import io
import math

from PIL import Image, ImageOps
import pypdfium2 as pdfium
from pypdf import PdfWriter
from pypdf.generic import NameObject

import engine as e
import production as p


def _bounds(size, crop):
    w,h=size
    x,y,r,b=crop
    x,y=min(w-1,max(0,int(x*w))),min(h-1,max(0,int(y*h)))
    return x,y,max(x+1,min(w,math.ceil(r*w))),max(y+1,min(h,math.ceil(b*h)))


def _pdf(path,n,angle,crop,size):
    with pdfium.PdfDocument(path) as doc:
        page=doc[n]
        w,h=page.get_size()
        if angle%180:
            w,h=h,w
        x,y,r,b=crop
        scale=max(size[0]/((r-x)*w),size[1]/((b-y)*h))
        # Bound the intermediate crop even for extremely distorted "stretch" jobs.
        scale=min(scale,4096/max((r-x)*w,(b-y)*h),1e7/max(w,h))
        width,height=math.ceil(scale*w),math.ceil(scale*h)
        x,y,r,b=_bounds((width,height),crop)
        margins=tuple((d-.1)/scale if d else 0 for d in (x,height-b,width-r,y))
        bitmap=page.render(scale=scale,rotation=angle,crop=margins,draw_annots=True,limit_image_cache=True)
        try:
            return bitmap.to_pil().convert('RGB')
        finally:
            bitmap.close()
            page.close()


def _tiff(path,n,angle,crop,size):
    # Random-access libtiff reads only the strips or tiles intersecting this crop.
    t=e.tiffio
    meta=t.describe(path,n)
    im=t._open(path,n)
    orientation=im.get('orientation') if im.get_typeof('orientation') else 1
    # Invert both rotations to locate the rectangle in the original TIFF.
    a,b,c,d,tx,ty=e.fullres.ORIENT.get(orientation,e.fullres.ORIENT[1])
    ra,rb,rc,rd,rx,ry=e.fullres.ORIENT[{0:1,90:6,180:3,270:8}[angle%360]]
    x,y,r,bottom=crop
    points=[]
    for u,v in ((x,1-y),(r,1-bottom)):
        su=ra*(u-rx)+rb*(v-ry)
        sv=rc*(u-rx)+rd*(v-ry)
        points.append((a*(su-tx)+b*(sv-ty),1-(c*(su-tx)+d*(sv-ty))))
    (x0,y0),(x1,y1)=points
    box=_bounds((im.width,im.height),(min(x0,x1),min(y0,y1),max(x0,x1),max(y0,y1)))
    x,y,r,bottom=box
    raw_size=size[::-1] if (orientation>=5)!=bool(angle%180) else size
    patch=t.strip_region(path,n,meta,box,(min(raw_size[0],r-x),min(raw_size[1],bottom-y)))
    if patch is not None:
        ops={2:Image.Transpose.FLIP_LEFT_RIGHT,3:Image.Transpose.ROTATE_180,4:Image.Transpose.FLIP_TOP_BOTTOM,
             5:Image.Transpose.TRANSPOSE,6:Image.Transpose.ROTATE_270,7:Image.Transpose.TRANSVERSE,8:Image.Transpose.ROTATE_90}
        if orientation in ops: patch=patch.transpose(ops[orientation])
        if angle: patch=patch.rotate(-angle,expand=True)
        if meta.icc: patch.info['icc_profile']=meta.icc
        return patch
    im=im.crop(x,y,r-x,bottom-y)
    size=raw_size
    channels={'CMYK':4,'Gray':1,'RGB':3}[meta.model]
    if im.bands>channels:
        alpha=t._extra(path,n,channels)
        base=im.extract_band(0,n=channels)
        im=base.bandjoin(im[alpha]) if alpha is not None and alpha<im.bands else base
    if im.interpretation in ('scrgb','lab','labs','lch','xyz','yxy','hsv'):
        im=im.colourspace('srgb')
    if im.width>size[0] or im.height>size[1]:
        im=im.resize(min(1.,size[0]/im.width),vscale=min(1.,size[1]/im.height),kernel='lanczos3')
    if im.format=='ushort':
        im=im.cast('uchar',shift=True)
    elif im.format in ('float','double'):
        im=(im*255).cast('uchar')
    elif im.format!='uchar':
        im=im.cast('uchar')
    if im.bands==5 and meta.model=='CMYK':
        im=im.flatten(background=[0,0,0,0])
    mode={1:'L',2:'LA',3:'RGB',4:'CMYK' if meta.model=='CMYK' else 'RGBA'}[im.bands]
    result=Image.frombytes(mode,(im.width,im.height),bytes(im.write_to_memory()))
    ops={2:Image.Transpose.FLIP_LEFT_RIGHT,3:Image.Transpose.ROTATE_180,4:Image.Transpose.FLIP_TOP_BOTTOM,
         5:Image.Transpose.TRANSPOSE,6:Image.Transpose.ROTATE_270,7:Image.Transpose.TRANSVERSE,8:Image.Transpose.ROTATE_90}
    if orientation in ops: result=result.transpose(ops[orientation])
    if angle: result=result.rotate(-angle,expand=True)
    if meta.icc:
        result.info['icc_profile']=meta.icc
    return result


@lru_cache(maxsize=5)
def _detail(key, crop, size):
    path,stamp,n,angle,pdf,_,_,_,color=key
    if pdf:
        image=_pdf(path,n,angle,crop,size)
    elif e.tiffio.matches(path):
        image=_tiff(path,n,angle,crop,size)
    else:
        with Image.open(path,formats=e.IMAGE_TYPES) as source:
            source.seek(n)
            if source.format=='JPEG':
                x,y,r,b=crop
                target=(round(size[0]/(r-x)),round(size[1]/(b-y)))
                if bool(angle%180)!=bool(source.getexif().get(274,1)>=5):
                    target=target[::-1]
                source.draft(None,target)
            ImageOps.exif_transpose(source,in_place=True)
            turned=source.rotate(-angle,expand=True) if angle else source
            image=turned.crop(_bounds(turned.size,crop))
    if image.size!=size:
        image=image.resize(size,Image.Resampling.LANCZOS)
    if color=='CMYK' or (color=='auto' and image.mode=='CMYK'):
        image=e.convert(image,'CMYK')
    return e.convert(image,'RGB')


def _axis(origin,length,bleed,start,end,res):
    """Visible intervals in output pixels and normalized item coordinates."""
    scale=res/(end-start)
    for a,b,u,v in ((-bleed,0,bleed/length,0),(0,length,0,1),(length,length+bleed,1,1-bleed/length)):
        a,b=a+origin,b+origin
        lo,hi=max(a,start),min(b,end)
        i,j=round((lo-start)*scale),round((hi-start)*scale)
        if i>=j or lo>=hi:
            continue
        u0=u+(v-u)*(lo-a)/(b-a)
        u1=u+(v-u)*(hi-a)/(b-a)
        yield i,j,min(u0,u1),max(u0,u1),u1<u0


def _draw(canvas,key,original,view,box,bleed,detail,patches):
    x,y,w,h=box
    left,top,right,bottom=view
    xs=list(_axis(x,w,bleed,left,right,canvas.width))
    ys=list(_axis(y,h,bleed,top,bottom,canvas.height))
    if not xs or not ys:
        return
    if detail:
        ow,oh=original[::-1] if key[3]%180 else original
        tw,th,dw,dh=e.Options('PDF',key[8],key[5],key[6],key[7],0).geometry(ow,oh)
        sx,sy=dw/tw,dh/th
    for a,b,x0,x1,flipx in xs:
        for c,d,y0,y1,flipy in ys:
            if detail:
                # The source fits inside the trim rectangle before hems enlarge it.
                ix,iy=(1-sx)/2,(1-sy)/2
                u,v=max(ix,x0),max(iy,y0)
                r,s=min(ix+sx,x1),min(iy+sy,y1)
                if u>=r or v>=s:
                    continue
                xscale,yscale=(b-a)/(x1-x0),(d-c)/(y1-y0)
                i,j=round((u-x0)*xscale),round((r-x0)*xscale)
                k,l=round((v-y0)*yscale),round((s-y0)*yscale)
                if i>=j or k>=l:
                    continue
                crop=((u-ix)/sx,(v-iy)/sy,(r-ix)/sx,(s-iy)/sy)
                patch=_detail(key,crop,(j-i,l-k))
                dx,dy=(b-j if flipx else a+i),(d-l if flipy else c+k)
            else:
                # Rasterize identical slots once per proof (normally at most
                # four pixel sizes due to rounding). Do not retain source files.
                cachekey=(key,b-a,d-c,x0,y0,x1,y1)
                patch=patches.get(cachekey)
                if patch is None:
                    thumb=p.preview_raster(*key)
                    crop=(max(0,x0*thumb.width),max(0,y0*thumb.height),
                          min(thumb.width,x1*thumb.width),min(thumb.height,y1*thumb.height))
                    patch=thumb.resize((b-a,d-c),Image.Resampling.BILINEAR,box=crop)
                    if len(patches)<128: patches[cachekey]=patch
                dx,dy=a,c
            if flipx:
                patch=ImageOps.mirror(patch)
            if flipy:
                patch=ImageOps.flip(patch)
            canvas.paste(patch,(dx,dy))


@lru_cache(maxsize=4)
def _background(records,view,size,bleed,detail):
    # No marks in this key: toggling eyes, moving a hole and changing cut
    # settings reuse the already composed print. Repositioning reuses thumbnails.
    canvas=Image.new('RGB',size,'white')
    patches={}
    for key,original,box in records:
        _draw(canvas,key,original,view,box,bleed,detail,patches)
    return canvas


def render(sheet,opt,tile=None):
    w,h=sheet.width,sheet.height
    if tile:
        x,y,a,b,pw,ph=map(float,tile.split(':'))
        view=(x*w,y*h,min(1,x+a)*w,min(1,y+b)*h)
        size=(max(1,min(1750,int(pw))),max(1,min(1200,int(ph))))
    else:
        view=(0,0,w,h)
        size=e.pixel_size(w,h,1350/max(w,h))
    sx,sy=size[0]/(view[2]-view[0]),size[1]/(view[3]-view[1])
    records=[]
    stamps={}
    commands=[]
    for item in sheet.pieces:
        src,n=item.source,item.index
        local=src.settings or opt
        if (item.x>view[2] or item.y>view[3] or item.x+item.size[0]<view[0] or item.y+item.size[1]<view[1]) and local.cfg['mode']!='grid':
            continue
        if src.path not in stamps: stamps[src.path]=src.path.stat().st_mtime_ns
        key=(src.path,stamps[src.path],n,src.angle(n),src.pdf,local.width,local.height,local.fit,local.color)
        box=item.x+item.margins[0],item.y+item.margins[1],item.width,item.height
        records.append((key,item.original,box))
        for _,cmd in p.markings(item,local,sheet.bleed,opt.cfg,1.35/min(sx,sy)):
            commands.append('q '+cmd+' Q')
    background=_background(tuple(records),view,size,sheet.bleed,bool(tile))
    if any(item.creep for item in sheet.pieces):
        image=background.copy()
        for item in sheet.pieces:
            left=round(item.x*sx)
            right=round((item.x+item.width)*sx)
            delta=round(item.creep*sx)
            if not delta:continue
            image.paste('white',(left,0,right,size[1]))
            a,b=max(left,left-delta),min(right,right-delta)
            if b>a:image.paste(background.crop((a,0,b,size[1])),(a+delta,0))
        background=image
    if not commands:
        return background
    # Use the same vector marks as the print job, with a transparent background.
    writer=PdfWriter()
    page=writer.add_blank_page(width=size[0],height=size[1])
    transform=f'q {sx} 0 0 {-sy} {-view[0]*sx} {view[3]*sy} cm\n'
    page[NameObject('/Contents')]=e.pdf_stream(writer,p.pdf_numbers(transform+'\n'.join(commands)+'\nQ'))
    stream=io.BytesIO()
    writer.write(stream)
    image=background.copy()
    with pdfium.PdfDocument(stream.getvalue()) as pdf:
        page=pdf[0]
        bitmap=page.render(fill_color=(0,0,0,0))
        try:
            overlay=bitmap.to_pil()
            image.paste(overlay,(0,0),overlay)
        finally:
            bitmap.close()
            page.close()
    return image
