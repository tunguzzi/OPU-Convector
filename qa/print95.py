"""Verify the imposition against completed, reopened PDFs and the live preview."""
import base64
import io
import re
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

sys.path.insert(0,'runtime')
import engine as e
import production as p
from PIL import Image
from pypdf import PdfReader
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.units import mm


def tickets(root,number=12):
    path=root/'последовательность.pdf'
    c=Canvas(str(path),pagesize=(90*mm,50*mm))
    for n in range(number):
        c.drawString(5*mm,6*mm,f'Ticket-{n+1:02}')
        # A registration line for measuring signed displacements after export.
        c.rect(44*mm,15*mm,2*mm,20*mm,fill=1,stroke=0)
        # Encode the ticket number as four bars, so positions are testable
        # independently of the order of the PDF graphics commands.
        for bit in range(4):
            if (n+1) & (1<<bit):
                c.rect((6+8*bit)*mm,40*mm,4*mm,4*mm,fill=1,stroke=0)
        c.showPage()
    c.save()
    return e.Source(path,list(range(number)),True,'1')


def preview(sources,opt,side):
    data=p.report('preview',sources,replace(opt,cfg=dict(opt.cfg,proofSide=str(side))))
    assert int(data[1])>side
    with Image.open(io.BytesIO(base64.b64decode(data[0]))) as proof:
        return proof.convert('RGB')


def render(document,index):
    page=document[index]
    bitmap=page.render(scale=5/mm)
    try:return bitmap.to_pil().convert('RGB')
    finally:
        bitmap.close()
        page.close()


def read_ticket(image,width,height,cx,cy):
    def dark(x,y):
        return image.getpixel((round(x*image.width/width),round(y*image.height/height)))[0] < 100
    return sum(1<<i for i in range(4) if dark(cx-37+8*i,cy-17))


def check_stack(root,src):
    opt=e.Options.parse('PDF,auto,90,50,fit,0;mode=grid;press=stack;sheetW=210;sheetH=297;cols=2;rows=2;gap=10;bleed=0;marks=1;threshold=300')
    dest=root/'stack.pdf'
    group=[replace(src,pages=[6,0,9]),replace(src,pages=[7,1,2,3,4,5,8],key='2')]
    ordered=[7,1,10,8,2,3,4,5,6,9]
    assert p.report('check',group,opt)[0]=='1'
    e.export(group,opt,'merge',dest,False)
    result=PdfReader(dest)
    assert len(result.pages)==3
    assert sorted(re.findall('Ticket-(\\d+)', ''.join(pg.extract_text() for pg in result.pages))) == [f'{n:02}' for n in range(1,11)]
    with e.pdfium.PdfDocument(dest) as doc:
        cut=[]
        for i in range(3):
            def cells(image):
                return [read_ticket(image,210,297,x,y) for y in (118.5,178.5) for x in (55,155)]
            positions=cells(render(doc,i))
            assert positions==cells(preview(group,opt,i)),positions
            cut.append(positions)
    piles=[n for pile in zip(*cut) for n in pile if n]
    assert piles==ordered,(cut,piles)
    assert cut[0]==[7,8,4,9] and cut[-1]==[10,3,6,0]
    print('Cut & Stack: 10 tickets from two selections, ordered after cutting',cut)


def check_creep(root,src):
    opt=e.Options.parse('PDF,auto,90,50,fit,0;mode=grid;press=book;sheetW=210;sheetH=100;cols=2;rows=1;gap=0;bleed=0;marks=0;threshold=300;caliper=0.6')
    dest=root/'creep.pdf'
    assert p.report('check',[src],opt)[0]=='1'
    e.export([src],opt,'merge',dest,False)
    result=PdfReader(dest)
    assert len(result.pages)==6
    def registration(image):
        # Centre line offsets in millimetres. Ignore the fold and trim guides.
        y=image.height//2
        for start in (60,150):
            hits=[x for x in range(round((start-5)*image.width/210),round((start+5)*image.width/210))
                  if image.getpixel((x,y))[0]<100]
            assert hits
            yield (sum(hits)/len(hits)+.5)*210/image.width - start
    with e.pdfium.PdfDocument(dest) as doc:
        for i in range(6):
            expected=(i//2)*.6
            output=render(doc,i)
            proof=preview([src],opt,i)
            assert all(abs(n-want)<.25 for image in (output,proof)
                       for n,want in zip(registration(image),(expected,-expected)))
            # The coloured guides must be visible only on the proof.
            assert any(r>160 and g<130 for r,g,b in (proof.getpixel((96,y)) for y in range(180,270)))
            assert output.getpixel((75,235))==(255,255,255)
            assert abs(float(result.pages[i].mediabox.width)/mm-210)<.01
            assert abs(float(result.pages[i].mediabox.height)/mm-100)<.01
    inner=preview([src],replace(opt,cfg=dict(opt.cfg,caliper='0')),5)
    assert all(abs(offset)<.25 for offset in registration(inner))
    for bad in ('-1','2.1','nan'):
        try:p.report('check',[src],replace(opt,cfg=dict(opt.cfg,caliper=bad)))
        except ValueError:pass
        else:raise AssertionError(bad)
    print('Booklet: both faces of all three sheets matched 0, 0.6, 1.2 mm inward; trim only on screen')


with tempfile.TemporaryDirectory(dir='qa') as folder:
    root=Path(folder)
    source=tickets(root)
    check_stack(root,source)
    check_creep(root,source)
