from pathlib import Path
import sys, traceback
sys.path.insert(0,'runtime')
import tablelayout as t
from pypdf import PdfReader
root=Path('qa_tables')
for src in root.iterdir():
    if src.suffix not in ['.xlsx','.xls','.csv','.tsv','.ods','.fods']: continue
    dest=src.with_name(src.name+'.pdf')
    try:
        warnings=t.render(src,src.suffix[1:],dest,lambda:None)
        doc=PdfReader(dest)
        print(src.name,len(doc.pages),warnings)
        for page in doc.pages:
            print(round(float(page.mediabox.width)/t.mm,2),round(float(page.mediabox.height)/t.mm,2),page.extract_text()[:62].replace('\n',' '))
    except Exception as e:
        if src.name=='Отказ.xlsx':
            print('Safe XML',type(e).__name__)
        else:
            traceback.print_exc()
