"""Black vector cutting paths from the visible outside edges of a placed design."""
from functools import lru_cache
import math
import re

from PIL import Image, ImageChops, ImageDraw, ImageOps
import pypdfium2 as pdfium

import engine as e

# No native tracing library is needed by the portable Windows build. Trace the
# source once, not the JPEG preview or the result with crop marks already added.
LIMIT = 3072


def _mask(image,lossy=False):
    if 'A' in image.getbands() or 'transparency' in image.info:
        alpha=image.convert('RGBA').getchannel('A')
        low,high=alpha.getextrema()
        if low < high:
            return alpha.point(lambda a: 255 if a>=high/2 else 0)
    # Opaque pages may have a white border, including near-white JPEG noise.
    r,g,b=image.convert('RGB').split()
    dark=ImageChops.darker(ImageChops.darker(r,g),b)
    threshold=247
    if lossy:
        # Chroma subsampling creates isolated coloured flecks around the edge.
        # Increase sensitivity for light subjects on white.
        threshold=max(190,min(247,(dark.getextrema()[0]+255)//2))
    return dark.point(lambda value: 255 if value<threshold else 0)


@lru_cache(maxsize=2)
def _source(path,stamp,index,angle,pdf):
    if pdf:
        with pdfium.PdfDocument(path) as doc:
            page=doc[index]
            pw,ph=page.get_size()
            bitmap=page.render(scale=LIMIT/max(pw,ph),rotation=angle,draw_annots=True,
                               fill_color=(0,0,0,0))
            try:
                mask=_mask(bitmap.to_pil(),True)
            finally:
                bitmap.close()
                page.close()
        if angle%180:
            pw,ph=ph,pw
        unit=e.pdf_unit(path,index)
        return mask,pw*unit/e.POINTS,ph*unit/e.POINTS
    if e.tiffio.matches(path):
        image,(pw,ph)=e.tiffio.read(path,index,LIMIT,LIMIT*LIMIT)
    else:
        image=Image.open(path,formats=e.IMAGE_TYPES)
    with image:
        if image.format not in ('TIFF',None):
            image.seek(index)
            image.load()
            ImageOps.exif_transpose(image,in_place=True)
            pw,ph=e.measure(image)
        image.thumbnail((LIMIT,LIMIT),Image.Resampling.BILINEAR)
        mask=_mask(image,image.format in ('JPEG','WEBP'))
    if angle:
        mask=mask.rotate(-angle,expand=True)
        if angle%180:
            pw,ph=ph,pw
    return mask,pw,ph


class _Dense(Exception):
    pass


def _boundaries(mask):
    """Walk grid edges with the filled pixel to the right, one outer ring per island."""
    padded=ImageOps.expand(mask,1,fill=0)
    data=padded.tobytes()
    width=padded.width
    step=(1,width,-1,-width)
    right_cell=(0,-1,-width-1,-width)
    covered=Image.new("1",padded.size)
    fill=ImageDraw.Draw(covered)
    seen=set()
    budget=160000
    for hit in re.finditer(b'\x00\xff',data):
        cell=hit.start()+1
        if cell in seen or covered.getpixel((cell%width,cell//width)):
            continue
        # A run starts at a left edge. Travel upward and take the rightmost
        # available turn. Corner-touching islands stay independent.
        start=cell+width
        v,d=start,3
        ring=[]
        while True:
            budget-=1
            if budget<0:
                raise _Dense()
            v+=step[d]
            if d==3:
                seen.add(v)
            turn=(d+1)%4
            if data[v+right_cell[d]]:
                turn=(d-1)%4 if data[v+right_cell[(d-1)%4]] else d
            if d!=turn:
                ring.append((v%width,v//width))
            d=turn
            if v==start and d==3:
                break
        # Inner holes should not be cut. Ignore small isolated dust pixels.
        area=sum(x*y1-x1*y for (x,y),(x1,y1) in zip(ring,ring[1:]+ring[:1]))
        if area>=8:
            fill.polygon(ring,fill=1)
            yield [(x-1,y-1) for x,y in ring]


def _simplify(points):
    """Reduce sample staircases while retaining corners."""
    if len(points)<7:
        return points
    points=points+[points[0]]
    split=len(points)//2
    keep={0,split}
    stack=[(0,split),(split,len(points)-1)]
    while stack:
        a,b=stack.pop()
        x,y=points[a]
        dx,dy=points[b][0]-x,points[b][1]-y
        best=1.35*math.hypot(dx,dy)
        pivot=None
        for i in range(a+1,b):
            px,py=points[i]
            dist=abs(dx*(py-y)-dy*(px-x))
            if dist>best:
                pivot,best=i,dist
        if pivot is not None:
            keep.add(pivot)
            stack.extend(((a,pivot),(pivot,b)))
    return [points[i] for i in sorted(keep)]


def _ellipse(points):
    """Recognise round labels and use smooth cubic curves instead of pixel stairs."""
    if len(points)<24:
        return None
    xs,ys=zip(*points)
    cx,cy=(max(xs)+min(xs))/2,(max(ys)+min(ys))/2
    rx,ry=max(xs)-cx,max(ys)-cy
    if min(rx,ry)<6:
        return None
    tolerance=max(.004,1.35/min(rx,ry))
    if any(abs(math.hypot((x-cx)/rx,(y-cy)/ry)-1)>tolerance for x,y in points):
        return None
    return cx,cy,rx,ry


def _path(ring,pt):
    ellipse=_ellipse(ring)
    if ellipse is not None:
        cx,cy,rx,ry=ellipse
        angle=math.pi/4
        k=4/3*math.tan(angle/4)
        commands=[pt(cx+rx,cy)+' m']
        for j in range(8):
            c,s=math.cos(j*angle),math.sin(j*angle)
            u,v=math.cos((j+1)*angle),math.sin((j+1)*angle)
            commands.append(' '.join((pt(cx+rx*(c-k*s),cy+ry*(s+k*c)),
                                      pt(cx+rx*(u+k*v),cy+ry*(v-k*u)),
                                      pt(cx+rx*u,cy+ry*v),'c')))
        return ' '.join(commands)+' h S'
    poly=_simplify(ring)
    return pt(*poly[0])+' m '+' '.join(pt(*xy)+' l' for xy in poly[1:])+' h S'


@lru_cache(maxsize=24)
def trace(path,stamp,index,angle,pdf,width,height,fit,out_w,out_h):
    """Result coordinates in mm within artwork, before sheet translation."""
    mask,pw,ph=_source(path,stamp,index,angle,pdf)
    w,h,dw,dh=e.Options('PDF','auto',width,height,fit,0).geometry(pw,ph)
    cw,ch=min(1,w/dw),min(1,h/dh)
    if cw<1 or ch<1:
        # Match the centre crop used for Fill and Actual size.
        mw,mh=max(1,round(mask.width*cw)),max(1,round(mask.height*ch))
        l,t=(mask.width-mw)//2,(mask.height-mh)//2
        mask=mask.crop((l,t,l+mw,t+mh))
    span_w,span_h=min(1,dw/w)*out_w,min(1,dh/h)*out_h
    x0,y0=(out_w-span_w)/2,(out_h-span_h)/2
    rect=f'{x0} {y0} {span_w} {span_h} re S'
    low,high=mask.getextrema()
    if low==high:
        return rect
    while True:
        e.checkpoint()
        try:
            def pt(x,y):
                return f'{x0+x*span_w/mask.width:.5f} {y0+y*span_h/mask.height:.5f}'
            return ' '.join(_path(ring,pt) for ring in _boundaries(mask)) or rect
        except _Dense:
            # Fine photographic noise can create millions of edges. Reduce
            # sample density before retrying instead of retaining a huge graph.
            size=max(1,mask.width//2),max(1,mask.height//2)
            mask=mask.resize(size,Image.Resampling.BOX).point(lambda v: 255 if v>=128 else 0)

