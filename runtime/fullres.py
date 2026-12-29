"""Embed source pixels directly. PDF transforms handle sizing, clipping and rotation."""
import io
import math
import zlib
import array
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image
from pypdf.generic import ArrayObject, DictionaryObject, NameObject as Name, NumberObject as Num, StreamObject
import engine as e
import tiffio

# PDF image space has its origin at bottom left, unlike TIFF orientation tags.
ORIENT = {
    1:(1,0,0,1,0,0), 2:(-1,0,0,1,1,0), 3:(-1,0,0,-1,1,1), 4:(1,0,0,-1,0,1),
    5:(0,-1,-1,0,1,1), 6:(0,-1,1,0,0,1), 7:(0,1,1,0,0,0), 8:(0,1,-1,0,1,0)
}
CHANNELS = {'RGB':3, 'CMYK':4, 'Gray':1}

@dataclass(frozen=True)
class Raster:
    width: int
    height: int
    orientation: int
    mm: tuple
    model: str
    icc: bytes
    bits: int
    alpha: object
    extras: int
    kind: str
    floating: bool=False
    adobe: bool=False

    def pixels(self,angle):
        size = self.width,self.height
        return size[::-1] if (self.orientation>=5) != bool(angle%180) else size

def describe(src,n):
    st=src.path.stat()
    return _meta(src.path,n,st.st_size,st.st_mtime_ns)

@lru_cache(maxsize=48)
def _meta(path,n,size,stamp):
    if tiffio.matches(path):
        m=tiffio.describe(path,n)
        im=tiffio._open(path,n)
        orientation=im.get('orientation') if im.get_typeof('orientation') else 1
        color=m.model
        channels=CHANNELS[color]
        alpha=tiffio._extra(path,n,channels) if im.bands>channels else None
        if alpha is not None and alpha>=im.bands: alpha=None
        return Raster(im.width,im.height,orientation,m.mm,color,m.icc,
            16 if im.format=='ushort' else 8, alpha, max(0,im.bands-channels-int(alpha is not None)),
            'TIFF', im.format not in ('uchar','ushort'))
    with Image.open(path,formats=e.IMAGE_TYPES) as im:
        im.seek(n)
        mm=e.measure(im)
        orient=im.getexif().get(274,1)
        if orient>=5: mm=mm[::-1]
        alpha=0 if 'A' in im.getbands() or 'transparency' in im.info else None
        bits=16 if im.mode.startswith('I;16') else 8
        if im.format=='PNG':
            with path.open('rb') as raw:
                if raw.read(25)[24:25] == b'\x10': bits=16
        return Raster(*im.size,orient,mm,e.color_name(im),im.info.get('icc_profile'),
                      bits,alpha,0,im.format,False,'adobe' in im.info)

def eligible(src,opt):
    return not src.pdf and not opt.quality and not opt.trim and opt.fmt=='PDF'

def model_for(meta,opt):
    return meta.model if opt.color=='auto' else opt.color

def convert_needed(meta,opt):
    return opt.color!='auto' and (opt.color!=meta.model or
           (meta.icc and meta.icc!=e.PROFILE[opt.color]))

def _chunks(src,n,meta,opt,mask):
    """Yield scanlines in file order, independent of the orientation on paper."""
    convert=not mask and convert_needed(meta,opt)
    step=max(1,min(256,4194304//(meta.width*8)))
    def samples():
        if meta.kind=='TIFF' or (meta.kind=='PNG' and meta.bits==16):
            im=tiffio._open(src.path,n) if meta.kind=='TIFF' else tiffio._library().Image.pngload(str(src.path),access='sequential')
            if mask:
                im=im[meta.alpha if meta.kind=='TIFF' else im.bands-1]
            else:
                channels=CHANNELS[meta.model]
                if im.bands>channels: im=im.extract_band(0,n=channels)
                if im.interpretation in ('scrgb','lab','labs','lch','xyz','yxy','hsv'):
                    im=im.colourspace('srgb')
            if im.format in ('float','double'):
                im=(im*255).cast('uchar')
            elif im.format=='ushort' and convert:
                im=im.cast('uchar',shift=True)
            elif im.format not in ('uchar','ushort'):
                im=im.cast('uchar')
            if im.bands!=(1 if mask else CHANNELS[meta.model]):
                raise ValueError('Не удалось определить каналы изображения TIFF.')
            region=tiffio._library().Region.new(im)
            for y in range(0,meta.height,step):
                e.checkpoint()
                count=min(step,meta.height-y)
                yield region.fetch(0,y,meta.width,count),count
        else:
            with Image.open(src.path,formats=e.IMAGE_TYPES) as im:
                im.seek(n)
                for y in range(0,meta.height,step):
                    e.checkpoint()
                    count=min(step,meta.height-y)
                    band=im.crop((0,y,meta.width,y+count))
                    if mask: band=band.convert('RGBA').getchannel('A')
                    elif meta.bits==16:
                        if convert: band=band.point(lambda x:x*(1/256)).convert('L')
                    else: band=band.convert('L' if meta.model=='Gray' else meta.model)
                    yield band.tobytes(),count
    for data,count in samples():
        if convert:
            band=Image.frombytes('L' if meta.model=='Gray' else meta.model,(meta.width,count),bytes(data))
            if meta.icc: band.info['icc_profile']=meta.icc
            band=e.convert(band,opt.color)
            if band.mode!=opt.color: raise ValueError('Не удалось преобразовать цветовой профиль.')
            data=band.tobytes()
        elif meta.bits==16:
            words=array.array('H')
            words.frombytes(data)
            words.byteswap()
            data=words.tobytes()
        yield data

class PixelStream(StreamObject):
    # pypdf normally holds every compressed page in memory. Write direct to the
    # seekable staging file and patch the stream length once the strip is done.
    def __init__(self,src,n,parts,length,raw,**props):
        super().__init__()
        self.src,self.n,self.parts,self.length,self.raw=src,n,parts,length,raw
        self.progress_done=False
        self.progress_start=False
        for key,value in props.items(): self[Name('/'+key)]=value
    def write_to_stream(self,out):
        if self.progress_start: e.checkpoint(self.src)
        d=io.BytesIO()
        DictionaryObject.write_to_stream(self,d)
        out.write(d.getvalue()[:-2]+b'/Length ')
        pos=out.tell()
        out.write(b' '*20+b' >>\nstream\n')
        start=out.tell()
        try:
            if self.raw:
                with self.src.path.open('rb') as f:
                    for part in iter(lambda:f.read(1024*1024),b''):
                        e.checkpoint()
                        out.write(part)
            else:
                z=zlib.compressobj(3)
                total=0
                while total<self.length:
                    part=next(self.parts)
                    total+=len(part)
                    out.write(z.compress(part))
                if total!=self.length: raise ValueError("Размер данных не совпадает с заголовком.")
                out.write(z.flush())
        except InterruptedError:
            raise
        except Exception as exc:
            raise ValueError(f'{self.src.path.name} · стр. {self.n+1}. Ошибка записи изображения. {exc}') from exc
        end=out.tell()
        out.seek(pos)
        out.write(f'{end-start:20d}'.encode('ascii'))
        out.seek(end)
        out.write(b'\nendstream')
        if self.progress_done: e.checkpoint(self.src,True)

def write(writer,out):
    try:
        writer.write(out)
    finally:
        # pypdf keeps references from each object back to its writer. Close
        # generators explicitly so Windows releases the sources immediately.
        for obj in writer._objects:
            if isinstance(obj,PixelStream):
                obj.parts.close()


def add(writer,profiles,src,n,opt,form_size=None,track=True):
    m=describe(src,n)
    angle=src.angle(n)
    physical=m.mm[::-1] if angle%180 else m.mm
    w,h,dw,dh=opt.geometry(*physical)
    pw,ph=form_size or (w,h)
    unit=1 if form_size else max(1,math.ceil(max(pw,ph)/5080))
    scale=e.POINTS/unit
    dw,dh=dw*(pw/w)*scale,dh*(ph/h)*scale
    pw,ph=pw*scale,ph*scale
    page=writer.add_blank_page(width=pw,height=ph)
    if unit>1: page[Name('/UserUnit')]=Num(unit)
    writer.pdf_header='%PDF-1.7'
    model=model_for(m,opt)
    icc=(m.icc if opt.color=='auto' else None) or e.PROFILE.get(model)
    if icc:
        key=model,icc
        if key not in profiles: profiles[key]=e.pdf_stream(writer,icc,N=Num(CHANNELS[model]))
        space=ArrayObject([Name('/ICCBased'),profiles[key]])
    else: space=Name('/DeviceGray')
    objs=DictionaryObject()
    page[Name('/Resources')]=DictionaryObject({Name('/XObject'):objs})
    def cm(values): return ' '.join(f'{v:.10f}' for v in values)+' cm'
    cmds=['q',cm((dw,0,0,dh,(pw-dw)/2,(ph-dh)/2)),cm(ORIENT[{0:1,90:6,180:3,270:8}[angle%360]]),cm(ORIENT.get(m.orientation,ORIENT[1]))]
    raw=m.kind=='JPEG' and not convert_needed(m,opt)
    parts=_chunks(src,n,m,opt,False)
    alpha=_chunks(src,n,m,opt,True) if m.alpha is not None else None
    depth=8 if convert_needed(m,opt) else m.bits
    stride=m.width*CHANNELS[model]*(depth//8)
    step=max(1,min(256,4194304//(m.width*8)))
    # Bound decoded object sizes for RIPs/readers with 32-bit image buffers.
    rows=m.height if raw or stride*m.height<=768*1024**2 else max(1,(128*1024**2)//stride//step)*step
    for top in range(0,m.height,rows):
        count=min(rows,m.height-top)
        base=dict(Type=Name('/XObject'),Subtype=Name('/Image'),Width=Num(m.width),Height=Num(count))
        extra={}
        if alpha is not None:
            mask=PixelStream(src,n,alpha,count*m.width*(m.bits//8),False,**base,
                  ColorSpace=Name('/DeviceGray'),BitsPerComponent=Num(m.bits),Filter=Name('/FlateDecode'))
            mask.progress_start=track and top==0
            extra['SMask']=writer._add_object(mask)
        if raw and model=='CMYK' and m.adobe:
            extra['Decode']=ArrayObject([Num(x) for x in [1,0]*4])
        obj=PixelStream(src,n,parts,count*stride,raw,**base,ColorSpace=space,BitsPerComponent=Num(depth),
                        Filter=Name('/DCTDecode' if raw else '/FlateDecode'),**extra)
        obj.progress_start=track and top==0 and alpha is None
        obj.progress_done=track and top+count==m.height
        name=Name(f'/Image{len(objs)+1}')
        objs[name]=writer._add_object(obj)
        cmds+=['q',cm((1,0,0,count/m.height,0,(m.height-top-count)/m.height)),f'{name} Do Q']
    cmds.append('Q')
    page[Name('/Contents')]=e.pdf_stream(writer,('\n'.join(cmds)+'\n').encode('ascii'))

