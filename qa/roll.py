from pathlib import Path
from dataclasses import replace
from tempfile import TemporaryDirectory
import sys,time
sys.path.insert(0,'runtime')
import engine as e,production as p
from pypdf import PdfReader
cfg=dict(mode='roll',threshold='100',rollW='1600',space='10',rollL='10',rollR='10',copies='2',spare='1')
opt=e.Options('PDF','auto',300,450,'fit',0,cfg=cfg)
def src(i,n,w=300,h=450):
    return e.Source(Path(f'poster{i}.tif'),[0],False,str(i),settings=replace(opt,width=w,height=h,cfg=dict(cfg,rollQty=str(n))))
a,b=src(1,3),src(2,7)
with TemporaryDirectory() as td:
    dest=Path(td)/'roll.pdf'
    pages,original,warnings=p.plan([a,b],opt)
    sheet=pages[0]
    assert len(sheet.pieces)==10 and len(original)==2 and sheet.height==910 and sheet.width==1600
    assert len({q.place_key for q in sheet.pieces})==10
    assert all(10<=q.x<=1290 for q in sheet.pieces)
    assert '30' in p.report('estimate',[a,b],opt)[1]
    result=p.report('preview',[a,b],opt)
    assert [v.split(',')[0] for v in result[6:] if v.startswith('p')]==[f'p{q.place_key}' for q in sheet.pieces]
    densities=[float(v.split(',')[5]) for v in result[6:] if v.startswith('p')]
    assert all(abs(q.dpi-d)<.051 for q,d in zip(sheet.pieces,densities))
    e.export([a,b],opt,'merge',dest,False)
    r=PdfReader(dest)
    assert len(r.pages)==1 and len(r.pages[0]['/Resources']['/XObject'])==2
    assert r.pages[0].get_contents().get_data().count(b' Do Q')==10
    print('3 + 7 copies / two embedded forms / bounds OK')
    manual=replace(opt,cfg=dict(cfg,p1_0_2="1200:1320"))
    moved=p.plan([a,b],manual)[0][0]
    assert moved.pieces[2].x==1200 and moved.pieces[2].y==1320 and moved.pieces[0].x!=1200
    for inputs,bad in [([src(1,1,1580.1)],opt),([a],replace(opt,cfg=dict(cfg,p1_0='9:0'))),([a],replace(opt,cfg=dict(cfg,p1_0='10:0',p1_0_1='40:0')))]:
        assert p.report('check',inputs,bad)[0]=='0'
        assert p.report('preview',inputs,bad)[0]
        before=dest.read_bytes()
        try:e.export(inputs,bad,'merge',dest,False)
        except ValueError:pass
        else:raise AssertionError
        assert dest.read_bytes()==before
    assert p.report('check',[src(1,1,1580)],opt)[0]=='1'
    print('manual position per copy + margin and collision validation OK')
    # The long roll triggers /UserUnit=2. Reopen through the actual PDF path
    # and keep both the page dimensions and the effective DPI of the nested form.
    large=src(1,1,1000,6100)
    e.export([large],opt,'merge',dest,False)
    assert e.info(dest)[3]=='1600.0 × 6100.0 мм'
    w,h,dpi=p.inspect_page(dest,dest.stat().st_mtime_ns,True,0)[:3]
    assert abs(w-1600)<.001 and abs(h-6100)<.001
    assert abs(dpi-680*25.4/1000)<.001
    print('6.1 m roll reimport, page scale and nested artwork DPI OK')
    for n in [250,1000]:
        t=time.perf_counter()
        q=src(1,n,40,55)
        proof=p.report('preview',[q],opt)
        print(n,'copies',round(time.perf_counter()-t,3),'sec')
        assert len(proof)>=n+6
