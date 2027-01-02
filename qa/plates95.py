"""Run with python3 -B qa/plates95.py and Ghostscript 10 or later."""
import base64
import io
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

if Path(sys.path[0]).resolve()==Path(__file__).parent.resolve():
    sys.path.pop(0)
sys.path.append('runtime')
from PIL import Image
from reportlab.lib.colors import CMYKColorSep
from reportlab.pdfgen.canvas import Canvas
import engine as e
import pdfplates

def proof(n, mask='', angle=0):
    line=e.pack(str(src))+f':PDF:{n}:1:{angle}'
    data=e.handle(['ink','plates',line,'300','300',mask])
    image=Image.open(io.BytesIO(base64.b64decode(data[0])))
    image.load()
    return data[1:],image

with tempfile.TemporaryDirectory() as root:
    src=Path(root)/'Контур с пробелами.pdf'
    c=Canvas(str(src),pagesize=(400,200))
    for index in range(4):
        c.setFillColorCMYK(*(float(index==j) for j in range(4)))
        c.rect(index*100,100,100,100,stroke=0,fill=1)
    c.setStrokeColor(CMYKColorSep(0,1,0,0,spotName='CutContour'))
    c.setLineWidth(4)
    c.rect(50,20,300,50,stroke=1,fill=0)
    c.showPage()
    c.setFillColorCMYK(.5,0,0,0)
    c.rect(0,0,400,200,stroke=0,fill=1)
    c.save()
    original=src.read_bytes()
    with patch.object(pdfplates,'_render',wraps=pdfplates._render) as renderer:
        names,all_on=proof(0)
        assert len(names)==5 and names[-1].endswith('CutContour'),names
        _,no_cut=proof(0,'11110')
        assert all_on.getpixel((131,410))==(242,35,85)
        assert min(no_cut.getpixel((131,410)))>=250
        assert all_on.crop((0,0,1050,250)).tobytes()==no_cut.crop((0,0,1050,250)).tobytes()
        _,cut=proof(0,'00001')
        assert cut.getpixel((131,410))==0 and cut.getpixel((40,150))==255
        for i in range(4):
            _,plate=proof(0,'0'*i+'1'+'0'*(4-i))
            assert plate.mode=='L'
            assert [plate.getpixel((131+262*j,100)) for j in range(4)]==[0 if j==i else 255 for j in range(4)]
        _,blank=proof(0,'00000')
        assert min(low for low,high in blank.getextrema())>=250
        assert renderer.call_count==1
    names,half=proof(1,'1000',90)
    assert len(names)==4 and half.size==(525,1050)
    assert 126<=half.getpixel((100,100))<=129
    assert src.read_bytes()==original
    with patch.object(pdfplates.vectorimport,'_ghostscript',return_value=None):
        try:proof(0)
        except ValueError as ex:assert 'Ghostscript' in str(ex)
        else:raise AssertionError('missing Ghostscript was not reported')
    print('PASS: independent CMYK and CutContour, 50% tint, selection, rotation, cache, source integrity, missing Ghostscript')
