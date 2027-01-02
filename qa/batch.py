"""Regression checks against the bundled Windows importer and output pipeline."""
import io
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
import zipfile

sys.path.insert(0, 'runtime')
from PIL import Image
import archives
import engine as e
import py7zr
from pypdf import PdfReader


def picture(width, height):
    with io.BytesIO() as raw:
        Image.new('RGB', (width, height), '#743b97').save(raw, 'PNG')
        return raw.getvalue()


def package(path, files):
    if path.suffix == '.rar':
        path.unlink(missing_ok=True)
        archives.store(files, path)
    elif path.suffix == '.7z':
        with py7zr.SevenZipFile(path, 'w', filters=[{'id': py7zr.FILTER_COPY}]) as arc:
            for i, file in enumerate(files):
                arc.write(file, f'{i}/{file.name}')
    else:
        with zipfile.ZipFile(path, 'w') as arc:
            for i, file in enumerate(files):
                arc.write(file, f'{i}/{file.name}')


def load(path, failed=()):
    return e.handle(['info', e.pack(str(path)), *map(e.pack, failed)])


def retry_import(folder, ext):
    folder.mkdir()
    files = []
    for i, name in enumerate(['Печать.png', 'Печать.png', 'Письмо.docx']):
        source = folder / str(i) / name
        source.parent.mkdir()
        source.write_bytes(picture(35, 18) if i == 0 else b'broken')
        files.append(source)
    archive = folder / ('Тираж' + ext)
    package(archive, files)
    data = load(archive)
    assert data[1::6] == ['PNG', 'ERROR', 'ERROR'], data
    first = Path(data[0])
    failed = [f'{p.parent.name}|{p.name}' for p in map(Path, data[6::6])]
    assert failed == ['1|Печать.png', '2|Письмо.docx'], failed
    old_dirs = set(archives.ROOT.iterdir())
    assert load(archive, failed)[1::6] == ['ERROR', 'ERROR']
    assert set(archives.ROOT.iterdir()) == old_dirs

    # The first member is large and has already succeeded. A retry should
    # not require space for another copy of this file, even inside solid 7z.
    files[0].write_bytes(b'changed' * 10000)
    files[1].write_bytes(picture(16, 7))
    package(archive, files)
    def limited_space(amount):
        assert amount < 30000, ('unrelated member was staged again', amount)
    with patch.object(archives, 'check_space', limited_space):
        data = load(archive, failed)
    assert data[1::6] == ['PNG', 'ERROR'] and data[4] == '16 × 7 px', data
    assert first.read_bytes() == picture(35, 18)
    imported = Path(data[0])
    assert imported.read_bytes() == files[1].read_bytes()
    assert {p.name for p in imported.parent.parent.iterdir()} == {'1', '2'}
    files[2].write_bytes(Path('qa_docs/demo.docx').read_bytes())
    package(archive, files)
    data = load(archive, failed[1:])
    assert data[1::6] == ['PDF'] and data[5].startswith('@DOCX|Письмо.docx|'), data
    assert len(PdfReader(data[0]).pages) >= 1

    # An obsolete slot must not be resolved by a basename-only match.
    old_dirs = set(archives.ROOT.iterdir())
    package(archive, [files[0], files[2], files[1]])
    try:
        load(archive, failed)
    except ValueError as exc:
        assert 'архив' in str(exc)
    else:
        raise AssertionError('Changed archive silently accepted')
    assert set(archives.ROOT.iterdir()) == old_dirs
    print(ext, 'duplicate basenames, disk budget, repeated failure, document recovery and slot changes OK')


digital = 'PDF,auto,0,0,fit,0;mode=digital;threshold=300'
wide = 'PDF,auto,3000,2000,stretch,0;mode=wide;threshold=100;tiles=1;separate=1;axis=1;tileW=1500;tileH=2000;overlap=50'


def item(path, ident, options=digital, pages='0'):
    kind = 'PDF' if path.suffix == '.pdf' else 'PNG'
    return f'{e.pack(str(path))}:{kind}:{pages}:{ident}:0|{options}'


def export(out, entries, failed=''):
    report = 'folder-report' + (':' + failed if failed else '')
    return e.handle(['export', digital, 'batch', e.pack(str(out)), report, *entries])


def retry_save(root):
    out = root / 'папка'
    out.mkdir()
    a, b = root / 'первый' / 'макет.png', root / 'второй' / 'макет.png'
    for f in (a, b):
        f.parent.mkdir()
    a.write_bytes(picture(20, 10))
    b.write_bytes(b'broken')
    previous = out / 'макет_готовый.pdf'
    previous.write_bytes(b'old')
    jobs = [item(a, 1), item(b, 2)]
    missing = item(out / 'нет файла.png', 3)
    review = e.handle(['check-folder', digital, missing, *jobs])
    assert review[0] == '1' and 'нет файла.png' in review[2] and 'макет.png' in review[2], review
    assert e.handle(['check-folder', digital, missing])[0] == '0'
    try:
        e.handle(['check', digital, jobs[0], missing])
    except FileNotFoundError:
        pass
    else:
        raise AssertionError('Refused to block an incomplete merged PDF')
    print('Independent review handles unavailable or corrupt files, merged export remains strict')
    count, errors, written, failed = export(out, jobs)
    assert count == '1' and failed == '1' and 'макет.png' in errors and 'макет_готовый (2).pdf' in written
    saved = out / 'макет_готовый (2).pdf'
    original = saved.read_bytes()
    a.unlink()
    b.write_bytes(picture(15, 30))
    report = export(out, jobs, failed)
    assert report[0] == '1' and not report[1] and not report[3] and '(3).pdf' in report[2], report
    assert saved.read_bytes() == original and previous.read_bytes() == b'old'
    assert len(list(out.iterdir())) == 3 and not list(out.glob('.opu-*'))
    for stale in ('-1', '2'):
        try:
            export(out, jobs, stale)
        except ValueError:
            pass
        else:
            raise AssertionError('Invalid retry index')
    print('Digital folder retry only touches failed jobs and preserves previous results OK')


def retry_pages(root):
    out = root / 'постранично'
    out.mkdir()
    options = 'PNG,RGB,20,30,fit,0;mode=digital;threshold=300'
    jobs = [item(Path('tests/тест.pdf'), 1, options, '0,2')]
    first = out / 'тест_готовый_1.png'
    second = out / 'тест_готовый_2.png'
    rename = Path.rename
    def conflict(path, target):
        if target == first:
            # Another process creates an output after the names were reserved.
            second.write_bytes(b'other job')
        return rename(path, target)
    with patch.object(Path, 'rename', conflict):
        count, errors, written, failed = export(out, jobs)
    assert (count, failed) == ('1', '1') and 'стр. 3' in errors and 'стр. 1' in written
    before = first.read_bytes()
    count, errors, written, failed = export(out, jobs, failed)
    assert (count, errors, failed) == ('1', '', '') and 'стр. 3' in written
    assert first.read_bytes() == before and second.read_bytes() == b'other job'
    with Image.open(out / 'тест_готовый_2 (2).png') as recovered:
        assert recovered.width > 0 and recovered.height > 0
    print('Selected PDF pages keep their numbering, including a late name conflict OK')


def cancel_save(root):
    out = root / 'отмена'
    out.mkdir()
    done = out / 'готово.pdf'
    done.write_bytes(b'previous result')
    source = root / 'отмена.png'
    source.write_bytes(picture(18, 19))
    save = e.save_pdf
    def cancel_after_first(group, options, target):
        save(group, options, target)
        assert target.stat().st_size
        (out / 'cancel.job').touch()
    with patch.object(e, 'ROOT', out), patch.object(e, 'save_pdf', cancel_after_first):
        try:
            export(out, [item(source, 1), item(source, 2)])
        except InterruptedError:
            pass
        else:
            raise AssertionError('Cancellation ignored')
    (out / 'cancel.job').unlink()
    assert list(out.iterdir()) == [done] and done.read_bytes() == b'previous result'
    assert source.read_bytes() == picture(18, 19)
    print('Cancellation removes only staged files OK')


def retry_tiles(root):
    out = root / 'широкий'
    out.mkdir()
    a, b = root / 'лист.png', root / 'баннер.png'
    a.write_bytes(picture(30, 20))
    b.write_bytes(picture(30, 20))
    jobs = [item(a, 1), item(b, 2, wide)]
    rename = Path.rename
    def busy(path, target):
        if target.name == 'баннер_часть_002.pdf':
            raise PermissionError('Вторая часть занята')
        return rename(path, target)
    with patch.object(Path, 'rename', busy):
        count, errors, written, failed = export(out, jobs)
    assert (count, failed) == ('1', '1') and 'баннер.png' in errors and 'занята' in errors
    assert 'лист_готовый.pdf' in written and 'баннер' not in written
    assert [p.name for p in out.iterdir()] == ['лист_готовый.pdf']
    report = export(out, jobs, failed)
    assert report[0] == '3' and len(report[2].splitlines()) == 3 and not report[1] and not report[3], report
    for i, expected in enumerate([1550, 1500], 1):
        pg = PdfReader(out / f'баннер_часть_{i:03}.pdf').pages[0]
        assert abs(float(pg.mediabox.width)*pg.user_unit/e.POINTS-expected) < .01
    assert len(list(out.iterdir())) == 4 and not list(out.glob('.opu-*'))
    assert '1550' in PdfReader(out/'баннер_карта_сборки.pdf').pages[0].extract_text()
    print('Wide format final write failure isolates the failed group and retries both tiles OK')


with tempfile.TemporaryDirectory() as work:
    root = Path(work).resolve()
    worker = root / 'worker'
    worker.mkdir()
    with patch.object(archives, 'ROOT', worker):
        retry_save(root)
        retry_pages(root)
        cancel_save(root)
        for extension in ('.zip', '.7z', '.rar'):
            retry_import(root / extension[1:], extension)
        retry_tiles(root)
