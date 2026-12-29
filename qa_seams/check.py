"""Exercise manual split geometry and exported image overlap through the shipping worker."""
import sys
import math
import tempfile
from dataclasses import replace
from pathlib import Path
sys.path.insert(0,'runtime')
import engine as e
import production as p
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject
import pypdfium2 as pdfium
from PIL import ImageChops

CFG=dict(mode='wide',threshold='100',tiles='1',byCount='0',axis='1',tileCols='2',tileRows='2',
         tileW='1500',tileH='1000',overlap='50',rollW='1600',rollL='10',rollR='10')

def mm(page):
    return tuple(round(float(x)*page.user_unit/e.POINTS,2) for x in (page.mediabox.width,page.mediabox.height))

def parts(w,h,expected,**settings):
    cfg=dict(CFG,**settings)
    data=list(p.tile_rects(w,h,cfg))
    assert [(round(x,2),round(y,2),round(pw,2),round(ph,2)) for x,y,pw,ph,ox,oy in data]==expected,data
    area=math.fsum((pw-ox)*(ph-oy) for x,y,pw,ph,ox,oy in data)
    assert math.isclose(w*h,area,abs_tol=1e-7)
    assert all(0<=x and 0<=y and x+pw<=w+1e-8 and y+ph<=h+1e-8 for x,y,pw,ph,ox,oy in data)

parts(3000.08,2000.08,[(0,0,1550,2000.08),(1500,0,1500.08,2000.08)])
parts(3000.08,2000.08,[(0,0,1523.47,2000.08),(1473.47,0,1526.61,2000.08)],seamX=str(1473.47/3000.08))
parts(3000,2000,[(0,0,1430,2000),(1380,0,1620,2000)],byCount='1',seamX='0.46')
parts(3000,2000,[(0,0,1430,1150),(1380,0,1620,1150),(0,1100,1430,900),(1380,1100,1620,900)],
      axis='0',seamX='0.46',seamY='0.55')
parts(3000,2000,[(0,0,3000,1150),(0,1100,3000,900)],axis='2',seamX='0.46',seamY='0.55')
parts(3000,2000,[(0,0,750,2000),(750,0,1350,2000),(2100,0,900,2000)],byCount='1',tileCols='3',overlap='0',seamX='0.25:0.7')
parts(4500,2100,[(0,0,1550,2100),(1500,0,1550,2100),(3000,0,1500,2100)],seamX='0.46')
parts(4500,2100,[(0,0,2120,2100),(2070,0,2430,2100)],byCount='1',seamX='0.46')
parts(3000.11,2100,[(0,0,1550,2100),(1500,0,1150,2100),(2600,0,400.11,2100)],
      seamX=f'{1500/3000.11}:{2600/3000.11}')
for value in ['NaN','0','1','-1','1.2','abc','0.001','0.99','0.72:0.55','0.72:0.72','0.4:0.401']:
    try:list(p.tile_rects(3000,2000,dict(CFG,byCount='1',tileCols=str(value.count(':')+2),seamX=value)))
    except ValueError:pass
    else:raise AssertionError(value)
print('Nominal grid, both axes, exact mm, multi-page, overlap and invalid positions OK')

def make_color_pdf(path):
    # A nonperiodic vector pattern so a wrong crop cannot pass by coincidence.
    pdf=PdfWriter()
    page=pdf.add_blank_page(width=300*e.POINTS,height=200*e.POINTS)
    ops=[f'q {e.POINTS} 0 0 {e.POINTS} 0 0 cm']
    for i in range(60):
        for j in range(40):
            ops.append('%f %f %f rg %d %d 5 5 re f'%((i*97%255)/255,(j*51%253)/253,((i+j)*7%251)/251,i*5,j*5))
    ops.append('Q')
    page[NameObject('/Contents')]=e.pdf_stream(pdf,p.pdf_numbers('\n'.join(ops)))
    with path.open('wb') as out:pdf.write(out)

def raster(path):
    imgs=[]
    with pdfium.PdfDocument(path) as doc:
        for i in range(len(doc)):
            page=doc[i]
            im=page.render(scale=3/e.POINTS)
            imgs.append(im.to_pil().copy())
            im.close();page.close()
    return imgs

def export(src,w,h,expected,root,**extra):
    settings=dict(CFG,**extra)
    opt=e.Options('PDF','auto',w,h,'stretch',0,cfg=settings)
    info=p.report('preview',[src],opt)
    proof=[s for s in info[6:] if s.startswith('t,')]
    dialog=e.handle(['division','PDF,auto,0,0,fit,0,0,0,0;'+';'.join(k+'='+v for k,v in settings.items()),*info[1:3]])
    assert proof==dialog
    assert [tuple(round(float(v),2) for v in s.split(',')[3:5]) for s in proof]==expected
    target=root/'combined.pdf'
    e.export([src],opt,'merge',target,False)
    reader=PdfReader(target)
    assert [mm(page) for page in reader.pages]==expected
    separate=replace(opt,cfg=dict(settings,separate='1'))
    with tempfile.TemporaryDirectory(dir=root) as subdir:
        e.export([src],separate,'batch',Path(subdir),True)
        files=sorted(Path(subdir).glob('*_часть_*.pdf'))
        assert [mm(PdfReader(file).pages[0]) for file in files]==expected
    return target

with tempfile.TemporaryDirectory(dir='qa_seams') as d:
    root=Path(d)
    source=e.Source(Path('banner.tif'),[0],False,'2')
    export(source,0,0,[(1523.47,2000.08),(1526.61,2000.08)],root,seamX=str(1473.47/3000.08))
    sample=e.Source(Path('tests/тест.pdf'),[0],True,'1')
    target=export(sample,3000,2000,[(1430,1150),(1620,1150),(1430,900),(1620,900)],root,
                  axis='0',seamX='0.46',seamY='0.55')
    assert all('Page 1' in page.extract_text() for page in PdfReader(target).pages)
    cfg=dict(CFG,axis='0',seamX='0.46',seamY='0.55')
    ok,summary,warning=p.report('check',[sample],e.Options('PDF','auto',3000,2000,'stretch',0,cfg=cfg))
    assert ok=='1' and '1580' in warning and '2, 4' in warning,(ok,summary,warning)
    print('Preview, preflight, vector text, TIFF, multipage PDF and separate PDFs OK')
    sample_path=root/'colors.pdf'
    make_color_pdf(sample_path)
    sample=e.Source(sample_path,[0],True,'3')
    target=export(sample,300,200,[(148,120),(162,120),(148,90),(162,90)],root,
        axis='0',byCount='1',seamX='0.46',seamY='0.55',overlap='10')
    # Compare interior pixels, avoiding anti-aliased edges of 5 mm rectangles.
    a,b,c,d=raster(target)
    original=raster(sample_path)[0]
    for patch,dx,dy in [(a,0,0),(b,414,0),(c,0,330),(d,414,330)]:
        for x in range(7,patch.width-3,5):
            for y in range(7,patch.height-3,5):
                if min((x+dx)%15,(y+dy)%15)<2 or max((x+dx)%15,(y+dy)%15)>12:continue
                one,two=patch.getpixel((x,y)),original.getpixel((x+dx,y+dy))
                assert max(abs(u-v) for u,v in zip(one,two))<=1,(dx,dy,x,y,one,two)
    print('Both horizontal and vertical overlap bands match the source, including the intersection')

