"""Exercise the shipped Windows worker and inspect the resulting page objects."""
import gzip
import io
import sys
import tempfile
import zipfile
from pathlib import Path
sys.path.insert(0, 'runtime')
import engine as e
import vectorimport as vi
from pypdf import PdfReader
from reportlab.pdfgen.canvas import Canvas

def load(path):
    return e.handle(['info', e.pack(str(path))])

def mm(path):
    p=PdfReader(path).pages[0]
    return tuple(round(float(x)*p.user_unit/e.POINTS,2) for x in (p.mediabox.width, p.mediabox.height))

def inspect(path):
    p=PdfReader(path).pages[0]
    assert 'Москва' in p.extract_text()
    with e.pdfium.PdfDocument(path) as doc:
        page=doc[0]
        try:
            objs=list(page.get_objects())
            assert any(o.type==e.pdfium.raw.FPDF_PAGEOBJ_PATH for o in objs)
            assert not any(o.type==e.pdfium.raw.FPDF_PAGEOBJ_IMAGE for o in objs)
            bitmap=page.render(scale=.5)
            try:
                pix=bitmap.to_pil().convert('RGB')
                assert pix.getpixel((8,8))[0]>225 and pix.getpixel((8,8))[1]<60
            finally:bitmap.close()
        finally:page.close()

def src(record, key):
    return e.Source(Path(record[0]),list(range(int(record[3]))),True,str(key))

def expect_error(p, token):
    try:load(p)
    except ValueError as ex:assert token in str(ex),(p,ex)
    else:raise AssertionError(p)

with tempfile.TemporaryDirectory() as d:
    root=Path(d).resolve()
    # Restrict all disposable imports to this test's private directory.
    e.archives.ROOT=root
    xml='''<svg xmlns="http://www.w3.org/2000/svg" width="210mm" height="297mm" viewBox="0 0 210 297">
      <style>.caption{font-family: Nonexistent-Font;fill:#123456}</style>
      <rect x="0" y="0" width="60" height="40" fill="red"/>
      <path d="M20 50 C 30 90 40 95 120 90 Z" fill="green"/>
      <text x="15" y="35" class="caption" font-size="12">Москва</text></svg>'''
    files=[]
    options=e.Options.parse('PDF,auto,0,0,fit,0;mode=digital;threshold=300')
    for name in ('Москва.SVG','attachment (22)','сжатый.svgz'):
        path=root/name
        raw=xml.encode()
        if path.suffix=='.svgz':raw=gzip.compress(raw)
        path.write_bytes(raw)
        r=load(path)
        assert r[5].startswith('@SVG') and r[1]=='PDF' and r[3]==1,r
        assert r[2]==len(raw) and r[5].split('|')[1]==name
        assert mm(r[0])==(210,297)
        inspect(r[0])
        assert path.read_bytes()==raw
        message=f'{e.pack(r[0])}:PDF:0:1:0:{e.pack(name)}|PDF,auto,0,0,fit,0;mode=digital;threshold=300'
        reviewed=e.handle(['check','PDF,auto,0,0,fit,0;mode=digital;threshold=300',message])
        assert name in reviewed[1], reviewed
        assert e.Source.parse(message).stem==path.stem
        source=src(r, len(files))
        assert e.production.report('preview',[source],options)[0]
        files.append(source)
    print('SVG, SVGZ, extensionless artwork, Cyrillic font fallback, path and dimensions OK')
    large=root/'large.svg'
    large.write_text(xml.replace('210mm','1600mm').replace('297mm','6100mm'),encoding='utf-8')
    result=load(large)
    assert mm(result[0])==(1600,6100),mm(result[0])
    assert e.info(Path(result[0]))[3]=='1600.0 × 6100.0 мм'
    for label, srcdata, width, height in [('longer',src(result,8),3200,12200),('shorter',src(result,8),800,3050)]:
        path=root/(label+'.pdf')
        opts=e.Options.parse(f'PDF,auto,{width},{height},stretch,0;mode=wide;threshold=100')
        e.export([srcdata], opts, 'batch',path,False)
        p=PdfReader(path).pages[0]
        assert mm(path)==(width,height) and max(p.mediabox.height,p.mediabox.width)<=14400
        assert 'Москва' in p.extract_text()
        assert tuple(round(v,2) for v in e.production.inspect_page(path,path.stat().st_mtime_ns,True,0)[:2])==(width,height)
    print('Large SVG, UserUnit and resize to 12200 mm without losing text OK')
    ai=root/'Тираж.ai'
    ai.write_bytes(Path('tests/тест.pdf').read_bytes())
    r=load(ai)
    assert r[5].startswith('@AI|') and r[3]==3 and Path(r[0])==ai
    files.append(src(r,len(files)))
    result=root/'printed.pdf'
    e.export(files,options,'merge',result,False)
    assert len(PdfReader(result).pages)==6
    inspect(result)
    assert mm(result)==(210,297)
    print('PDF-compatible AI (3 pages), SVG + AI merged PDF retains text and vectors')
    logo=root/'logo.ai'
    can=Canvas(str(logo))
    can.circle(100,100,50,fill=1)
    can.save()
    assert load(logo)[5].startswith('@AI|')
    assert vi.detect(Path('export.pdf'),b'%PDF-1.6 /Illustrator') is None
    placeholder=root/'no_compatibility.ai'
    can=Canvas(str(placeholder))
    can.drawString(20,60,'This is an Adobe Illustrator file saved without PDF Content.')
    can.save()
    expect_error(placeholder,'PDF-совместимый')
    for i,(snippet,msg) in enumerate((
        ('<svg><image href="https://example.test/a.jpg"/></svg>','внешняя'),
        ('<svg><image href="file:///C:/test.png"/></svg>','внешняя'),
        ('<svg><script>alert()</script></svg>','скрипт'),
        ('<svg><path></svg>','XML'),
        ('<!DOCTYPE svg [<!ENTITY x "x">]><svg>&x;</svg>','XML'),
    )):
        bad=root/(str(i)+'.svg')
        bad.write_text(snippet)
        expect_error(bad,msg)
    print('Incompatible AI, invalid SVG, remote/local references, entities rejected')
    package=root/'макеты.zip'
    with zipfile.ZipFile(package,'w') as archive:
        archive.writestr('1/этикетка.svg',xml)
        archive.write(ai,'2/тираж.ai')
        archive.writestr('3/error.svg','<svg><')
    rows=load(package)
    assert rows[1::6]==['PDF','PDF','ERROR'], rows
    print('SVG and AI in ZIP, partial failure OK')
