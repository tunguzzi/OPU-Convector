import sys
from pathlib import Path
from dataclasses import replace
from tempfile import TemporaryDirectory
sys.path.insert(0,'runtime')
import engine as e,production as p,imposition as i
from pypdf import PdfReader
src=e.Source(Path('tests/тест.pdf'),[0,1,2],True,'1')
book=e.Options.parse('PDF,auto,148,210,fit,0,0,0,0;mode=grid;press=book;sheetW=297;sheetH=210;cols=2;rows=1;gap=0;bleed=0;marks=0;flip=1;pairMode=0;threshold=300')
duplex=e.Options.parse('PDF,auto,90,50,fit,0,0,0,0;mode=grid;press=duplex;sheetW=320;sheetH=450;cols=2;rows=3;gap=5;bleed=2;marks=1;flip=0;pairMode=1;threshold=300')
assert list(i.recipes(8,book.cfg))==[(7,0),(1,6),(5,2),(3,4)]
def check(s,o):
    assert p.report('preview',[s],o)[1]=='2'
    assert p.report('check',[s],o)[0]=='1'
    with TemporaryDirectory(dir='qa') as td:
        dest=Path(td)/'print.pdf'
        e.export([s],o,'merge',dest,False)
        r=PdfReader(dest)
        assert len(r.pages)==2
        for page in r.pages:
            assert abs(float(page.mediabox.width)*25.4/72-float(o.cfg['sheetW']))<.01
            assert abs(float(page.mediabox.height)*25.4/72-float(o.cfg['sheetH']))<.01
        result=[pg.extract_text().strip() for pg in r.pages]
        print(o.cfg['press'],result)
        return result
a,b=check(src,book)
assert '1' in a and '2' in b and '3' in b
a,b=check(replace(src,pages=[0]),book)
assert '1' in a and not b
s=replace(src,pages=[0,1])
for flip in ('0','1'):
    o=replace(duplex,cfg=dict(duplex.cfg,flip=flip))
    sheets=i.layout([s],o)[0]
    f,r=[sheet.pieces[0] for sheet in sheets]
    assert (r.x,r.y)==((320-f.x-90,f.y) if flip=='0' else (f.x,450-f.y-50))
    a,b=check(s,o)
    assert '1' in a and '2' in b
try:p.report('check',[src],duplex)
except ValueError as ex:assert 'без пары' in str(ex)
else:raise AssertionError('Odd page count accepted')
print('Booklet, blank backing, duplex flips and odd validation OK')
