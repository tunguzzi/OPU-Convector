from pathlib import Path
import tempfile,sys,shutil,zipfile
sys.path.insert(0,'runtime')
import engine as e,production as p
from pypdf import PdfReader
from PIL import Image
start=set(e.ROOT.glob('imports-*'))
with tempfile.TemporaryDirectory() as d:
    root=Path(d)
    try:
        cases=['qa_docs/demo.docx','qa_tables/Заказы.xlsx','qa_tables/Пример.xls','qa_tables/Каталог.ods','qa_tables/Реестр.csv','qa_tables/Остатки.tsv']
        for k in ('pptx','odp','odt'):
            if Path('runtime/'+('pptxlayout' if k=='pptx' else 'odflayout')+'.py').exists():cases.append('qa_docs/demo.'+k)
        for before,after in [(cases[0],'attachment'),(cases[1],'ошибка.xlx'),(cases[2],'старый.xlx')]:
            target=root/after;shutil.copyfile(before,target)
            cases.append(str(target))
        txt=root/'Пример.txt'
        txt.write_text('Рубли 1000 ₽ и русский текст.\n'*80,encoding='utf-8')
        cases.append(str(txt))
        sources=[]
        for i,path in enumerate(cases,1):
            result=e.handle(['info',e.pack(path)])
            assert len(result)==6 and result[1]=='PDF' and result[5].startswith('@'),result
            assert Path(result[0]).exists()
            print(Path(path).name,result[5].split('|')[0],result[3],'pages',result[4])
            src=e.Source(Path(result[0]),[0],True,str(i))
            opt=e.Options('PDF','auto',0,0,'fit',0,cfg=dict(mode='digital',threshold='300'))
            assert p.report('preview',[src],opt)[0]
            sources.append(src)
        target=root/'combined.pdf'
        e.export(sources,opt,'merge',target,False)
        doc=PdfReader(target)
        assert len(doc.pages)==len(cases) and '1000 ₽' in doc.pages[-1].extract_text()
        print('merge + embedded text OK')
        archive=root/'batch.zip'
        with zipfile.ZipFile(archive,'w') as z:
            z.write(cases[0],'письмо.docx')
            z.write(cases[1],'сводка.xlx')
            z.write('poster1.tif','test.tif')
            z.writestr('error.xxx',b'bad')
        r=e.handle(['info',e.pack(str(archive))])
        assert r[1::6]==['PDF','PDF','TIFF','ERROR'],r
        print('archive with partial errors OK')
        for f in ('PSD','JPEG2000','QOI','TGA','AVIF','PCX','PPM','DDS'):
            if f=='PSD':continue
            path=root/f
            im=Image.new('RGB',(140,75),(190,72,93))
            try:im.save(path,format=f)
            except Exception as exc:print('no encoder',f,exc);continue
            read=e.handle(['info',e.pack(str(path))])
            assert read[1]==f,read
            src=e.Source(path,[0],False,'1')
            assert p.report('preview',[src],opt)[0]
            e.export([src],opt,'merge',root/(f+'.pdf'),False)
            print('raster',f,'OK')
    finally:
        for folder in set(e.ROOT.glob('imports-*'))-start:
            if folder.is_dir():shutil.rmtree(folder)

