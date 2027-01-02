"""Small PDF separation proofs, independent of the RGB toner correction path."""
from functools import lru_cache
import os
from pathlib import Path
import subprocess
import tempfile
import time

from PIL import Image, ImageOps

import engine as e
import vectorimport

PROCESS = ('Cyan', 'Magenta', 'Yellow', 'Black')
LABELS = ('C  ·  Голубой', 'M  ·  Пурпурный', 'Y  ·  Жёлтый', 'K  ·  Чёрный')


def _render(path, n, size, folder):
    cmd = vectorimport._ghostscript()
    if not cmd:
        raise ValueError('Для каналов PDF установите Ghostscript 10 или новее. Тонер можно проверить во вкладке «Покрытие».')
    # A fixed target bounds memory even for very large banners and UserUnit PDFs.
    args = [cmd, '-dSAFER', '-dBATCH', '-dNOPAUSE', '-dNOPROMPT', '-dQUIET',
            '-sDEVICE=tiffsep', '-dUseCropBox', '-dPDFFitPage', '-dFIXEDMEDIA',
            '-dAutoRotatePages=/None', '-r72', f'-g{size[0]}x{size[1]}',
            f'-dFirstPage={n+1}', f'-dLastPage={n+1}', '-dPrintSpotCMYK=true',
            '-sOutputFile=proof.tif', '-f', str(path.resolve())]
    with tempfile.TemporaryFile(dir=folder) as log:
        with subprocess.Popen(args, cwd=folder, stdin=subprocess.DEVNULL,
                              stdout=log, stderr=log,
                              creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0) as proc:
            deadline = time.monotonic() + 120
            try:
                while proc.poll() is None:
                    e.checkpoint()
                    if time.monotonic() > deadline:
                        raise TimeoutError('Цветоделение заняло больше двух минут. Проверьте PDF.')
                    try:
                        proc.wait(timeout=.1)
                    except subprocess.TimeoutExpired:
                        pass
            except BaseException:
                proc.kill()
                raise
            if proc.returncode:
                raise ValueError('Ghostscript не смог разделить краски этой страницы. Проверьте PDF.')
        log.seek(max(0,log.tell()-131072))
        report=log.read()
    if b'too many spot' in report.lower() or b'maximum supported' in report.lower():
        raise ValueError('Слишком много плашечных красок для Ghostscript. Цветоделение неполное.')
    return report.count(b'%%SeparationColor:')


@lru_cache(maxsize=1)
def _extract(path, n, angle, stamp):
    with e.pdfium.PdfDocument(path) as doc:
        page = doc[n]
        try:
            w,h=page.get_size()
        finally:
            page.close()
    scale=1050/max(w,h)
    size=max(1,round(w*scale)),max(1,round(h*scale))
    with tempfile.TemporaryDirectory(prefix='opu-plates-') as name:
        folder=Path(name)
        spot_count=_render(path,n,size,folder)
        files={p.stem[6:-1]:p for p in folder.glob('proof(*).tif')}
        if not all(name in files for name in PROCESS):
            raise ValueError('Ghostscript не создал все четыре канала CMYK.')
        spots=sorted(files.keys()-set(PROCESS))
        if spot_count>len(spots):
            raise ValueError('Ghostscript не смог сохранить все плашечные каналы этого PDF.')
        channels=[]
        for key in (*PROCESS,*spots):
            e.checkpoint()
            with Image.open(files[key],formats=['TIFF']) as im:
                if im.size!=size:
                    raise ValueError('Размер цветоделения отличается от размера страницы.')
                # tiffsep writes 0 for full coverage in each grayscale file.
                plate=ImageOps.invert(im.convert('L'))
                channels.append(plate.rotate(-angle,expand=True) if angle else plate)
    return [*LABELS,*('Плашка  ·  '+s for s in spots)],channels


def proof(src, stamp, mask):
    if not src.pdf or len(src.pages)!=1:
        raise ValueError('Выберите одну страницу PDF.')
    n=src.pages[0]
    names,channels=_extract(src.path,n,src.angle(n),stamp)
    if not mask:
        mask='1'*len(names)
    if len(mask)!=len(names) or set(mask)-{'1','0'}:
        raise ValueError('Состав красок изменился. Откройте страницу заново.')
    if mask.count('1')==1:
        # Keep the actual grayscale values when inspecting a single plate.
        return names,ImageOps.invert(channels[mask.index('1')])
    blank=Image.new('L',channels[0].size)
    process=Image.merge('CMYK',tuple(ch if bit=='1' else blank
                                    for bit,ch in zip(mask,channels[:4])))
    # Convert to monitor RGB only AFTER separation and selection. Spots use a
    # contrasting overlay so even a white ink or a cut path is visible on paper.
    image=e.convert(process,'RGB')
    for bit,ch in zip(mask[4:],channels[4:]):
        if bit=='1':
            e.checkpoint()
            image.paste((242,35,85),mask=ch)
    return names,image
