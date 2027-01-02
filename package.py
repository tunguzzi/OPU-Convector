"""Assemble the portable Windows release, then read back the actual archive."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import hashlib
import shutil

version = '0.95'
exe = Path(f'OPU-{version}.exe')
release = Path('release')
release.mkdir(exist_ok=True)
archive = release / exe.with_suffix('.zip')
guide = Path('guide.txt').read_text(encoding='utf-8')
if not guide.startswith('ОПУ Конвектор ' + version + '\n') or exe.name not in guide:
    raise ValueError('Update guide.txt before packaging')

def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024**2), b''):
            value.update(chunk)
    return value.hexdigest()

def stage(path):
    dest = release / path.name
    if dest.exists() and dest.samefile(path):
        return
    if path == exe and not dest.exists():
        try:
            dest.hardlink_to(path)
            return
        except OSError:
            pass
    shutil.copyfile(path, dest)

with ZipFile(archive, 'w', compression=ZIP_DEFLATED, compresslevel=5) as z:
    z.write(exe)
    z.writestr('Памятка.txt', guide.replace('\n','\r\n').encode('utf-8-sig'))
    for f in sorted(Path('runtime').rglob('*')):
        if any(part.startswith('imports-') for part in f.parts):
            continue
        if f.is_file() and ('licenses' in f.parts or 'LICENSE' in f.name):
            z.write(f, 'Licenses/' + f.relative_to('runtime').as_posix())
with ZipFile(archive) as z:
    names = z.namelist()
    assert z.testzip() is None
    assert hashlib.sha256(z.read(exe.name)).hexdigest() == digest(exe)
    assert 'Licenses/UnRAR-LICENSE.txt' in names
    assert 'Licenses/heif/licenses/SOURCES.txt' in names
    assert any('svg2pdf_py' in n and 'LICENSE' in n for n in names)
    assert not any('attachment' in f.lower() or 'rar.exe' in f.lower() for f in names)
    assert len(set(names)) == len(names)
    print('ZIP verified:', len(names), 'entries')

stage(exe)
for name in ['DigitalWin95.png', 'WideWin95.png', 'DigitalFoldWin95.png', 'WideFoldWin95.png',
             'ScanWin95.png', 'mark.png', 'index.html']:
    stage(Path(name))
lines = []
for artifact in [release / exe, archive]:
    lines.append(digest(artifact) + '  ' + artifact.name)
    print(lines[-1], artifact.stat().st_size, 'bytes')
(release / 'SHA256SUMS.txt').write_text('\n'.join(lines)+'\n', encoding='ascii')
