"""Offline import of print artwork. Keep native paths and embedded text in PDF."""
import gzip
import io
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile
from functools import lru_cache

import archives

SVG_NS = 'http://www.w3.org/2000/svg'
XLINK = 'http://www.w3.org/1999/xlink'
MAX_SVG = 96 * 1024**2
SVG_TAG = re.compile(rb'<(?:[\w.-]+:)?svg(?=[\s/>])', re.I)
AI_NOTE = ('В AI нет доступного PDF-макета. В Illustrator включите «Создать '
           'PDF-совместимый файл» при сохранении AI или экспортируйте макет в PDF.')


def detect(path, head):
    ext = path.suffix.lower()
    if b'%PDF-' in head[:1024] and not head.startswith((b'%!', b'\xff\xd8', b'\x89PNG', b'II', b'MM')):
        return 'ai' if ext == '.ai' or (not ext and b'/Illustrator' in head) else None
    if head.startswith((b'%!PS', b'\xc5\xd0\xd3\xc6')):
        if ext == '.ai' or b'Adobe Illustrator' in head:
            return 'ai-ps'
        return 'eps' if ext == '.eps' or b'EPSF' in head or head.startswith(b'\xc5\xd0\xd3\xc6') else 'ps'
    if head.startswith(b'\x1f\x8b'):
        if ext == '.svgz':
            return 'svgz'
        try:
            with gzip.open(path, 'rb') as stream:
                if SVG_TAG.search(stream.read(4096)):
                    return 'svgz'
        except (OSError, EOFError):
            pass
    xml = head.lstrip(b'\xef\xbb\xbf \t\r\n')
    if xml.startswith(b'<') and (SVG_TAG.search(xml) or ext in ('.svg', '.svgz')):
        return 'svg'
    if head.startswith((b'\xff\xfe', b'\xfe\xff')) and SVG_TAG.search(head.replace(b'\0', b'')):
        return 'svg'
    if head.startswith(b'RIFF') and head[8:11] == b'CDR':
        return 'cdr'
    if head.startswith(b'PK\x03\x04') and ext in ('.cdr', '.cdt'):
        with zipfile.ZipFile(path) as doc:
            if any(k.lower() in ('content/riffdata.cdr', 'content/root.dat', 'content/riffdata.cdt') for k in doc.NameToInfo):
                return 'cdr'
    if head[:4] == b'\x01\0\0\0' and head[40:44] == b' EMF':
        return 'emf'
    if head.startswith(b'\xd7\xcd\xc6\x9a') or (ext == '.wmf' and head[0:4] in (b'\x01\0\x09\0', b'\x02\0\x09\0')):
        return 'wmf'
    if ext == '.ai' and not head.startswith((b'\xff\xd8', b'\x89PNG', b'II', b'MM', b'GIF', b'PK', b'RIFF')):
        raise ValueError(AI_NOTE)
    return None


def _illustrator(path, identify):
    import pypdfium2 as pdfium
    try:
        info = identify(path)
        # Illustrator can export a valid, one-page PDF containing only a
        # compatibility notice. Never mistake that notice for the design.
        if info[2] == 1:
            with pdfium.PdfDocument(path) as doc:
                page = doc[0]
                textpage = page.get_textpage()
                try:
                    length = min(5000, textpage.count_chars())
                    text = ' '.join(textpage.get_text_range(0, length).lower().split()) if length else ''
                finally:
                    textpage.close()
                    page.close()
            if 'illustrator' in text and any(s in text for s in (
                    'without pdf content', 'create pdf compatible file', 'без содержимого pdf',
                    'без содержимого в формате pdf', 'создать pdf-совместимый файл')):
                raise ValueError(AI_NOTE)
    except pdfium.PdfiumError as exc:
        raise ValueError('Не удалось прочитать PDF внутри AI. ' + AI_NOTE) from exc
    return [str(path), 'PDF', *info[1:4], '@AI|'+path.name+'|PDF из Illustrator|']


@lru_cache(maxsize=1)
def _fonts():
    import svg2pdf_py
    fonts = svg2pdf_py.FontDatabase.system()
    fonts.load_fonts_dir(str(Path(__file__).parent.resolve() / 'fonts'))
    return fonts


def _family(value):
    return value if 'noto sans' in value.lower() else value + ", 'Noto Sans'"


def _style(value):
    return re.sub(r'(?i)(\bfont-family\s*:\s*)([^;{}!]+)',
                  lambda m: m[1]+_family(m[2].strip()), value)


def _read_svg(path, compressed):
    from defusedxml import ElementTree as safe
    from defusedxml.common import DefusedXmlException
    try:
        with (gzip.open(path, 'rb') if compressed else path.open('rb')) as stream:
            raw = stream.read(MAX_SVG + 1)
        if len(raw) > MAX_SVG:
            raise ValueError('После распаковки SVG занимает больше 96 МБ. Экспортируйте его в PDF.')
        root = safe.fromstring(raw)
    except (safe.ParseError, DefusedXmlException, gzip.BadGzipFile, EOFError, LookupError) as exc:
        raise ValueError('Не удалось разобрать SVG. Проверьте XML и целостность файла.') from exc
    if root.tag not in ('svg', '{'+SVG_NS+'}svg'):
        raise ValueError('В файле нет корневого элемента SVG.')
    return root


def _svg(path, out, compressed):
    import xml.etree.ElementTree as ET
    import svg2pdf_py
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import NameObject, NumberObject

    root = _read_svg(path, compressed)
    notes = []
    text = filters = False
    if 'width' not in root.attrib or 'height' not in root.attrib:
        notes.append('Размер SVG рассчитан по области рисунка. Проверьте ширину и высоту в миллиметрах.')
    ET.register_namespace('', SVG_NS)
    ET.register_namespace('xlink', XLINK)
    if root.tag == 'svg':
        root.set('xmlns', SVG_NS)
    if 'font-family' not in root.attrib:
        root.set('font-family', 'Noto Sans')
    for index, node in enumerate(root.iter()):
        if not index % 512:
            archives.checkpoint()
        name = node.tag.split('}')[-1]
        if name in ('script', 'foreignObject'):
            raise ValueError('В SVG есть скрипт или HTML. Сохраните статический макет в PDF.')
        if name == 'style' and node.text:
            node.text = _style(node.text)
        if name in ('text', 'tspan', 'textPath') and (node.text or '').strip():
            text = True
        if name == 'filter':
            filters = True
        for key, value in list(node.attrib.items()):
            if key == 'font-family':
                node.set(key, _family(value))
            elif key == 'style':
                node.set(key, _style(value))
            elif key.split('}')[-1] == 'href':
                if name == 'a':
                    del node.attrib[key]
                    continue
                if name not in ('image','feImage','use','textPath','linearGradient','radialGradient','pattern','mpath','tref'):
                    continue
                if value.startswith('#'):
                    continue
                if name in ('image','feImage') and re.match(r'^data:image/(?:png|jpe?g|gif|webp);base64,', value.strip(), re.I):
                    continue
                raise ValueError('В SVG есть внешняя ссылка. Встройте изображения в файл или экспортируйте макет в PDF.')
    if text:
        notes.append('Проверьте шрифты SVG. Отсутствующие шрифты могут замениться. Для точного вида переведите текст в кривые.')
    if filters:
        notes.append('В SVG есть фильтры. Участки с эффектами могут стать растром.')
    try:
        xml = ET.tostring(root, encoding='unicode')
        opts = svg2pdf_py.ConversionOptions(compress=True, embed_text=True, raster_scale=3.125)
        data = svg2pdf_py.svg_to_pdf(xml, _fonts(), opts)
    except (ValueError, RuntimeError, RecursionError) as exc:
        raise ValueError('Не удалось преобразовать SVG. Проверьте размеры и эффекты или экспортируйте макет в PDF.') from exc
    archives.checkpoint()
    writer = PdfWriter()
    page = writer.add_page(PdfReader(io.BytesIO(data)).pages[0])
    # svg2pdf-py 1.1 uses CSS pixels as page coordinates. PDF uses 72 pt/in.
    # UserUnit avoids exceeding the 14,400 pt page limit on large banners.
    size = max(float(page.mediabox.width), float(page.mediabox.height)) * .75
    if not 0 < size <= 100000 * 72 / 25.4:
        raise ValueError('Проверьте размер страницы SVG. Поддерживается до 100 м по каждой стороне.')
    unit = max(1, math.ceil(size / 14400))
    page.scale_by(.75 / unit)
    writer.pdf_header = '%PDF-1.7'
    if unit > 1:
        page[NameObject('/UserUnit')] = NumberObject(unit)
    writer.write(str(out))
    return 'Векторный SVG', notes


def _ghostscript():
    if os.name != 'nt':
        return shutil.which('gs')
    # Never look for a converter in the working or artwork directory.
    for variable in ('ProgramW6432','ProgramFiles','ProgramFiles(x86)'):
        folder = os.environ.get(variable)
        if not folder or not Path(folder).is_absolute():
            continue
        def version(binary):
            return tuple(map(int, re.findall(r'\d+',binary.parents[1].name)))
        candidates = sorted((Path(folder)/'gs').glob('gs*/bin/gswin*c.exe'), key=version, reverse=True)
        for candidate in candidates:
            if candidate.name.lower() in ('gswin64c.exe','gswin32c.exe') and version(candidate) >= (10,):
                return str(candidate)
    return None


def _postscript(path, out, kind):
    import time
    command = _ghostscript()
    if not command:
        raise ValueError(('Для импорта старого AI нужен Ghostscript 10 или новее. ' + AI_NOTE)
                         if kind == 'ai-ps' else 'Для EPS и PS установите Ghostscript 10 или новее либо экспортируйте макет в PDF.')
    with tempfile.TemporaryDirectory(dir=out.parent, prefix='ps-') as name:
        work = Path(name).resolve()
        src = work / 'art.ps'
        with path.open('rb') as source, src.open('wb') as target:
            for chunk in iter(lambda:source.read(1024**2), b''):
                archives.checkpoint()
                target.write(chunk)
        args = [command,'-dSAFER','-dBATCH','-dNOPAUSE','-dNOPROMPT','-dQUIET',
                '-sDEVICE=pdfwrite','-dAutoRotatePages=/None','-dCompatibilityLevel=1.7',
                '-dDownsampleColorImages=false','-dDownsampleGrayImages=false',
                '-dDownsampleMonoImages=false','-dAutoFilterColorImages=false',
                '-dAutoFilterGrayImages=false','-dColorImageFilter=/FlateEncode',
                '-dGrayImageFilter=/FlateEncode','-sOutputFile=art.pdf']
        if kind != 'ps':
            args.append('-dEPSCrop')
        with subprocess.Popen([*args,'-f',src.name], cwd=work, stdin=subprocess.DEVNULL,
                  stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                  creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0) as proc:
            deadline = time.monotonic() + 180
            try:
                while proc.poll() is None:
                    archives.checkpoint()
                    if time.monotonic() > deadline:
                        raise TimeoutError('Ghostscript не закончил импорт за 3 минуты.')
                    try:
                        proc.wait(timeout=.12)
                    except subprocess.TimeoutExpired:
                        pass
            except BaseException:
                proc.kill()
                raise
        if proc.returncode or not (work/'art.pdf').is_file():
            raise ValueError(AI_NOTE if kind == 'ai-ps' else 'Ghostscript не прочитал макет. Сохраните его в PDF в исходном редакторе.')
        (work/'art.pdf').replace(out)
    return 'Ghostscript', ['Проверьте границы страницы, цвет и шрифты после импорта PostScript.']


def render(path, kind, identify, member):
    if kind == 'ai':
        return _illustrator(path, identify)
    if kind in ('cdr','wmf','emf'):
        import officeimport
        return officeimport.render(path, kind, identify, member)
    root = None
    if member:
        dest = path.parent
    else:
        root = Path(tempfile.mkdtemp(dir=archives.ROOT, prefix='imports-'))
        dest = root/'0'
        dest.mkdir()
    out = dest/((path.stem[:100].rstrip(' .') or 'Макет')+'.pdf')
    if out == path:
        out = dest/(out.stem+'_импорт.pdf')
    try:
        if kind in ('svg','svgz'):
            method, notes = _svg(path, out, kind == 'svgz')
        else:
            method, notes = _postscript(path, out, kind)
        archives.checkpoint()
        _,_,pages,detail,_ = identify(out)
        label = 'AI' if kind == 'ai-ps' else kind.upper()
        return [str(out),'PDF',path.stat().st_size,pages,detail,
                '|'.join(('@'+label,path.name,method,'\n'.join(notes)))]
    except BaseException:
        if root:
            shutil.rmtree(root, ignore_errors=True)
        else:
            out.unlink(missing_ok=True)
        raise
