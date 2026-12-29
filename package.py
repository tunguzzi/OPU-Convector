from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import hashlib,shutil
release=Path('release')
release.mkdir(exist_ok=True)
with ZipFile('OPU-0.93.2.zip','w',compression=ZIP_DEFLATED,compresslevel=5) as z:
    z.write("OPU-0.93.2.exe")
    z.writestr("Памятка.txt",Path('guide.txt').read_text().replace('\n','\r\n').encode('utf-8-sig'))
    for f in sorted(Path('runtime').rglob('*')):
        if f.is_file() and ('licenses' in f.parts or 'LICENSE' in f.name):
            z.write(f,'Licenses/'+f.relative_to('runtime').as_posix())
with ZipFile('OPU-0.93.2.zip') as z:
    print('zip entries:',len(z.namelist()))
    assert not z.testzip() and z.read('OPU-0.93.2.exe')==Path('OPU-0.93.2.exe').read_bytes()
    assert 'Licenses/UnRAR-LICENSE.txt' in z.namelist()
    assert not any('attachment' in f.lower() or 'rar.exe' in f.lower() for f in z.namelist())
for name in ['OPU-0.93.2.exe','OPU-0.93.2.zip','Book932.png','Duplex932.png','Digital092.png','Roll092.png','Wide092.png','mark.png','index.html']:
    p=Path(name)
    print(p,round(p.stat().st_size/1048576,2),hashlib.sha256(p.read_bytes()).hexdigest()[:14])
    shutil.copyfile(p,release/name)
