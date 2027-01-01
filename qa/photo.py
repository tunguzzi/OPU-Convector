"""Regression tests for real HEVC pixels. Run with runtime/python.exe -B qa/photo.py."""
from base64 import b64decode
from pathlib import Path
import sys
import tempfile
import zipfile
import zlib

sys.path.insert(0, 'runtime')
from PIL import Image
import archives
import engine as e
import photoimport
import production
import tiffio

# Synthetic HEVC fixtures. No encoder or external viewer required. The first
# contains a 121 x 73 two-colour RGBA primary photo, a second white photo,
# a 90 degree irot, and EXIF 300 x 150 dpi. Reuse the bundled sRGB bytes.
combined = zlib.decompress(b64decode(
    b'eNq1VX1YU1UYP3eDsRQGToeACIjIFkIigg9jSBOGRDFhoQ9+gjg2uLjBdXw4BPkQGpWlpIWmouAHAvqMCiz8WAPT'
    b'GAlIRIqVmKITBJGvZALbOneMUuvPOs895z3n9/7ec8573vueAwCwEaZmYAkClA9gEaPCpVN9qxixIDUWTJUFCXEi'
    b'ibEPMJSfCl4piago2TABhw1MAYL3rHKmJABIOyDgksqbRgg+gIjLObJpBKwDJgak6y/EC84EC83qBQ4AO1A0SWgY'
    b'4VoaHAgMk0NOQjp/KXgJJPwTRPCVg6Wo8GWmyb8xTf9mUjA0VQyMC1laoJgEg+CvKMZPhlgGtA1CiBACRQaSwyCY'
    b'1Go0kErcAi1s2Ig5otfjBCLOIOKfw0UCOxYq3QMR5BVNqZUTr8l1Y6VL+YU6coKnEwSJeAMWbIUGZhykQfKFMxsA'
    b'8zZ+skiCSZKF7Ih3w1eFhgWz8TNEUzCB8ch2wvo2rAy+KBbfXsaUByAUl3pY8FOalnjUMFSK4oZEMpkMxWuoJDkV'
    b'j1WKwUUTHDuumXZx8m8X5065iBOIBgY0mvaQDj18WVHPzgvxf550av9hdX0u9CMXhwtedg4/86m9IPiq9Ng0aRA+'
    b'SpMk+YkxQbxfgiCd7+fludTHD6rQOD9D9P7zULjnxe8ofhz6ujyJYGducEKFN2T2K7t98dTXGKsbiomnc4gIEFIe'
    b'gWhaIAMEUiGR/AHsmJh+SJhpKoPa5ahEIDQyKdAdEYwGYogUhR+XwsetXxjhKQb/WJMhcVwszEWklYFUk+r4xart'
    b'yh9WlHzyrY7y5bOVIvo1suWdruyW5W3PRwduhHG03J7PvldQTphtLEsvcqcRdGa6J9m2E82OXV19o3W7+pVtUbrj'
    b'8oxhn8Hcx0nL+g6tHx21o01iH99upf9k0fR8uKjPIbtQIvbPfMfmuuxA5hKBKLqtrZNZrRqYqb68pawzxZ02HDB+'
    b'7lPn1OFLtVEDjergXl0kf1OhbMMWRvTTzCGdKGrXQtOSNVfMbKpTNPO0Q0qZ8uZRRZSi4o8ZFiHeD6L2Vyw7++V7'
    b'/ufUxScmZauz0n/sCPixtvt3x9u6OZ3ahPESzc2R8BVyTn23Has29WSA1sTrD3Xzvd941N7EZOeGtj17LGqiw6l0'
    b'u9SG3pw+ZWuGrt0prP8qWS+wzM65sCPfoc/v9oGabUOabxW3esZK2zgLmGf20TUeLs+ulj15HOASd4xZVrIIXFx8'
    b'wnZRUVbnN7II5wuT3iE37CdiDg9u4+9tll5waTXxjsld19+YPpvZndZhOXLmUcnNntV1Ko/Xz6493e4QwuYtWjzr'
    b'TodH5UZL0m/ivTwdrx5MlHo/bDlddUk+T59Hz1ZGS4t8zX0V5a3UDY5ufPP8dZKCT7HZ7fa7mzo8Tqj21UVKYSou'
    b'ZSByC2xofW2+XrqMnd+o97es8M8hkmJH6I5JvbseNhZe7rjV3Vl8sGaruZLAst1fFrbumMO18R/I7doR6lXh6e2M'
    b'69ZYzkcRrmowM7rcnR0XTgvps91pkzMWuLG6UOg4M/HeodmlDw9IV3Io5VU03mjm9d7DDowS/6q+8fvrqZSdt1u6'
    b'FMmKXzinpbPMSmJiBgPFo5vPXgp7rUq26BLFuXHr10+oXxUeJdmeKnpr87Kd888XFSW2cN6EudjXUsAtLZ+/doyR'
    b'UXPsiVpAD5zxVMiVe4X6dh+feKTUzEiMv1v4xmX53doj3k0lUpcHNx5MxDeo0lfTlIS0Jc8eP/NRDJeRDt56b3H2'
    b'vbJwuSSimtfYfe5znVW9fqDgmxhKc4D1z9950ldedx3MczkzZss8wux+u6elKS/trivZyk69jXbNsA45Mf5OiNnN'
    b'yNKTLG5jSLxs4ZlTLHFF0LxR6ooH7Q2ELl8p735rPu/nYm6o/Lt0ljSkaUNWZk2kxe9OpMsfCJKXoFzJ6uBQ4pDG'
    b'/vz7OjOlLqrMUxnLjMVqvCL5EVkD24fCGfZXeR3+lfvIH/YeUtLcTi7MfToePLC8leDfHLbqeO6Im0xrffd+JbM/'
    b'SXewUht0Kmwg6orqYqWp03PmuYu+6MP9PXmmPvX92CZHVtX5R/n2I9pD5J6o8SBr0krKJ/FjrLnvswIVoQWOrKNZ'
    b'karcWWon7uD8BRtUrpn9PMBRw/Tf5SG/wi9wddjt1YTf0aSp14rLBW5wRAYmCNXwziKABBs7w4uJXyIByLy/+qsQ'
    b'hpFDmH7MEXejrtgo35i6Xu4fmaM/P2e94yzr7CyNe5Nv0mGOh/0Xc0VsxNN4WxJs4F1e8X/t5E9Q6dXs'
)).replace(b'@PROFILE@', e.PROFILE['RGB'])
color10 = zlib.decompress(b64decode(
    b'eNpjYGCQSCupLMhIzaxgAILczDRDCJuxLje1JJEBAhQzUnKKoGyGgszkEgY0oJSZk58MYrg4MDACIRAwzoPQQGAG'
    b'xMqZmXlpYB5IVBTISWWC8jLKkg1BTL6CzJJcuJJ/mQVFBUD6XmZBcj6QLgcqc2Zk4QAy5+4AKZL7wPDn769fDAz8'
    b'zAlAHeIOjDyM//+DFDCDVTADlexickgEymk7MTKiSiywaXSPTt01ySt7dkNbMxNI0AhEMAkkAdWzuzAeLNqg5AC0'
    b'RTg5P6coLzmnAijMy8DWABQSySwuSIV6rQyIA4BYIzknEeTaUqjr/UH0fyAA0kwwGogFCjIrMkEambm4uICURGZB'
    b'LiyUgQHH2sjEzNoCZNvlpiSCQtlIg3E9247kDXf+Hz5dX/1P/Osv+RfnjeofKWcI75fc79t+qe9msLenCMO5a0Aj'
    b'mZYwTFd5AABidWTP'
))
color12 = zlib.decompress(b64decode(
    b'eNpjYGCQSCupLMhIzaxgAILczDRDCJuxLje1JJEBAhQzUnKKoGyGgszkEgY0oJSZk58MYrg4MDACIRAwzoPQQGAG'
    b'xMqZmXlpYB5IVBTISWWC8jLKkg1BTL6CzJJcuJJ/mQVFBUD6XmZBcj6QLgcqc2Zk4QAyZ+4AKZL7wPDn758/DAz8'
    b'zAlAHeIOjDyM//+DFDCDVTADlexickgEymk7MTKiSiywaXSP9IpeqbJs5w6ODAMFoCgziGBQTAKqZ3dhPFi0QckB'
    b'aItwcn5OUV5yTgVQmJeBrQEoJJJZXJAK9VoZEAcAsUZyTiLItaVQ1/uD6P9AAKSZYDQQCxRkVmSCNDLz8PAAKYnM'
    b'glxYKAMDjrWRiZm1Bci2y01JBIWykQbjerYdyRvu/D/cUF/9T6Lyl/yLC6vqHylnCO+X3O/bfqnvZrC3pwjDuWtA'
    b'I5mWMExXeQAAE41kOw=='
))


def load(path):
    return e.handle(['info', e.pack(str(path))])


def run(root):
    path = root / 'фото без расширения'
    path.write_bytes(combined)
    assert photoimport.detect(path, combined[:4096]) == 'heic'
    assert photoimport.detect(path, b'\0\0\0\x14ftypmif1\0\0\0\0mif1') == 'heif'
    for brand in (b'avif', b'avis'):
        assert photoimport.detect(path, b'\0\0\0\x14ftypmif1\0\0\0\0' + brand) is None
    assert photoimport.detect(path, b'\0\0\0\x10ftypmp42\0\0\0\0heic') is None
    avif = root / 'не HEIC.heic'
    Image.new('RGB', (32, 24), 'blue').save(avif, format='AVIF')
    assert load(avif)[1] == 'AVIF'
    assert photoimport._decoder.cache_info().currsize == 0
    row = load(path)
    assert row[1:5] == ['TIFF', len(combined), 1, '73 × 121 px'], row
    assert row[5].startswith('@HEIC|' + path.name + '|') and 'основной снимок' in row[5]
    assert path.read_bytes() == combined
    tmp = Path(row[0])
    with Image.open(tmp) as im:
        assert im.info['icc_profile'] == e.PROFILE['RGB']
        assert im.info['dpi'] == (150., 300.), im.info
        assert im.mode == 'RGBA' and im.size == (73, 121)
        assert im.getpixel((32, 5))[0] > 170
        assert 30 <= im.getpixel((32, 25))[3] <= 36
        assert im.getpixel((32, 115))[1] > 185
    print('HEIC content, AVIF dispatch, primary photo, rotation, alpha, DPI and ICC OK')
    source = e.Source(tmp, [0], False, '1')
    opt = e.Options('PDF', 'auto', 0, 0, 'fit', 0, cfg={'mode': 'digital', 'threshold': '300'})
    assert production.report('preview', [source], opt)[0]
    pdf = root / 'мой снимок.pdf'
    e.export([source], opt, 'merge', pdf, False)
    assert e.info(pdf)[:3] == ('PDF', pdf.stat().st_size, 1)
    target = root / 'точная копия.tif'
    e.export([source], e.Options('TIFF', 'auto', 0, 0, 'fit', 0), 'merge', target, False)
    assert target.read_bytes() == tmp.read_bytes()
    print('HEIC preview, PDF export and lossless TIFF export OK')

    for data in (color10, color12):
        hdr = root / 'Цвет.heif'
        hdr.write_bytes(data)
        row = load(hdr)
        assert '16 бит' in row[5]
        file = Path(row[0])
        assert tiffio.describe(file).bits == 16
        im = tiffio._open(file, 0)
        rgb = im.getpoint(59, 39)
        assert im.width == 117 and im.height == 79
        assert 52000 < rgb[0] < 54000 and 0 < rgb[1] < 800 and rgb[2] > 65000, rgb
        del im
    print('HEIC 10 and 12 bits retained as full-range 16-bit TIFF OK')

    broken = root / 'битый.heic'
    broken.write_bytes(combined[:28])
    before = set(root.iterdir())
    try:
        load(broken)
    except ValueError as exc:
        assert 'HEIC' in str(exc)
    else:
        raise AssertionError('Expected corrupt HEIC to fail')
    assert before == set(root.iterdir()) and broken.read_bytes() == combined[:28]
    archive = root / 'набор.zip'
    with zipfile.ZipFile(archive, 'w') as z:
        z.write(broken, 'bad.heic')
        z.write(path, 'фото.tif')
    rows = load(archive)
    assert rows[1::6] == ['ERROR', 'TIFF'], rows
    assert rows[11].startswith('@HEIC|фото.tif|') and Path(rows[6]).is_file()
    print('Corrupt input cleanup and partial ZIP import OK')


with tempfile.TemporaryDirectory() as work:
    initial = archives.ROOT
    try:
        archives.ROOT = Path(work)
        run(archives.ROOT)
    finally:
        archives.ROOT = initial
