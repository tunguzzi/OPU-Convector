"""Decode the primary HEIF photo once to a native-size, lossless session TIFF."""
import ctypes as c
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path
import shutil
import tempfile

import archives
import tiffio


def detect(path, head):
    # HEIF and AVIF share the generic mif1 brand. Only inspect the ftyp
    # box, including compatible brands, never arbitrary strings later on.
    if len(head) < 16 or head[4:8] != b'ftyp':
        return None
    size = int.from_bytes(head[:4], 'big')
    offset = 8
    if size == 1:
        size = int.from_bytes(head[8:16], 'big')
        offset = 16
    if size < offset + 8 or size % 4:
        return None
    brands = {head[offset:offset+4]}
    brands.update(head[i:i+4] for i in range(offset+8, min(size, len(head)), 4))
    if brands & {b'avif', b'avis'}:
        return None
    if brands & {b'heic', b'heix', b'hevc', b'hevx', b'heim', b'heis', b'hevm', b'hevs'}:
        return 'heic'
    if brands & {b'mif1', b'msf1'}:
        return 'heif'


class _Error(c.Structure):
    _fields_ = [('code', c.c_int), ('subcode', c.c_int), ('message', c.c_char_p)]


def _check(error, fn, args):
    if error.code:
        reason = 'Файл повреждён или недоступен.'
        if error.code in (3, 4):
            reason = 'Вариант кодирования не поддерживается.'
        elif error.code == 6:
            reason = 'Недостаточно памяти для декодирования.'
        raise ValueError(f'Не удалось открыть HEIC/HEIF. {reason} Код {error.code}.{error.subcode}.')


@lru_cache(maxsize=1)
def _decoder():
    # Keep HEVC and its dependencies out of the process until the first
    # photo is opened. Use only built-in codecs, no external plugin paths.
    try:
        lib = c.CDLL(str(Path(__file__).resolve().parent / 'heif' / 'heif.dll'))
    except OSError as exc:
        raise ValueError('Не удалось загрузить декодер HEIC. Проверьте комплект программы '
                         'и Microsoft Visual C++ Redistributable x64.') from exc

    def bind(name, result, *args):
        fn = getattr(lib, 'heif_' + name)
        fn.restype = result
        fn.argtypes = args
        if result is _Error:
            fn.errcheck = _check
        setattr(lib, name, fn)

    p, i, u = c.c_void_p, c.c_int, c.c_uint32
    bind('context_alloc', p)
    bind('context_free', None, p)
    bind('context_set_max_decoding_threads', None, p, i)
    bind('context_read_from_file', _Error, p, c.c_char_p, p)
    bind('context_get_primary_image_handle', _Error, p, p)
    bind('context_get_number_of_top_level_images', i, p)
    bind('context_has_sequence', i, p)
    bind('image_handle_release', None, p)
    bind('image_handle_get_item_id', u, p)
    bind('item_get_transformation_properties', i, p, u, p, i)
    bind('item_get_property_type', i, p, u, u)
    bind('item_get_property_transform_rotation_ccw', i, p, u, u)
    bind('image_handle_get_list_of_metadata_block_IDs', i, p, c.c_char_p, p, i)
    bind('image_handle_get_metadata_size', c.c_size_t, p, u)
    bind('image_handle_get_metadata', _Error, p, u, p)
    bind('image_handle_get_raw_color_profile_size', c.c_size_t, p)
    bind('image_handle_get_raw_color_profile', _Error, p, p)
    bind('image_handle_get_number_of_auxiliary_images', i, p, i)
    for name in ('get_width', 'get_height', 'has_alpha_channel', 'get_luma_bits_per_pixel'):
        bind('image_handle_' + name, i, p)
    bind('decode_image', _Error, p, p, i, i, p)
    bind('image_release', None, p)
    bind('image_get_decoding_warnings', i, p, i, p, i)
    bind('image_is_premultiplied_alpha', i, p)
    bind('image_get_chroma_format', i, p)
    bind('image_get_plane_readonly2', p, p, i, p)
    for name in ('width', 'height', 'bits_per_pixel_range'):
        bind('image_get_' + name, i, p, i)
    return lib


def _metadata(lib, ctx, handle, notes):
    from PIL import Image
    dpi, orientation = (96., 96.), 1
    key = c.c_uint32()
    if lib.image_handle_get_list_of_metadata_block_IDs(handle, b'Exif', c.byref(key), 1):
        try:
            n = lib.image_handle_get_metadata_size(handle, key)
            if not 4 < n <= 16 * 1024**2:
                raise ValueError
            raw = c.create_string_buffer(n)
            lib.image_handle_get_metadata(handle, key, raw)
            start = 4 + int.from_bytes(raw[:4], 'big')
            exif = Image.Exif()
            exif.load(raw[start:])
            orientation = int(exif.get(274, 1))
            unit = exif.get(296, 2)
            if unit in (2, 3) and 282 in exif and 283 in exif:
                pair = tuple(float(exif[k]) * (2.54 if unit == 3 else 1) for k in (282, 283))
                dpi = tiffio.resolution(pair, False)
        except (ValueError, TypeError, OverflowError, OSError, SyntaxError, IndexError, ZeroDivisionError):
            notes.append('Повреждены данные EXIF. Проверьте ориентацию и размер в мм.')

    # libheif already applies HEIF rotation/mirror properties. Avoid a
    # second rotation from EXIF, but exchange the physical axes as needed.
    item = lib.image_handle_get_item_id(handle)
    properties = (c.c_uint32 * 32)()
    count = lib.item_get_transformation_properties(ctx, item, properties, len(properties))
    for prop in properties[:count]:
        kind = lib.item_get_property_type(ctx, item, prop)
        if kind in (int.from_bytes(b'irot', 'big'), int.from_bytes(b'imir', 'big')):
            orientation = 1
        if kind == int.from_bytes(b'irot', 'big'):
            if lib.item_get_property_transform_rotation_ccw(ctx, item, prop) % 180:
                dpi = dpi[::-1]
    if 5 <= orientation <= 8:
        dpi = dpi[::-1]
    size = lib.image_handle_get_raw_color_profile_size(handle)
    profile = None
    if 0 < size <= 32 * 1024**2:
        data = c.create_string_buffer(size)
        lib.image_handle_get_raw_color_profile(handle, data)
        if data[16:20] == b'RGB ' and data[36:40] == b'acsp':
            profile = data.raw
    if not profile:
        notes.append('Нет пригодного RGB-профиля ICC. Перед печатью проверьте цвета.')
    return dpi, orientation, profile


def _pixels(lib, image, fmt, bands, depth):
    # Use the decoded dimensions, never the container's nominal size for
    # indexing. Preserve the native row pitch and drop only padding bytes.
    v = tiffio._library()
    channel = 10  # heif_channel_interleaved
    width = lib.image_get_width(image, channel)
    height = lib.image_get_height(image, channel)
    bits = lib.image_get_bits_per_pixel_range(image, channel)
    stride = c.c_size_t()
    ptr = lib.image_get_plane_readonly2(image, channel, c.byref(stride))
    pitch = stride.value
    if (not ptr or min(width, height) <= 0 or lib.image_get_chroma_format(image) != fmt
            or not 8 <= bits <= 8 * depth or pitch % depth or pitch < width * bands * depth):
        raise ValueError('Некорректная структура пикселей HEIC.')
    data = (c.c_ubyte * (pitch * height)).from_address(ptr)
    dtype = 'uchar' if depth == 1 else 'ushort'
    im = v.Image.new_from_memory(data, pitch // depth, height, 1, dtype)
    im = im.crop(0, 0, width * bands, height).bandfold(factor=bands)
    if bits < 8 * depth:
        im = (im * (65535 / ((1 << bits) - 1))).rint().cast(dtype)
    if bands == 4 and lib.image_is_premultiplied_alpha(image):
        im = im.unpremultiply(max_alpha=255 if depth == 1 else 65535).rint().cast(dtype)
    return im.copy(interpretation='srgb' if depth == 1 else 'rgb16')


def _decode(path, out):
    import bitmapexport
    lib = _decoder()
    notes = []
    with ExitStack() as cleanup:
        ctx = lib.context_alloc()
        if not ctx:
            raise MemoryError('Не удалось выделить память для HEIC.')
        cleanup.callback(lib.context_free, ctx)
        lib.context_set_max_decoding_threads(ctx, 2)
        lib.context_read_from_file(ctx, str(path).encode('utf-8'), None)
        handle = c.c_void_p()
        lib.context_get_primary_image_handle(ctx, c.byref(handle))
        cleanup.callback(lib.image_handle_release, handle)
        if lib.context_get_number_of_top_level_images(ctx) > 1 or lib.context_has_sequence(ctx):
            notes.append('В файле несколько кадров. Загружен только основной снимок.')
        if lib.image_handle_get_number_of_auxiliary_images(handle, 2):  # omit alpha
            notes.append('Вспомогательные изображения, включая карты глубины и HDR, не переносятся.')
        dpi, orientation, profile = _metadata(lib, ctx, handle, notes)
        alpha = bool(lib.image_handle_has_alpha_channel(handle))
        bands = 4 if alpha else 3
        depth = 2 if lib.image_handle_get_luma_bits_per_pixel(handle) > 8 else 1
        if depth == 2:
            notes.append('Снимок переведён в 16 бит на канал. Проверьте яркость и цвета HDR.')
        pixels = lib.image_handle_get_width(handle) * lib.image_handle_get_height(handle)
        archives.check_space(pixels * bands * depth)
        archives.checkpoint()
        image = c.c_void_p()
        # RGB colorspace, interleaved RGB(A), little-endian for 16-bit.
        fmt = (10 if depth == 1 else 14) + int(alpha)
        lib.decode_image(handle, c.byref(image), 1, fmt, None)
        cleanup.callback(lib.image_release, image)
        archives.checkpoint()
        if lib.image_get_decoding_warnings(image, 0, None, 0):
            notes.append('Декодер обнаружил ошибки в HEIC. Проверьте изображение перед печатью.')
        im = _pixels(lib, image, fmt, bands, depth)
        if 2 <= orientation <= 8:
            im.set_type(tiffio._library().GValue.gint_type, 'orientation', orientation)
            im = im.autorot()
        im = im.copy(xres=dpi[0]/25.4, yres=dpi[1]/25.4)
        # Keep the native image alive until vips has consumed every strip.
        big = im.width * im.height * bands * depth >= 3_900_000_000
        bitmapexport._Tiff(out, big).append(im, 'RGB', 3 if alpha else None, profile)
    return notes


def render(path, kind, identify, member=False):
    archives.checkpoint()
    root = None
    created = False
    try:
        if member:
            dest = path.parent
        else:
            root = Path(tempfile.mkdtemp(dir=archives.ROOT, prefix='imports-'))
            dest = root / '0'
            dest.mkdir()
        out = dest / ((path.stem[:100].rstrip(' .') or 'Фото') + '.tif')
        if out == path:
            out = dest / (out.stem + '_импорт.tif')
        with out.open('xb') as f:
            created = True
            notes = _decode(path, f)
        archives.checkpoint()
        _, _, pages, detail, _ = identify(out)
        meta = '|'.join(('@' + kind.upper(), path.name, 'Встроенный импорт · TIFF', '\n'.join(notes)))
        return [str(out), 'TIFF', path.stat().st_size, pages, detail, meta]
    except BaseException:
        if root:
            shutil.rmtree(root, ignore_errors=True)
        elif created:
            out.unlink(missing_ok=True)
        raise
