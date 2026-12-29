"""Read large and multichannel TIFFs without changing Pillow limits for other files."""
from dataclasses import dataclass
from functools import lru_cache
import math
import os
import struct
from pathlib import Path

from PIL import Image

HEADERS = (b'II*\0', b'MM\0*', b'II+\0', b'MM\0+')

def matches(path):
    with open(path, 'rb') as f:
        return f.read(4) in HEADERS


@dataclass(frozen=True)
class Page:
    width: int
    height: int
    count: int
    model: str
    dpi: tuple
    icc: bytes
    stream: bool
    extras: tuple = ()
    layers: bool = False
    bits: int = 8

    @property
    def mm(self):
        x, y = self.dpi or (96, 96)
        return self.width*25.4/x, self.height*25.4/y


def resolution(pair, rotated):
    if not pair or len(pair)<2:
        return ()
    dpi = tuple(float(n) if 5<=float(n)<=12000 else 96. for n in pair[:2])
    return dpi[::-1] if rotated else dpi


@lru_cache(maxsize=1)
def _library():
    os.environ.setdefault("VIPS_CONCURRENCY","3")
    import pyvips
    # Inputs can be replaced while the app runs. Never lock the original on disk.
    pyvips.cache_set_max(0)
    return pyvips


# Inspect only the few required fields. Pillow reads private values eagerly,
# including entire Photoshop layers that can exceed the size of the print image.
# Entries contain offsets relative to the file, including for BigTIFF (64 bit).
_WIDTHS={1:1,2:1,3:2,4:4,5:8,7:1,16:8}
_PRIVATE={700,33723,34377,37724}
_FIELDS={256,257,258,259,262,266,273,274,277,278,279,282,283,284,296,317,332,338,339}
@lru_cache(maxsize=32)
def _directory(path,stamp,length,index):
    fields={}
    patches=[]
    with open(path,'rb') as f:
        header=f.read(16)
        if header[:4] not in HEADERS:
            raise ValueError('Неверная сигнатура TIFF.')
        order='<' if header[:2]==b'II' else '>'
        big=header[:4] in HEADERS[2:]
        off=struct.Struct(order+('Q' if big else 'I'))
        count=off if big else struct.Struct(order+'H')
        entry=struct.Struct(order+('HHQ8s' if big else 'HHI4s'))
        offset=off.unpack_from(header,off.size)[0]
        if index<0: raise ValueError('Неверный номер страницы TIFF.')
        for i in range(index+1):
            if not offset or offset+count.size>length:
                raise ValueError('Не найдена таблица страницы TIFF.')
            f.seek(offset)
            num=count.unpack(f.read(count.size))[0]
            start=f.tell()
            if num>65535 or start+num*entry.size+off.size>length:
                raise ValueError('Повреждена таблица страницы TIFF.')
            entries=f.read(num*entry.size)
            offset=off.unpack(f.read(off.size))[0]
            for j,(tag,kind,n,raw) in enumerate(entry.iter_unpack(entries)):
                size=n*_WIDTHS.get(kind,0)
                inline=start+j*entry.size+entry.size-off.size
                if tag in _PRIVATE and size>8*1024**2:
                    # The editor blob is not used to print the composite.
                    # Replace only the reader's view with a single inline zero.
                    patches.append((start+j*entry.size+4,off.pack(1)+bytes(off.size)))
                if i==index and (tag in _FIELDS or tag==37724):
                    fields[tag]=(kind,n,inline if size<=off.size else off.unpack(raw)[0])
        values={}
        for tag,(kind,n,position) in fields.items():
            if tag in (273,279,37724) or not 1<=n<=256: continue
            fmt={1:'B',3:'H',4:'I',5:'II',16:'Q'}.get(kind)
            if not fmt or position+n*_WIDTHS[kind]>length: continue
            f.seek(position)
            value=struct.unpack(order+fmt*n,f.read(n*_WIDTHS[kind]))
            if kind==5:
                if n!=1 or not value[1]: continue
                value=(value[0]/value[1],)
            values[tag]=value if tag in (258,338,339) else value[0]
    return values,fields,order,patches,big


def _tags(path,index):
    st=os.stat(path)
    try:
        return _directory(path,st.st_mtime_ns,st.st_size,index)
    except (struct.error,OverflowError) as err:
        raise ValueError('Заголовок TIFF неполный или повреждён.') from err


def _open(path,index,access='sequential'):
    vips=_library()
    patches=_tags(path,index)[3]
    opts=dict(page=index,n=1,access=access,fail_on='error')
    if not patches:
        return vips.Image.tiffload(str(path),**opts)
    # Large private fields can exceed libtiff's limits. Serve an in-memory
    # overlay of their directory entries without editing or copying the file.
    f=open(path,'rb')
    def read(n):
        pos=f.tell()
        buf=f.read(n)
        for start,value in patches:
            a=max(pos,start)
            b=min(pos+len(buf),start+len(value))
            if a<b:
                buf=buf[:a-pos]+value[a-start:b-start]+buf[b-pos:]
        return buf
    source=vips.SourceCustom()
    source.on_read(read)
    source.on_seek(f.seek)
    try:
        im=vips.Image.tiffload_source(source,**opts)
    except Exception:
        f.close()
        raise
    im._references.append(source)
    return im


def _extra(path,index,channels):
    """Distinguish a transparency channel from an unspecified printing plate."""
    for i,kind in enumerate(_tags(path,index)[0].get(338,())):
        if kind in (1,2): return channels+i
    return None


def _message(exc):
    detail=str(exc).lower()
    if isinstance(exc,MemoryError) or 'out of memory' in detail or 'alloc' in detail:
        return 'Недостаточно памяти для декодирования. Пересохраните TIFF полосами или плитками.'
    if 'compress' in detail or 'codec' in detail or 'predictor' in detail:
        return 'Неподдерживаемое или повреждённое сжатие TIFF. Попробуйте LZW, ZIP или без сжатия.'
    if 'page' in detail or 'directory' in detail or 'ifd' in detail:
        return 'Не удалось прочитать таблицу страницы. Проверьте полноту копии TIFF.'
    if 'permission' in detail or 'access denied' in detail: return 'Нет прав для чтения файла.'
    if 'disk' in detail or 'space' in detail: return 'Недостаточно свободного места для обработки.'
    return 'Данные TIFF повреждены или используют неподдерживаемый тип каналов.'


def describe(path,index=0):
    path=Path(path)
    st=path.stat()
    return _description(path,st.st_mtime_ns,st.st_size,index)


@lru_cache(maxsize=24)
def _description(path,stamp,length,index):
    tags,fields,_,patches,big=_tags(path,index)
    unit=tags.get(296,2)
    dpi=()
    if unit in (2,3) and 282 in tags and 283 in tags:
        scale=2.54 if unit==3 else 1.
        dpi=resolution((tags[282]*scale,tags[283]*scale),tags.get(274) in (5,6,7,8))
    bits=tags.get(258,(1,))[0]
    extras=tags.get(338,())
    layers=37724 in fields
    samples=tags.get(277,1)
    if not extras and samples>{2:3,5:4,0:1,1:1}.get(tags.get(262),samples):
        extras=(0,)*min(256,samples-{2:3,5:4,0:1,1:1}[tags[262]])
    # Never ask Pillow to decode a huge directory before selecting a loader.
    if (length<256*1024**2 and not patches and not big and tags.get(274,1)==1
            and 0<tags.get(256,0)*tags.get(257,0)<=40000000
            and samples<=4 and bits<=8 and tags.get(339,(1,))[0]==1):
        try:
            with Image.open(path,formats=['TIFF']) as im:
                im.seek(index)
                model='CMYK' if im.mode=='CMYK' else 'Gray' if im.mode in ('1','L','LA') else 'RGB'
                wh=im.size
                icc=im.info.get('icc_profile')
                count=im.n_frames if index==0 else 0
                return Page(*wh,count,model,dpi,icc,False,extras,layers,bits)
        except (OSError,ValueError,SyntaxError,KeyError,TypeError,OverflowError,Image.DecompressionBombError):
            pass
    try:
        im=_open(path,index)
        w,h=im.width,im.height
        rotate=im.get('orientation') in (5,6,7,8) if im.get_typeof('orientation') else False
        if rotate: w,h=h,w
        model='CMYK' if im.interpretation=='cmyk' else 'Gray' if im.interpretation in ('b-w','grey16') else 'RGB'
        icc=im.get('icc-profile-data') if im.get_typeof('icc-profile-data') else None
        return Page(w,h,im.get_n_pages(),model,dpi,icc,True,extras,layers,bits)
    except Exception as exc:
        raise ValueError(f'Страница {index+1}. '+_message(exc)) from exc


def _quick_preview(path,index,meta,limit):
    """Sample uncompressed rows without decoding the rest of the file."""
    scale=limit/max(meta.width,meta.height)
    if scale>=.25:return None
    size=max(1,round(meta.width*scale)),max(1,round(meta.height*scale))
    box=0,0,meta.width,meta.height
    tags=_tags(path,index)[0]
    if tags.get(274,1)!=1: return None
    return strip_region(path,index,meta,box,size)


def strip_region(path,index,meta,box,size):
    """Read only the required part of each plain RGB or CMYK scanline."""
    tags,fields,order,_,_=_tags(path,index)
    channels={'CMYK':4,'RGB':3}.get(meta.model)
    if (not channels or tags.get(262)!={3:2,4:5}[channels] or tags.get(277)!=channels
        or tags.get(258)!=(8,)*channels or tags.get(259,1)!=1
        or tags.get(284,1)!=1 or tags.get(317,1)!=1 or tags.get(266,1)!=1
        or tags.get(332,1)!=1 or any(n!=1 for n in tags.get(339,()))
        or 273 not in fields or 279 not in fields):
        return None
    raw_w,raw_h=tags[256],tags[257]
    x0,y0,x1,y1=box
    w,h=size
    rps=tags.get(278,raw_h)
    if rps<1 or raw_w>1000000:return None
    stride=raw_w*channels
    result=Image.new(meta.model,(w,h))
    with open(path,'rb') as f:
        def array(tag,i):
            kind,n,pos=fields[tag]
            if kind not in (3,4,16) or i>=n:raise ValueError('Недостаточно полос TIFF.')
            fmt=struct.Struct(order+{3:'H',4:'I',16:'Q'}[kind])
            f.seek(pos+i*fmt.size)
            return fmt.unpack(f.read(fmt.size))[0]
        last=-1
        for y in range(h):
            row=y0+(2*y+1)*(y1-y0)//(2*h)
            strip,iy=divmod(row,rps)
            if strip!=last:
                offset=array(273,strip)
                length=array(279,strip)
                if not offset or not length:return None
                last=strip
            if iy*stride+x1*channels>length:return None
            f.seek(offset+iy*stride+x0*channels)
            line=Image.frombytes(meta.model,(x1-x0,1),f.read((x1-x0)*channels))
            result.paste(line.resize((w,1),Image.Resampling.BOX),(0,y))
    return result


def _stream(path,index,meta,limit,pixels):
    im=_open(path,index)
    channels={'CMYK':4,'Gray':1,'RGB':3}[meta.model]
    alpha=_extra(path,index,channels) if im.bands>channels else None
    if im.bands>channels:
        if alpha is not None and alpha<im.bands:
            if alpha!=channels or im.bands!=channels+1:
                im=im.extract_band(0,n=channels).bandjoin(im[alpha])
        else:
            im=im.extract_band(0,n=channels)
    if im.interpretation in ('scrgb','lab','labs','lch','xyz','yxy','hsv'):
        im=im.colourspace('srgb')
    factor=min(1.,limit/max(im.width,im.height),math.sqrt(pixels/(im.width*im.height)))
    if factor<1:
        im=im.resize(factor,kernel='lanczos3')
    if im.format=='ushort':
        im=im.cast('uchar',shift=True)
    elif im.format in ('float','double'):
        im=(im*255).cast('uchar')
    elif im.format!='uchar':
        im=im.cast('uchar')
    # A 90° turn needs the rows in a different order. Materialize only the
    # reduced preview before rotating, not the multi-gigabyte source.
    if im.get_typeof('orientation') and im.get('orientation')>2:
        im=im.copy_memory()
    im=im.autorot()
    if im.bands==5 and meta.model=='CMYK':
        # Composite over bare paper (zero ink) without discarding the K channel.
        im=im.flatten(background=[0,0,0,0])
    mode={1:'L',2:'LA',3:'RGB',4:'CMYK' if meta.model=='CMYK' else 'RGBA'}[im.bands]
    return Image.frombytes(mode,(im.width,im.height),bytes(im.write_to_memory()))


def read(path,index,limit=32000,pixels=40000000):
    meta=describe(path,index)
    if not meta.stream:
        im=None
        try:
            im=Image.open(path,formats=['TIFF'])
            im.seek(index)
            im.load()
            return im,meta.mm
        except Exception:
            if im is not None: im.close()
    try:
        im=None
        if pixels==12000000 and limit<=2048 and meta.width*meta.height>100_000_000:
            im=_quick_preview(path,index,meta,limit)
        if im is None: im=_stream(path,index,meta,limit,pixels)
    except Exception as exc:
        raise ValueError(f"Страница {index+1}. "+_message(exc)) from exc
    if meta.icc: im.info['icc_profile']=meta.icc
    im.info['dpi']=(im.width*25.4/meta.mm[0],im.height*25.4/meta.mm[1])
    return im,meta.mm

