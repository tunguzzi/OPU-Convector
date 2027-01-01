import sys, tempfile, shutil
from pathlib import Path
sys.path.append("runtime")
import engine as e,production as p,archives
from dataclasses import replace
from pypdf import PdfReader
doc=e.Source(Path('tests/тест.pdf'),[0],True,'2')
img=e.Source(Path('banner.tif'),[0],False,'1')
def dims(page):
    return tuple(round(float(x)*page.user_unit/e.POINTS,2) for x in (page.mediabox.width,page.mediabox.height))
def actual(path):
    return [dims(q) for q in PdfReader(path).pages]
cfg=dict(mode="wide",tiles='1',byCount='0',axis='1',tileCols='2',tileRows='2',tileW='1500',tileH='1000',overlap='50',threshold='100')
def verify(source,w,h,expected,**settings):
    opt=e.Options('PDF','auto',w,h,'stretch',0,cfg=dict(cfg,**settings))
    result=p.report('preview',[source],opt)
    rows=[row for row in result[6:] if row.startswith('t,')]
    dialog=e.handle(['division','PDF,auto,0,0,fit,0,0,0,0;'+';'.join(k+'='+v for k,v in opt.cfg.items()),*result[1:3]])
    assert rows==dialog,(rows,dialog)
    sizes=[tuple(round(float(x),2) for x in q.split(',')[3:5]) for q in rows]
    assert sizes==expected,(sizes,expected)
    target=root/'combined.pdf'
    e.export([source],opt,'merge',target,False)
    assert actual(target)==expected,(actual(target),expected)
    if source.pdf:
        assert all('Page 1' in pg.extract_text() for pg in PdfReader(target).pages)
    elif '--proof' in sys.argv:
        shutil.copyfile(target,'test931proof.pdf')
    separate=replace(opt,cfg=dict(opt.cfg,separate='1'))
    with tempfile.TemporaryDirectory(dir=root) as folder:
        e.export([source],separate,'batch',Path(folder),True)
        sizes=[actual(file)[0] for file in sorted(Path(folder).glob('*_часть_*.pdf'))]
        assert sizes==expected,(sizes,expected)
    print('OK dialog + preview + multipage + separate PDFs',expected)
with tempfile.TemporaryDirectory() as d:
    root=Path(d)
    verify(doc,3000,2000,[(1550,2000),(1500,2000)])
    verify(doc,3000,2000,[(1500,2000),(1500,2000)],overlap='0')
    verify(doc,3000,2000,[(1550,2000),(1500,2000)],byCount='1')
    verify(doc,3000,2000,[(3000,1050),(3000,1000)],axis='2',byCount='1')
    verify(doc,3000,2000,[(1550,1050),(1500,1050),(1550,1000),(1500,1000)],axis='0',byCount='1')
    verify(doc,3000.08,2000.08,[(1550.04,2000.08),(1500.04,2000.08)],byCount='1')
    verify(doc,3000.08,2000.08,[(1550,2000.08),(1500.08,2000.08)])
    verify(img,0,0,[(1550,2000.08),(1500.08,2000.08)])
    for extras in (dict(tileW='1499'),dict(byCount='1',tileCols='100',tileRows='21',axis='0'),dict(byCount='1',tileCols='0')):
        try:list(p.tile_rects(3000,2000,dict(cfg,**extras)))
        except ValueError as ex:print('Expected validation:',ex)
        else:raise AssertionError
    maxopts=e.Options('PDF','auto',3000,2000,'stretch',0,cut=True,cfg=dict(mode='wide',threshold='100',inset='1000',stroke='20',interval='500',dash='500',ink='0',hemT='1000',hemL='1000',hemR='1000',hemB='1000'))
    e.export([doc],maxopts,'merge',root/'limits.pdf',False)
    assert actual(root/'limits.pdf')==[(5000,4000)]
    print('limits OK')
    digital=e.Options("PDF","auto",0,0,'fit',0,cfg=dict(mode='digital',threshold='300'))
    multi=replace(doc,pages=[2,0])
    e.export([doc],digital,'batch',root,True)
    assert (root/'тест_готовый.pdf').exists()
    e.export([multi],digital,'split',root,True)
    assert (root/'тест_готовый_1.pdf').exists() and (root/'тест_готовый_2.pdf').exists()
    e.export([multi],replace(digital,fmt='PNG',width=30,height=20),'batch',root,True)
    assert (root/'тест_готовый_1.png').exists() and (root/'тест_готовый_2.png').exists()
    for separate in [True,False]:
        out=root/'тест_готовый.rar'
        print('RAR method',e.archive(multi,digital,separate,out))
        files=[Path(n) for n in archives.read(out,e.info)[::6]]
        try:
            print('RAR content',[f.name for f in files])
            assert [f.name for f in files]==(['тест_готовый_1.pdf','тест_готовый_2.pdf'] if separate else ['тест_готовый.pdf'])
            assert 'Page 3' in PdfReader(files[0]).pages[0].extract_text()
        finally:shutil.rmtree(files[0].parent.parent)
    print('Digital naming OK')
