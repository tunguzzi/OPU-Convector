"""Wine: bash wine.sh runtime/python.exe -X utf8 -B -u qa_docs/check_odf.py"""
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0,'runtime')
import officelayout
from pypdf import PdfReader


def check(source,kind,expected=None):
    with TemporaryDirectory(dir="qa_docs") as tmp:
        out=Path(tmp,"result.pdf")
        notes=officelayout.render(source,kind,out,lambda:None)
        assert notes==(expected or []),notes
        return PdfReader(BytesIO(out.read_bytes())).pages


def package(content):
    target=BytesIO()
    with ZipFile(target,'w') as archive:
        archive.writestr('content.xml',content)
    return target


for kind in ('odt','ott','odp','otp'):
    slides=kind in ('odp','otp')
    source=Path('qa_docs','demo.odp' if slides else 'demo.odt')
    pages=check(source,kind)
    assert len(pages)==3
    if slides:
        text=('Обложка презентации','Оборудование и материалы','Брошюра')
        dimensions=((960,540),)*3
    else:
        text=('Баннер «Москва»','Страница 2','Альбомная страница 3')
        dimensions=((595,842),(595,842),(842,595))
    for page,excerpt,size in zip(pages,text,dimensions):
        assert excerpt in page.extract_text(),excerpt
        assert (round(page.mediabox.width),round(page.mediabox.height))==size
    print('OK',kind)

source=package('<doc><body><presentation><page visibility="hidden"/><page><frame width="2cm" height="2cm"><image href="https://example.invalid/logo.png"/></frame></page></presentation></body></doc>')
assert len(check(source,'odp',[officelayout.BAD_IMAGE]))==1

for content in ('<doc><body><text><p><s c="9999999"/></p></text></body></doc>',
                '<!DOCTYPE doc><doc><body><text><p>abc</p></text></body></doc>'):
    try:
        check(package(content),'odt')
    except ValueError:
        continue
    raise AssertionError('Expected invalid document rejection')
print('OK hidden pages, external image warning, malformed and oversized content')
