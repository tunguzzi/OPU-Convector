"""Run with bash wine.sh runtime/python.exe -X utf8 -B -u qa/ink.py."""
import sys
import io
import base64
from pathlib import Path
import tempfile
from array import array
from random import Random

sys.path.insert(0, 'runtime')
import engine as e
import ink
from PIL import Image
v = ink.tiffio._library()

def src(file, pages='0', angle=0):
    return e.pack(str(file))+(':PDF:' if file.suffix=='.pdf' else ':TIFF:')+pages+':1:'+str(angle)


def view(source, limit=280, dpi=300):
    return e.handle(['ink','view',source,str(limit),str(dpi)])


def save(source, report, dest, limit=280, dpi=300):
    return e.handle(['ink','save',source,str(limit),str(dpi),e.pack(str(dest)), report[0]])


def visible(pack):
    return Image.open(io.BytesIO(base64.b64decode(pack)))


rng = Random(43)
for depth, top, fmt in ((8,255,'uchar'),(16,65535,'ushort')):
    code = 'B' if depth == 8 else 'H'
    data = array(code, (rng.randrange(top+1) for _ in range(6*50000)))
    raster = v.Image.new_from_memory(data.tobytes(),250,200,6,fmt)
    for pct in (100,147,252,285,300,399,400):
        cap = pct*top//100
        out = array(code, bytes(ink._limit(raster, cap).write_to_memory()))
        for i in range(0,len(data),6):
            before, after = data[i:i+6], out[i:i+6]
            assert before[3:] == after[3:]
            assert sum(after[:4]) == min(cap,sum(before[:4])), (cap,before,after)
            if sum(before[:4])<=cap:assert before==after
    print('K and both extra bands unchanged;', depth, 'bit channel limits OK')


with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    pix = Image.new('CMYK', (1800,900), (240,255,190,255))
    pix.paste((21,35,22,10),(0,0,900,900))
    inp=root/'тест.tif'
    pix.save(inp, dpi=(400,200), icc_profile=e.PROFILE['CMYK'])
    original = inp.read_bytes()
    item = src(inp)
    data = view(item)
    assert int(data[6]) == 900*900
    assert len(data)==15
    assert visible(data[8]).size==(900,900)
    assert visible(data[14]).size==(900,900)
    assert visible(data[8]).getpixel((888,100))[0] > 220
    assert visible(data[8]).getpixel((888,100))[1] < 60
    assert visible(data[14]).getpixel((500,100)) == 0
    assert visible(data[14]).getpixel((55,100)) == 245
    dst = root/'копия.tif'
    assert save(item,data,dst)==[1]
    with Image.open(dst) as out:
        assert out.mode=='CMYK' and out.size == pix.size
        assert out.getpixel((789,100)) == (21,35,22,10)
        assert out.getpixel((1500,100))[3]==255
        assert sum(out.getpixel((1500,100)))==714
        assert out.info['icc_profile']==e.PROFILE['CMYK']
        assert out.info['dpi']==(400,200)
    assert view(src(dst))[6]=='0'
    try:save(item,data,inp)
    except ValueError:pass
    else:raise AssertionError
    assert original==inp.read_bytes()
    try:save(item,['stale'],dst)
    except ValueError:pass
    else:raise AssertionError('Modified input accepted')
    assert save(src(inp,angle=90),view(src(inp,angle=90)),dst)==[1]
    with Image.open(dst) as out:
        assert out.size==pix.size[::-1] and out.info['dpi']==(200,400)
    print('Mask count, underlying channels, rotated anisotropic size, ICC and immutable input OK')
    native = v.Image.black(40,40,bands=6).cast('ushort').new_from_image([65535,65535,65535,65535,33000,10000])
    extra = root/'extra.tif'
    with extra.open('wb') as f:
        ink.bitmapexport._Tiff(f,False).append(native,'CMYK',4,e.PROFILE['CMYK'])
    data = view(src(extra))
    assert len(data)==17
    save(src(extra),data,dst)
    out = ink.tiffio._open(dst,0)
    assert out.format=='ushort'
    pixel = out.getpoint(0,0)
    assert sum(pixel[:4])==65535*280//100 and pixel[3:]==[65535,33000,10000],pixel
    del out
    print('16-bit CMYK alpha and extra TIFF channel OK')
    # A single over-limit pixel near the last strip must survive both reductions.
    # Inputs wider than 32K force independent horizontal/vertical strip steps.
    stripe = Image.new('CMYK', (40001,69),(0,0,0,255))
    stripe.putpixel((40000,68),(255,255,255,255))
    wide=root/'полоса.tif'
    stripe.save(wide,dpi=(200,200))
    test=view(src(wide))
    assert test[6]=='1'
    assert visible(test[8]).getpixel((899,1)) == (255,31,78)
    save(src(wide),test,dst)
    with Image.open(dst) as out:
        assert out.getpixel((0,0))==(0,0,0,255)
        assert sum(out.getpixel((40000,68)))==714
    clean=view(src(dst))
    assert clean[6]=='0' and clean[9]==clean[10]
    print('Single-pixel warning, proof aspect ratio and wide-strip processing OK')
    # A branchy TAC graph directly over RGB→CMYK re-evaluates the ICC
    # transform many times. Verify each strip is materialized just once.
    rgb=src(Path('poster1.tif'))
    report=view(rgb,180)
    assert int(report[6])>0
    calls=[]
    original_limit=ink._limit
    def limit_strip(im,cap,total=None):
        calls.append(im.height)
        return original_limit(im,cap,total)
    ink._limit=limit_strip
    try:
        save(rgb,report,dst,180)
    finally:
        ink._limit=original_limit
    assert sum(calls)==960 and max(calls)<=256
    assert view(src(dst),180)[6]=='0'
    assert ink.tiffio.describe(dst).extras==(2,)
    print('RGB ICC conversion and alpha, bounded correction strips OK')
    doc = Path('tests/тест.pdf')
    report = view(src(doc),200,150)
    assert save(src(doc,'0,2'),report,dst,200,150) == [2]
    assert ink.tiffio.describe(dst).count == 2
    assert view(src(dst,'1'),200)[6]=='0'
    print('PDF rendering and selected pages OK')
    report = view(src(doc),260,400)
    assert save(src(doc),report,dst,260,400)==[1]
    assert view(src(dst),260)[6]=='0'
    print('PDF temporary raster >12MP cleanup OK')

