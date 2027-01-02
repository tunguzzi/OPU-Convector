from pathlib import Path
import tempfile,sys
sys.path.insert(0,'runtime')
import engine as e
import archives
from PIL import Image
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.units import mm
from pypdf import PdfReader

def scan(path,config,rotation=0):
    line=e.pack(str(path))+f':PDF:0:1:{rotation}|'+config
    rows=e.handle(['studio','scan',line])
    assert not any('неполная' in str(r) for r in rows),rows
    return [(rows[i+2],list(map(float,rows[i+3].split(',')))) for i in range(0,len(rows),4)]

with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    path=root/'проверка.pdf'
    photo=root/'фото.png'
    Image.new('RGB',(50,50),'#bbaa55').save(photo)
    c=Canvas(str(path),pagesize=(400,200),trimBox=(0,0,400,200))
    c.drawImage(str(photo),100,100,100,50)
    c.setFont("Helvetica",10)
    c.drawString(1,10,'Near edge')
    c.showPage()
    c.drawString(5,60,'Second')
    c.save()
    cfg='PDF,auto,0,0,fit,0;mode=digital;threshold=300'
    rows=scan(path,cfg)
    assert sum('Вылет' in msg for msg,_ in rows)==4,rows
    assert any('Текст ближе' in msg for msg,_ in rows),rows
    assert any('36 DPI' in msg and b==[.25,.25,.5,.5] for msg,b in rows),rows
    assert not any(' DPI' in msg for msg,_ in scan(path,cfg.replace('300','25')))
    assert any('36 DPI' in msg and b==[.5,.25,.75,.5] for msg,b in scan(path,cfg,90))
    print('PASS: image position, rotation, text at trim, missing bleeds and threshold')
    e._active=False
    src=e.Source(path,[0],True,'1')
    banner=e.Options.parse('PDF,auto,3000,2000,stretch,0;mode=wide;threshold=100;tiles=1;axis=1;tileW=1500;tileH=2000;overlap=50')
    dest=root/'баннер.pdf'
    previous=root/'баннер_карта_сборки.pdf'
    previous.write_bytes(b'old')
    e.export([src],banner,'merge',dest,False)
    assert previous.read_bytes()==b'old'
    diagram=PdfReader(root/'баннер_карта_сборки (2).pdf').pages[0].extract_text()
    assert '1550' in diagram and '1500' in diagram and '50 мм' in diagram,diagram
    assert len(PdfReader(dest).pages)==2
    for setting in (dict(overlap='0'),dict(tileW='3100')):
        o=e.replace(banner,cfg=dict(banner.cfg,**setting))
        e.export([src],o,'merge',root/'single.pdf',False)
        assert not list(root.glob('single_*.pdf'))
    archive=root/'печать.rar'
    e.archive(src,banner,False,archive)
    import shutil
    files=[Path(n) for n in archives.read(archive,e.info)[::6]]
    try:
        assert len(files)==2 and any('карта_сборки' in f.name for f in files)
    finally:
        shutil.rmtree(files[0].parent.parent)
    print('PASS: separate assembly map for merged PDF, name collision, zero overlap, single tile and RAR')
