"""Integration with optional local print converters. Run with native Python."""
import sys
import tempfile
from pathlib import Path
sys.path.append('runtime')
import vectorimport as vi
from pypdf import PdfReader

with tempfile.TemporaryDirectory() as work:
    root = Path(work)
    if vi._ghostscript():
        for suffix, kind in (('.eps','eps'), ('.ai','ai-ps'), ('.ps','ps')):
            path = root / ('Образец'+suffix)
            content=b"""%!PS-Adobe-3.0 EPSF-3.0
%%BoundingBox: 0 0 240 120
%%EndComments
0.5 0 0 0 setcmykcolor
20 20 100 50 rectfill
showpage
%%EOF
"""
            if kind=='ps':content=content.replace(b' EPSF-3.0',b'')
            path.write_bytes(content)
            assert vi.detect(path,content)==kind
            dest = root / 'converted.pdf'
            vi._postscript(path,dest,kind)
            one=PdfReader(dest).pages[0]
            if kind!='ps':assert tuple(one.mediabox)==(0,0,240,120),one.mediabox
            assert b' re' in one.get_contents().get_data()
            assert path.read_bytes()==content
            print('Ghostscript OK', kind, one.mediabox)
    else:
        print('Ghostscript unavailable, optional converter skipped')

    # Round-trip two genuine Windows metafiles through the optional Draw filter.
    import officeimport
    import subprocess
    draw = officeimport.libreoffice()
    if draw:
        artwork = root / 'sample.svg'
        artwork.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="210mm" height="297mm" '
                           'viewBox="0 0 210 297"><path d="M10 10 H190 V287 H10 Z" fill="#204faa"/></svg>',
                           encoding='utf-8')
        for kind in ('wmf','emf'):
            subprocess.run([str(draw), '-env:UserInstallation='+(root/'profile').as_uri(),
                            '--headless','--convert-to', f'{kind}:draw_{kind}_Export',
                            '--outdir',str(root),str(artwork)],check=True,timeout=60)
            source = root/('sample.'+kind)
            assert vi.detect(source,source.read_bytes()[:4096])==kind
            dest = root/(kind+'.pdf')
            officeimport.convert_lo(draw,source,kind,dest,lambda:None)
            page = PdfReader(dest).pages[0]
            assert page.get_contents().get_data()
            assert tuple(round(float(x)*25.4/72) for x in (page.mediabox.width,page.mediabox.height))==(210,297)
            print('LibreOffice Draw OK',kind,page.mediabox)
    else:
        print('LibreOffice Draw unavailable, optional converter skipped')
