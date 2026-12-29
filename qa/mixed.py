"""Digital press proof, exact mixed copy counts and corrected reverse-side positions."""
from collections import Counter
import io
from pathlib import Path
from dataclasses import replace
from tempfile import TemporaryDirectory
import sys
import random
from base64 import b64decode
sys.path.insert(0,'runtime')
import engine as e,production as p,imposition as i,mixed
from PIL import Image
from pypdf import PdfReader

source=e.Source(Path('tests/тест.pdf'),[0,1],True,'1')
other=e.Source(Path('poster1.tif'),[0],False,'2')
opts=e.Options.parse('PDF,auto,0,0,fit,0,0,0,0;mode=grid;press=mixed;sheetW=320;sheetH=450;gap=5;bleed=2;marks=1;margin=3;threshold=300;item0=13:90:50:fit:auto;item1=7:100:145:fit:auto')
def inside(pages,m,g,b):
    for sheet in pages:
        for index,a in enumerate(sheet.pieces):
            assert min(a.x,a.y,sheet.width-a.x-a.width,sheet.height-a.y-a.height)>=m+b-1e-6
            for z in sheet.pieces[:index]:
                assert max(a.x-z.x-z.width,z.x-a.x-a.width,a.y-z.y-z.height,z.y-a.y-a.height)>=2*b+g-1e-6

sheets,_,warnings,(_,total,count,_,quantities)=i.layout([source,other],opts)
assert total==len(sheets)>1 and count==33
assert Counter(item.key for s in sheets for item in s.pieces)=={'1_0':13,'1_1':13,'2_0':7}
inside(sheets,5,5,2)
assert any(len({q.source.key for q in sheet.pieces})>1 for sheet in sheets)
for k in range(total):
    cfg=dict(opts.cfg,proofSide=str(k))
    display=p.report('preview',[source,other],replace(opts,cfg=cfg))
    assert int(display[1])==total and str(len(sheets[k].pieces)) in display[3]
    assert Image.open(io.BytesIO(b64decode(display[0]))).height==1350
assert p.report('check',[source,other],opts)[0]=='1'
with TemporaryDirectory(dir='qa') as td:
    dest=Path(td)/'mixed.pdf'
    e.export([source,other],opts,'merge',dest,False)
    loaded=PdfReader(dest)
    assert len(loaded.pages)==total
    obj=set()
    for k,page in enumerate(loaded.pages):
        assert abs(float(page.mediabox.width)*25.4/72-320)<.01
        assert abs(float(page.mediabox.height)*25.4/72-450)<.01
        assert page.get_contents().get_data().count(b' Do Q')==9*len(sheets[k].pieces)
        obj.update(ref.idnum for ref in page['/Resources']['/XObject'].values())
    assert len(obj)==3
    assert {str(layer.get_object()['/Name']) for layer in loaded.trailer['/Root']['/OCProperties']['/OCGs']}=={'Метки реза'}
for bad in [dict(item0="10000:1:1:fit:auto"),dict(item1="1:314:442:fit:auto"),dict(gap='3'),dict(sheetW='210')]:
    try:i.layout([source,other],replace(opts,cfg={**opts.cfg,**bad}))
    except ValueError:pass
    else:raise AssertionError(bad)
print('Mixed raster and vector PDF pages, crop marks, exact copy counts, bounds, no overlaps, error handling OK')
rng=random.Random(92173)
for trial in range(50):
    entries=[replace(source,pages=[0],key=str(k)) for k in range(8)]
    quantities=[rng.randint(1,11) for _ in entries]
    cfg=dict(opts.cfg)
    for k,q in enumerate(quantities):
        cfg['item'+str(k)]=f'{q}:{rng.uniform(10,300):.2f}:{rng.uniform(10,432):.2f}:fit:auto'
    sheets=i.layout(entries,replace(opts,cfg=cfg))[0]
    inside(sheets,5,5,2)
    assert Counter(item.key for s in sheets for item in s.pieces)=={f'{k}_0':q for k,q in enumerate(quantities)}
print('50 randomized layouts OK')
duplex=e.Options.parse('PDF,auto,90,50,fit,0,0,0,0;mode=grid;press=duplex;sheetW=320;sheetH=450;cols=2;rows=3;gap=5;bleed=2;marks=1;flip=0;pairMode=1;threshold=300;pairProof=1;backX=1.5;backY=-2')
for flip in ('0','1'):
    opt=replace(duplex,cfg=dict(duplex.cfg,flip=flip))
    proof=p.report('preview',[source],opt)
    reverse=p.report('preview',[source],replace(opt,cfg=dict(opt.cfg,proofSide='1')))
    assert len(proof)==7 and proof[6]==reverse[0] and proof[0]==reverse[6] and proof[6]!=proof[0]
    front,back=i.layout([source],opt)[0]
    a,b=front.pieces[0],back.pieces[0]
    assert (b.x,b.y)==((320-a.x-90+1.5,a.y-2) if flip=='0' else (a.x+1.5,450-a.y-50-2))
    assert '1.5' in p.report('check',[source],opt)[1]
    with TemporaryDirectory(dir='qa') as td:
        dest=Path(td)/'duplex.pdf'
        e.export([source],opt,'merge',dest,False)
        doc=PdfReader(dest)
        commands=doc.pages[1].get_contents().get_data()
        assert (' %s %s cm /Art1 Do Q' % (b.x,b.y+b.height)).encode() in commands
try:i.layout([source],replace(duplex,cfg=dict(duplex.cfg,cols='3',backX='18')))
except ValueError:pass
else:raise AssertionError('Excessive horizontal correction accepted')
print('Both flip axes, aligned proof pair, offsets in actual PDF and overrun blocking OK')

