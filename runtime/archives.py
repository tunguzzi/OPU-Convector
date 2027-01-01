"""RAR transport. Read via the redistributable UnRAR DLL, write via WinRAR or RAR5 Store."""
import ctypes as c
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import zlib

ROOT = Path(__file__).resolve().parent
UNRAR = ROOT / "UnRAR64.dll"
LIMIT = 8 * 1024**3
RESERVE = 128 * 1024**2
SIGNATURE = b"Rar!\x1a\x07"


def checkpoint():
    if (ROOT / 'cancel.job').exists():
        raise InterruptedError("Операция отменена")


def check_space(amount):
    free = shutil.disk_usage(ROOT).free
    if amount + RESERVE > free:
        raise ValueError(f'На диске временных файлов недостаточно места. '
                         f'Нужно {(amount + RESERVE)/1024**2:.0f} МБ, свободно {free/1024**2:.0f} МБ.')


def check_limits(count, total):
    if count > 5000 or total > LIMIT:
        raise ValueError('В архиве больше 5000 записей или 8 ГБ данных. Добавьте макеты частями.')


def record(rows, path, identify):
    checkpoint()
    try:
        meta = identify(path)
    except InterruptedError:
        raise
    except Exception as exc:
        path.unlink(missing_ok=True)
        reason = str(exc) or 'Не удалось прочитать файл.'
        if reason.startswith('cannot identify image file'):
            reason = 'Неизвестный формат или повреждённое изображение.'
        rows.extend([str(path), 'ERROR', '', '', reason, ''])
    else:
        rows.extend(meta if len(meta)==6 else [str(path), *meta])


def selected(wanted, slot, name):
    """Keep the original slot as well as the basename when retrying duplicates."""
    if wanted is None:
        return True
    key = f'{slot}|{name}'
    if key not in wanted:
        return False
    wanted.remove(key)
    return True


def finish(root, rows, wanted):
    checkpoint()
    if wanted:
        raise ValueError('Состав или порядок файлов архива изменился. Добавьте исправленные макеты отдельно.')
    if not rows:
        raise ValueError('В архиве нет доступных изображений или PDF.')
    if all(fmt == 'ERROR' for fmt in rows[1::6]):
        shutil.rmtree(root, ignore_errors=True)
    return rows


def check(code):
    if not code:
        return
    if code in (22, 24):
        raise ValueError("RAR защищён паролем. Откройте его в архиваторе и добавьте макеты отдельно.")
    if code in (25, 26):
        raise ValueError("Слишком большой словарь RAR.")
    raise ValueError(f"Ошибка чтения RAR ({code}). Проверьте целостность архива.")


def read(path, identify, wanted=None):
    checkpoint()
    # Receive bytes only. No path, link, stream name or permission from RAR
    # is ever handed to the OS for extraction.
    callback = c.WINFUNCTYPE(c.c_int, c.c_uint, c.c_ssize_t, c.c_ssize_t, c.c_ssize_t)
    u, p = c.c_uint32, c.c_void_p

    class Archive(c.Structure):
        _pack_ = 1
        _fields_ = [('ansi', p), ('name', c.c_wchar_p), ('mode', u), ('result', u),
                    ('comment', p), ('comment_info', u*3), ('flags', u), ('callback', callback),
                    ('userdata', p), ('options', u), ('wcomment', p), ('zone', p),
                    ('write_limit', u), ('memory', u), ('time', u), ('reserved', u*20)]

    class Header(c.Structure):
        _pack_ = 1
        _fields_ = [('arc', c.c_char*1024), ('arcw', c.c_wchar*1024),
                    ('ansi', c.c_char*1024), ('name', c.c_wchar*1024), ('flags', u),
                    ('packed', u*2), ('size', u), ('high', u), ('attributes', u*6),
                    ('comment', p), ('misc', u*5), ('hash', c.c_char*32), ('redirection', u),
                    ('rest', c.c_byte*4096)]

    lib = c.WinDLL(str(UNRAR))
    lib.RAROpenArchiveEx.argtypes = [c.POINTER(Archive)]
    lib.RAROpenArchiveEx.restype = p
    lib.RARReadHeaderEx.argtypes = [p, c.POINTER(Header)]
    lib.RARProcessFileW.argtypes = [p, c.c_int, p, p]
    lib.RARCloseArchive.argtypes = [p]
    target = None
    remaining = 0
    failure = None

    @callback
    def receive(msg, unused, data, count):
        nonlocal remaining, failure
        if msg != 1:
            return -1  # no volume changes or password prompts
        if target is None:
            return 1
        if count < 0 or count > remaining:
            return -1
        try:
            checkpoint()
            if remaining >> 25 != (remaining-count) >> 25:
                check_space(remaining)
            target.write(c.string_at(data, count))
            remaining -= count
            return 1
        except Exception as exc:
            failure = exc
            return -1

    request = Archive(name=str(path.resolve()), mode=1, callback=receive)
    handle = lib.RAROpenArchiveEx(c.byref(request))
    if not handle:
        check(request.result or 13)
    root = None
    try:
        if request.flags & 128:
            check(22)
        if request.flags & 1:
            raise ValueError("Сначала распакуйте многотомный RAR в отдельную папку.")
        root = Path(tempfile.mkdtemp(dir=ROOT, prefix="imports-"))
        rows, total = [], 0
        for index in range(5001):
            checkpoint()
            header = Header()
            code = lib.RARReadHeaderEx(handle, c.byref(header))
            if code == 10:
                break
            check(code)
            if header.flags & 4:
                check(22)
            size = header.size + (header.high << 32)
            total += size
            check_limits(index+1, total)
            if header.flags & 32 or header.redirection or not size:
                check(lib.RARProcessFileW(handle, 0, None, None))
                continue
            # Keep the display name but isolate duplicate names and omit dangerous suffixes.
            name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', Path(header.name).name).strip(" .")
            if not name or os.path.isreserved(name):
                name = f"Макет_{index+1}"
            name = name[:108].rstrip(' .')
            if not selected(wanted, index, name):
                check(lib.RARProcessFileW(handle, 0, None, None))
                continue
            item = root / str(index)
            item.mkdir()
            raw = item / 'data.bin'
            remaining = size
            check_space(size)
            with raw.open("xb") as target:
                result = lib.RARProcessFileW(handle, 1, None, None)
                if failure is not None:
                    raise failure
                check(result)
            target = None
            if remaining:
                check(12)
            result = item / name
            if result != raw:
                raw.rename(result)
            record(rows, result, identify)
        return finish(root, rows, wanted)
    except Exception:
        if root:
            shutil.rmtree(root, ignore_errors=True)
        raise
    finally:
        lib.RARCloseArchive(handle)


def vint(n):
    buf = bytearray()
    while n >= 128:
        buf.append(128 | (n & 127))
        n >>= 7
    buf.append(n)
    return bytes(buf)


def block(payload):
    header = vint(len(payload)) + payload
    return struct.pack("<I", zlib.crc32(header)) + header


def store(files, dest):
    """Emit the documented RAR 5 container with CRC32 and uncompressed file data."""
    with dest.open("xb") as output:
        output.write(SIGNATURE + b"\x01\x00" + block(bytes([1, 0, 0])))
        for f in files:
            name, size = f.name.encode("utf8"), vint(f.stat().st_size)
            with f.open('rb') as src:
                crc = 0
                for chunk in iter(lambda: src.read(1048576), b""):
                    checkpoint()
                    crc = zlib.crc32(chunk, crc)
                output.write(block(b"\x02\x02" + size + b"\x04" + size + b"\x20" +
                                   struct.pack("<I", crc) + b"\x00\x00" + vint(len(name)) + name))
                src.seek(0)
                for chunk in iter(lambda: src.read(1048576), b""):
                    checkpoint()
                    output.write(chunk)
        output.write(block(bytes([5, 4, 0])))


def compressor():
    paths = []
    if os.name == 'nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                    r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\WinRAR.exe") as key:
                paths.append(Path(winreg.QueryValue(key, None).strip('"')).parent)
        except OSError:
            pass
    for key in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        if os.environ.get(key):
            paths.append(Path(os.environ[key]) / "WinRAR")
    for folder in paths:
        cli = folder / 'Rar.exe'
        if cli.is_absolute() and cli.is_file():
            return cli


def create(files, dest):
    checkpoint()
    if dest.exists():
        raise FileExistsError(dest)
    try:
        method = _create(files, dest)
        checkpoint()
        return method
    except Exception:
        dest.unlink(missing_ok=True)
        raise


def _create(files, dest):
    cli = compressor()
    if cli:
        # Only the PDFs created in the empty staging directory are visible here.
        with subprocess.Popen([str(cli), "a", "-cfg-", "-idq", "-ep", "-m4",
                                 "-y", str(dest.resolve()), "*.pdf"], cwd=files[0].parent,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, creationflags=0x08000000) as result:
            try:
                while result.poll() is None:
                    checkpoint()
                    try:
                        result.wait(timeout=.2)
                    except subprocess.TimeoutExpired:
                        pass
            except Exception:
                result.terminate()
                raise
        if result.returncode or not dest.is_file():
            raise ValueError(f"Ошибка WinRAR ({result.returncode}). Проверьте место на диске.")
        return "compressed"
    store(files, dest)
    return "store"


def import_packed(path, identify, seven, wanted=None):
    """Stream members into isolated files. Never trust a member's path."""
    import zipfile
    checkpoint()
    root = Path(tempfile.mkdtemp(dir=ROOT, prefix="imports-"))
    members = []
    remaining = LIMIT
    slot = 0

    def member(filename):
        nonlocal slot
        checkpoint()
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', filename.replace('\\', '/').split('/')[-1]).strip(' .')
        if not name or (hasattr(os.path, 'isreserved') and os.path.isreserved(name)):
            name = 'Макет'
        name = name[:108].rstrip(' .')
        index = slot
        slot += 1
        if selected(wanted, index, name):
            return Member(index, name)

    class Member:
        def __init__(self, index, name):
            folder = root / str(index)
            folder.mkdir()
            self.path = folder / name
            self.error = None
            self.file = self.path.open("x+b")
            members.append(self)

        def write(self, data):
            nonlocal remaining
            checkpoint()
            if remaining >> 25 != (remaining-len(data)) >> 25:
                check_space(len(data))
            remaining -= len(data)
            if remaining < 0:
                raise ValueError('После распаковки объём превысит 8 ГБ.')
            return self.file.write(data)

        def read(self, size=None):
            return self.file.read(size)

        def seek(self, offset, whence=0):
            return self.file.seek(offset, whence)

        def flush(self):
            self.file.flush()

        def size(self):
            return self.path.stat().st_size

        def close(self):
            self.file.close()

    try:
        if seven:
            import py7zr
            from py7zr.io import NullIO, WriterFactory

            class Skip(NullIO):
                # Solid blocks still require decompression of earlier members.
                def write(self, data):
                    checkpoint()
                    return len(data)

            class Files(WriterFactory):
                def create(self, filename):
                    return member(filename) or Skip()

            # A file object also keeps extraction serial, so all members share
            # one byte budget even in a 7z with independent compressed blocks.
            with path.open('rb') as raw, py7zr.SevenZipFile(raw, 'r', max_extract_size=LIMIT) as arc:
                if arc.needs_password():
                    raise ValueError('Архив защищён паролем.')
                items = arc.list()
                total = sum(f.uncompressed or 0 for f in items)
                check_limits(len(items), total)
                if wanted is None:
                    check_space(total)
                arc.extractall(factory=Files())
        else:
            with zipfile.ZipFile(path, metadata_encoding='cp866') as arc:
                items = arc.infolist()
                total = sum(f.file_size for f in items)
                check_limits(len(items), total)
                if wanted is None:
                    check_space(total)
                for f in items:
                    if f.is_dir() or not f.file_size:
                        continue
                    out = member(f.filename)
                    if out is None:
                        continue
                    try:
                        if wanted is not None:
                            check_space(f.file_size)
                        if f.flag_bits & 1:
                            out.error = 'Файл защищён паролем.'
                            continue
                        with arc.open(f) as stream:
                            shutil.copyfileobj(stream, out, 262144)
                    except (zipfile.BadZipFile, zlib.error, NotImplementedError):
                        out.error = 'Запись ZIP повреждена или использует неподдерживаемое сжатие.'
                    finally:
                        out.close()
        rows = []
        for f in members:
            f.close()
            if f.error:
                f.path.unlink(missing_ok=True)
                rows.extend([str(f.path), 'ERROR', '', '', f.error, ''])
            else:
                record(rows, f.path, identify)
        return finish(root, rows, wanted)
    except Exception:
        for f in members:
            f.close()
        shutil.rmtree(root, ignore_errors=True)
        raise
