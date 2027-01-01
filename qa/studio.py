from pathlib import Path
import tempfile,sys,io,base64
sys.path.insert(0,'runtime')
import engine as e,studio as s
from pypdf import PdfReader
from PIL import Image,ImageDraw
opt="PDF,auto,90,50,fit,0;mode=digital;threshold=300"
wide="PDF,auto,3000,2000,stretch,0;mode=wide;threshold=100;tiles=1;axis=1;tileW=1500;tileH=2000;overlap=50;rollW=1600"
def cmd(*args):return e.handle(['studio',*args])
with tempfile.TemporaryDirectory() as d:
    root=Path(d)
    f=root/'sticker.png'
    im=Image.new("RGBA",(640,640))
    ImageDraw.Draw(im).ellipse((80,80,559,559),fill=(34,55,178,255))
    im.save(f,dpi=(254,254))
    page=e.pack(str(f))+':PNG:0:1:0'
    tmp=root/'result.pdf'
    dest=e.pack(str(tmp))
    line=e.pack('tests/тест.pdf')+':PDF:0:2:0'
    for mode in ('shape','mirror'):
        src=page if mode=='shape' else line
        settings=opt.replace('90,50','64,64') if mode=='shape' else opt
        for action in ('bleedProof','bleed'):
            r=cmd(action,src,settings,'3',mode,dest)
            if action=='bleedProof':print(mode,r[1],Image.open(io.BytesIO(base64.b64decode(r[0]))).size)
        pdf=PdfReader(tmp)
        assert abs(float(pdf.pages[0].trimbox.left)/e.POINTS-3)<.001
        if mode=='shape':
            with e.pdfium.PdfDocument(tmp) as test:
                pg=test[0];bm=pg.render(scale=10/e.POINTS)
                pix=bm.to_pil()
                print(pix.getpixel((90,350)),pix.getpixel((60,350)))
                assert pix.getpixel((90,350))[0]<70 and pix.getpixel((60,350))[0]>225
                bm.close();pg.close()
        else:assert '1' in pdf.pages[0].extract_text()
    large=opt.replace('90,50','1600,6100')
    cmd('bleed',line,large,'4','mirror',dest)
    pg=PdfReader(tmp).pages[0]
    assert pg.user_unit==2 and max(pg.mediabox.height,pg.mediabox.width)<=14400
    for box,w,h in ((pg.trimbox,1600,6100),(pg.bleedbox,1608,6108)):
        assert abs(float(box.width)*pg.user_unit/e.POINTS-w)<.001
        assert abs(float(box.height)*pg.user_unit/e.POINTS-h)<.001
    assert 'Page 1' in pg.extract_text()
    print('Long bleed: 6100 and 6108 mm PDF boxes OK')
    table=e.pack('qa_tables/Заказы.xlsx')
    print(cmd('headers',table))
    table=root/'list.csv'
    table.write_text("Имя;Отдел\nИван;Печать\nЕлена;Учёт\n",encoding='utf-8-sig')
    t=e.pack(str(table))
    args=(page,opt,t,'0,45,20,16,1,0,1;1,45,30,12,0,0,1','0',dest)
    print(cmd('sample',*args)[1])
    cmd('vdp',*args)
    pdf=PdfReader(tmp)
    assert len(pdf.pages)==2 and 'Елена' in pdf.pages[1].extract_text()
    for kind in ('/Font','/XObject'):
        def ids(i):
            resources=pdf.pages[i]['/Resources'][kind]
            return {v.idnum for v in resources.values()}
        assert ids(0)==ids(1),kind
    original=tmp.read_bytes()
    print('VDP OK')
    try:cmd('vdp',page,opt,t,'0,90,5,14,0,0,0','0',dest)
    except ValueError:pass
    else:raise AssertionError
    for invalid in [(page,opt,t,'5,45,20,16,1,0,1','0',dest),
                    (line,opt,t,'0,45,20,16,1,0,1','0',e.pack('tests/тест.pdf')),
                    (*args[:-1],e.pack(str(table)))]:
        try:cmd('vdp',*invalid)
        except ValueError:pass
        else:raise AssertionError('Invalid data or overwrite accepted')
    assert tmp.read_bytes()==original and not list(root.glob('.opu-*'))
    print('Original and previous output protected, shared fonts and design OK')
    print(cmd('scan',line+'|'+opt,page+'|'+wide))
    assert cmd('compare',line,'0,0,0.5,0.5')[0]
    for what in ('map','card'):
        cmd(what,dest,e.pack('Баннер'),'10',wide,page+'|'+wide,e.pack('Проверка.png'))
        report=PdfReader(tmp).pages[0].extract_text()
        print(report[:500])
        assert 'Проверка.png' in report
        if what=='map':assert '1550' in report and '1500' in report
print('studio OK')
