"""Process-colour coverage before imposition. Photos retain native dimensions."""
from contextlib import contextmanager
from functools import lru_cache
import io
import math
from pathlib import Path
import tempfile

from PIL import Image, ImageOps
import bitmapexport
import engine as e
import tiffio


def _total(im):
    # Four ushort plates can sum to 262140. The sum must not saturate.
    return im[0].cast('uint') + im[1] + im[2] + im[3]


def _limit(im, cap, total=None):
    """Preserve black and all extra channels. Only replace pixels above cap.

    Rounding cumulative C and C+M avoids independently rounded components
    exceeding the target by a code value. CMY values remain in proportion.
    """
    if cap>=4*_depth(im):
        return im
    if total is None:
        total = _total(im)
    k = im[3]
    target = cap - k
    dyes = total - k
    ratio = target.cast('double') / (dyes == 0).ifthenelse(1, dyes)
    c = (im[0] * ratio).rint()
    cm = ((im[0].cast('uint') + im[1]) * ratio).rint()
    changed = c.bandjoin([cm - c, target - cm]).cast(im.format)
    return (total > cap).ifthenelse(changed, im[:3]).bandjoin(im[3:]).copy(
        interpretation='cmyk', xres=im.xres, yres=im.yres)


def _depth(im):
    if im.format not in ('uchar', 'ushort'):
        raise ValueError('Поддерживаются CMYK и RGB с глубиной 8 или 16 бит на канал.')
    return 65535 if im.format == 'ushort' else 255


def _native(src, n):
    meta = e.fullres.describe(src, n)
    if meta.floating:
        raise ValueError('Для контроля покрытия нужен TIFF с 8 или 16 битами на канал.')
    native = meta.model == 'CMYK'
    if meta.extras and not native:
        raise ValueError('RGB с дополнительными каналами преобразуйте в CMYK в редакторе, чтобы не потерять каналы.')
    opt = e.Options('TIFF', 'auto' if native else 'CMYK', 0, 0, 'fit', 0)
    plan = bitmapexport._plan(src, n, opt)
    if native and meta.kind not in ('TIFF', 'JPEG'):
        raise ValueError('Для проверки исходных каналов сохраните макет как TIFF CMYK.')
    raster, model, alpha, profile = bitmapexport._image(src, n, opt, plan)
    if model != 'CMYK' or raster.bands < 4:
        raise ValueError('Не удалось получить четыре канала CMYK.')
    _depth(raster)
    detail = ('CMYK  ·  исходные каналы' if native else
              f'{meta.model} → CMYK  ·  оценка FOGRA39')
    warn = []
    if not native:
        warn.append('Цвета преобразуются в FOGRA39.')
    if meta.alpha is not None:
        warn.append('Сумма до учёта прозрачности.')
    if meta.extras:
        warn.append('Доп. каналы вне суммы. Имена могут измениться.')
    if meta.kind == 'TIFF' and tiffio.describe(src.path, n).layers:
        warn.append('Слои Photoshop сведены.')
    if not profile:
        warn.append('Нет ICC. Для показа принят FOGRA39.')
    return raster, alpha, profile, detail, ' '.join(warn)


@contextmanager
def _page(src, n, dpi):
    if not src.pdf:
        yield _native(src, n)
        return
    # PDFium exposes a composite RGB print, not raw CMYK/spot plates.
    # Do not silently clamp resolution to the ordinary preview pixel budget.
    with e.pdfium.PdfDocument(src.path) as doc:
        page = doc[n]
        angle = src.angle(n) % 360
        w, h = page.get_size()
        if angle % 180:
            w, h = h, w
        unit = e.pdf_unit(src.path,n)
        scale = dpi * unit / 72
        width, height = math.ceil(w * scale), math.ceil(h * scale)
        if min(width, height) < 1 or max(width, height) > 160000 or width * height > 4000000000:
            raise ValueError(f'При {dpi} DPI страница получилась слишком большой. Задайте меньший DPI или используйте исходный TIFF.')
        v = tiffio._library()
        # Large pages use a delete-on-close mapping instead of allocating
        # several complete RGB and CMYK bitmaps in the working set.
        small = width * height <= 12000000
        with io.BytesIO() if small else tempfile.TemporaryFile() as out:
            rows = max(1, min(height, 5000000 // width))
            for y in range(0, height, rows):
                e.checkpoint()
                count = min(rows, height-y)
                crop = (0, max(0, height-y-count-.25)/scale, 0, max(0, y-.25)/scale)
                bmp = page.render(scale=scale, rotation=angle, crop=crop,
                                  optimize_mode='print', rev_byteorder=True)
                try:
                    if (bmp.width, bmp.height) != (width, count):
                        raise ValueError('Не удалось рассчитать размер растра PDF.')
                    out.write(e.convert(bmp.to_pil().convert('RGB'), 'CMYK').tobytes())
                finally:
                    bmp.close()
            page.close()
            if small:
                memory = out.getvalue()
            else:
                import mmap
                out.flush()
                memory = mmap.mmap(out.fileno(), 0, access=mmap.ACCESS_READ)
            raster = v.Image.new_from_memory(memory, width, height, 4, 'uchar')
            raster = raster.copy(interpretation='cmyk', xres=width/(w*unit/e.POINTS),
                                 yres=height/(h*unit/e.POINTS))
            yield (raster, None, e.PROFILE['CMYK'], 'PDF → RGB → CMYK  ·  оценка FOGRA39',
                   'Оценка по растру PDF. В TIFF текст и вектор станут пикселями. Слои и плашечные краски не сохранятся.')


def _pack(im, lossless=False):
    with io.BytesIO() as data:
        if im.mode == 'L' or lossless:
            im.save(data, format='PNG', compress_level=2)
        else:
            im.save(data, format='JPEG', quality=91)
        return e.pack(data.getvalue())


def _proof(data, limit):
    im, alpha, profile, detail, warning = data
    v = tiffio._library()
    width, height = im.width, im.height
    top = _depth(im)
    cap = top * limit // 100
    # Independent X and Y resolutions encode physical stretching in TIFF.
    # Show the printed aspect ratio; count original pixels, not proof pixels.
    pw,ph = width/im.xres, height/im.yres
    scale = min(900/max(pw,ph), im.xres, im.yres)
    target = max(1,round(pw*scale)), max(1,round(ph*scale))
    step = max(1,width//target[0])
    # A very wide banner can have hundreds of source rows per proof row.
    # Never fetch that entire height at once. Allow at most 1.2 MP or 12 MB
    # of uncompressed input per strip (unless one row is larger).
    stride = im.bands * (2 if top == 65535 else 1)
    budget = max(1, min(1200000,12000000//stride)//width)
    sy = min(max(1,height//target[1]),budget)
    tw, th = math.ceil(width/step), math.ceil(height/sy)
    original = Image.new('CMYK', (tw, th))
    after = Image.new('CMYK', (tw, th))
    hot = Image.new('L', (tw, th))
    others = [Image.new('L', (tw, th)) for _ in range(4, min(im.bands, 12))]
    peak = over = 0
    # Bound memory even for multi-gigabyte TIFFs, keep narrow over-limit
    # features by averaging a floating-point mask before thresholding.
    lines = (budget//sy)*sy
    region = v.Region.new(im)
    for y in range(0, height, lines):
        e.checkpoint()
        rows = min(lines, height-y)
        buf = region.fetch(0, y, width, rows)
        stripe = v.Image.new_from_memory(buf, width, rows, im.bands, im.format)
        values = _total(stripe)
        maximum = int(values.max())
        peak = max(peak, maximum)
        pos = (0, y // sy)
        size = tw, math.ceil(rows/sy)
        def reduce(part, mode):
            if part.format == 'ushort':
                part = part.cast('uchar', shift=True)
            small = Image.frombytes(mode, (width, rows), bytes(part.write_to_memory()))
            if small.size != size:
                small = small.resize(size, Image.Resampling.BOX)
            return small
        base = reduce(stripe[:4], 'CMYK')
        original.paste(base, pos)
        if maximum > cap:
            mask = values > cap
            ink = Image.frombytes('L', (width, rows), bytes(mask.write_to_memory()))
            over += ink.histogram()[255]
            if size != (width, rows):
                ink = ink.convert('F').resize(size, Image.Resampling.BOX).point(
                    lambda x: x * (step * sy * 4)).convert('L')
            hot.paste(ink, pos)
            base = reduce(_limit(stripe, cap, values)[:4], 'CMYK')
        after.paste(base, pos)
        for i, plate in enumerate(others):
            plate.paste(reduce(stripe[i+4], 'L'), pos)
    e.checkpoint()
    if target != (tw, th):
        original = original.resize(target,Image.Resampling.BOX)
        after = after.resize(target,Image.Resampling.BOX)
        others = [channel.resize(target,Image.Resampling.BOX) for channel in others]
        hot = hot.convert('F').resize(target,Image.Resampling.BOX).point(
            lambda x:x*4*tw*th/(target[0]*target[1])).convert('L')
    for img in (original, after):
        if profile:
            img.info['icc_profile'] = profile
    before_rgb = e.convert(original, 'RGB')
    after_rgb = e.convert(after, 'RGB') if over else before_rgb
    highlight = ImageOps.grayscale(before_rgb).convert('RGB')
    highlight.paste((255, 31, 78), mask=hot)
    names = ['Превышения', 'До коррекции', 'После коррекции', 'C  ·  Голубой',
             'M  ·  Пурпурный', 'Y  ·  Жёлтый', 'K  ·  Чёрный']
    for index in range(len(others)):
        names.append('Прозрачность' if index+4 == alpha else f'Доп. канал {index+1}')
    if im.bands > 12:
        warning += ' Показаны первые восемь доп. каналов.'
    pct = over*100/(width*height)
    pcttext = '< 0,01' if 0 < pct < .01 else f'{pct:.2f}'.replace('.', ',')
    peaktext = f'{100*peak/top:.2f}'.replace('.', ',')
    endtext = f'{100*min(cap,peak)/top:.2f}'.replace('.', ',')
    stats = f'Пик   {peaktext}%  →  {endtext}%'
    before_bytes = _pack(before_rgb)
    return [detail, f'{width} × {height} px  ·  {16 if top==65535 else 8} бит', warning,
            stats, f'Выше лимита  ·  {pcttext}% площади', str(over), '|'.join(names),
            _pack(highlight,True), before_bytes, _pack(after_rgb) if over else before_bytes,
            *(_pack(ImageOps.invert(ch)) for ch in [*original.split(), *others])]


@lru_cache(maxsize=2)
def _inspect(encoded, limit, dpi, stamp):
    src = e.Source.parse(encoded)
    with _page(src, src.pages[0], dpi) as data:
        return _proof(data, limit)


def _stamp(path):
    stat=path.stat()
    return f'{stat.st_size}-{stat.st_mtime_ns}'


def _save(src, limit, dpi, target, stamp):
    if target.suffix.lower() not in ('.tif', '.tiff'):
        raise ValueError('Укажите расширение .tif или .tiff.')
    if target.exists() and target.samefile(src.path):
        raise ValueError('Выберите другое имя, чтобы сохранить оригинал.')
    with tempfile.TemporaryDirectory(prefix='ink-', dir=target.parent) as tmp:
        staged = Path(tmp) / 'result.tif'
        with staged.open('wb') as f:
            writer = None
            for n in src.pages:
                e.checkpoint()
                with _page(src, n, dpi) as data:
                    im, alpha, profile = data[:3]
                    top = _depth(im)
                    if writer is None:
                        writer = bitmapexport._Tiff(f, len(src.pages)>1 or
                                                   im.width*im.height*im.bands*(1 if top==255 else 2)>3900000000)
                    cap=top * limit // 100
                    writer.append(im, 'CMYK', alpha, profile, lambda stripe:_limit(stripe,cap))
                    del im, data
        e.checkpoint()
        if _stamp(src.path)!=stamp:
            raise ValueError('Файл изменился во время обработки. Проверьте его заново.')
        staged.replace(target)
    return [len(src.pages)]


def handle(fields):
    action, encoded, threshold, quality = fields[1:5]
    limit, dpi = int(threshold), int(quality)
    if not 100 <= limit <= 400 or not 36 <= dpi <= 1200:
        raise ValueError('Проверьте лимит CMYK (100–400%) и разрешение (36–1200 DPI).')
    e._active = True
    try:
        src = e.Source.parse(encoded)
        stamp = _stamp(src.path)
        e.checkpoint()
        if action == 'plates':
            import pdfplates
            names, proof = pdfplates.proof(src, stamp, fields[5])
            return [_pack(proof, True), *names]
        if action == 'view':
            return [stamp, *_inspect(encoded, limit, dpi, stamp)]
        if action == 'save':
            if stamp != fields[6]:
                raise ValueError('Файл изменился. Откройте проверку заново.')
            return _save(src, limit, dpi, Path(e.unpack(fields[5])), stamp)
        raise ValueError('Неизвестный режим контроля покрытия.')
    finally:
        e._active = False

