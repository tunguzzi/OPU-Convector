"""Recognise containers before opening archives. All results belong to the session."""
import os
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path
from functools import lru_cache

import archives

WORD={'docx','docm','dotx','dotm','odt','ott'}
SLIDES={'pptx','pptm','ppsx','ppsm','potx','potm','odp','otp'}
TABLES={'xlsx','xlsm','xltx','xltm','xls','xlt','ods','ots','fods','csv','tsv'}
TEXT={'txt','md','log'}
DRAW={'odg','cdr','wmf','emf'}
LEGACY={'doc','dot','ppt','pps','pot','rtf','xlsb','wps'}|DRAW
OLE=b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'
ODF={'text':'odt','text-template':'ott','spreadsheet':'ods','spreadsheet-template':'ots',
     'presentation':'odp','presentation-template':'otp','graphics':'odg'}
MIME='application/vnd.oasis.opendocument.'

def detect(path,head):
    ext=path.suffix.lower().lstrip('.')
    if head.startswith(b'PK'):
        with zipfile.ZipFile(path) as z:
            names=z.NameToInfo
            if 'mimetype' in names and z.getinfo('mimetype').file_size<180:
                mime=z.read('mimetype').decode('ascii','ignore').strip()
                if mime.startswith(MIME):
                    return ODF.get(mime[len(MIME):])
            for member,variants,kind in (
                ('word/document.xml',{'docx','docm','dotx','dotm'},'docx'),
                ('xl/workbook.xml',{'xlsx','xlsm','xltx','xltm'},'xlsx'),
                ('ppt/presentation.xml',{'pptx','pptm','ppsx','ppsm','potx','potm'},'pptx'),
                ('xl/workbook.bin',{'xlsb'},'xlsb')):
                if member in names and '[Content_Types].xml' in names:
                    return ext if ext in variants else kind
        return None
    if head.startswith(OLE):
        from xlrd.compdoc import CompDoc
        import mmap,io
        try:
            with path.open('rb') as f, mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as mapped:
                doc=CompDoc(mapped,logfile=io.StringIO())
                entries={node.name.lower() for node in doc.dirlist}
        except Exception as err:
            raise ValueError('Не удалось прочитать структуру старого документа Office.') from err
        if 'encryptedpackage' in entries or 'encryptioninfo' in entries:
            raise ValueError('Документ Office защищён паролем. Сохраните копию без пароля.')
        if 'workbook' in entries or 'book' in entries:return 'xls'
        if 'worddocument' in entries:return 'doc'
        if 'powerpoint document' in entries:return 'ppt'
        if ext in LEGACY:return ext
        raise ValueError('Тип составного документа не распознан. Экспортируйте его в PDF.')
    if head.startswith(b'{\\rtf'):return 'rtf'
    if ext in TEXT|{'csv','tsv','fods','wps'}:
        if head.startswith((b'%PDF-',b'\xff\xd8',b'\x89PNG',b'II\x2a',b'MM\x00',b'GIF',b'RIFF')):return None
        return ext
    return None

@lru_cache(maxsize=1)
def libreoffice():
    if os.name!='nt':
        found=shutil.which('soffice')
        return Path(found) if found else None
    import winreg
    roots=[]
    for variable in ('ProgramW6432','ProgramFiles','ProgramFiles(x86)'):
        if os.environ.get(variable):
            roots.append(Path(os.environ[variable])/'LibreOffice'/'program')
    for mask in (winreg.KEY_WOW64_64KEY,winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SOFTWARE\LibreOffice\UNO\InstallPath',0,winreg.KEY_READ|mask) as key:
                roots.append(Path(winreg.QueryValue(key,None)))
        except OSError:pass
    for root in roots:
        for name in ('soffice.com','soffice.exe'):
            candidate=root/name
            if candidate.is_absolute() and candidate.is_file():return candidate

def limits(path):
    if not zipfile.is_zipfile(path):return
    with zipfile.ZipFile(path) as z:
        entries=z.infolist()
        if len(entries)>25000 or sum(item.file_size for item in entries)>1024**3:
            raise ValueError('Слишком объёмное содержимое документа. Сохраните его в PDF в исходном редакторе.')
        if any(f.flag_bits&1 for f in entries):
            raise ValueError('Документ защищён паролем.')

def convert_lo(command,source,kind,out,checkpoint):
    """Use a fresh profile. Never attach to a user's running Office session."""
    with tempfile.TemporaryDirectory(dir=out.parent,prefix='convert-') as tmp:
        folder=Path(tmp).resolve()
        profile=folder/'profile'
        (profile/'user').mkdir(parents=True)
        (profile/'user'/'registrymodifications.xcu').write_text("""<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>
<item oor:path="/org.openoffice.Office.Calc/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>2</value></prop></item>
<item oor:path="/org.openoffice.Office.Writer/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>2</value></prop></item>
</oor:items>""",encoding='utf8')
        local=folder/('input.'+kind)
        with source.open('rb') as src,local.open('wb') as dst:
            for chunk in iter(lambda:src.read(1024*1024),b''):
                checkpoint()
                dst.write(chunk)
        pdf_filter='calc_pdf_Export' if kind in TABLES|{'xlsb'} else 'impress_pdf_Export' if kind in SLIDES|{'ppt','pps','pot'} else 'draw_pdf_Export' if kind in DRAW else 'writer_pdf_Export'
        method='pdf:'+pdf_filter+':{"ReduceImageResolution":{"type":"boolean","value":"false"},"UseLosslessCompression":{"type":"boolean","value":"true"},"ExportFormFields":{"type":"boolean","value":"false"}}'
        args=[str(command),'-env:UserInstallation='+profile.as_uri(),'--headless','--nologo','--nodefault','--norestore','--nofirststartwizard','--convert-to',method,'--outdir',str(folder),str(local)]
        opts=dict(cwd=folder,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        if os.name=='nt':opts['creationflags']=subprocess.CREATE_NO_WINDOW
        proc=subprocess.Popen(args,**opts)
        deadline=time.monotonic()+180
        try:
            while proc.poll() is None:
                checkpoint()
                if time.monotonic()>deadline:
                    raise TimeoutError('LibreOffice не закончил преобразование за 3 минуты.')
                try:proc.wait(timeout=.12)
                except subprocess.TimeoutExpired:pass
        except BaseException:
            if os.name=='nt':
                import psutil
                try:
                    children=psutil.Process(proc.pid).children(recursive=True)
                    for child in children:
                        try:child.terminate()
                        except psutil.Error:pass
                    psutil.wait_procs(children,timeout=2)
                except psutil.Error:pass
            proc.kill()
            proc.wait()
            raise
        file=folder/'input.pdf'
        if proc.returncode or not file.is_file() or file.stat().st_size<16:
            raise ValueError('LibreOffice не смог подготовить PDF. Проверьте пароль и целостность документа.')
        file.replace(out)

def plain_text(path,out,checkpoint):
    if path.stat().st_size>16*1024**2:raise ValueError('Текстовый документ больше 16 МБ. Разделите его на части.')
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A4
    import officefonts
    officefonts.register()
    raw=path.read_bytes()
    if raw[:2] in (b'\xff\xfe',b'\xfe\xff'):text=raw.decode('utf-16')
    else:
        try:text=raw.decode('utf-8-sig')
        except UnicodeDecodeError:text=raw.decode('cp1251',errors='replace')
    if '\x00' in text or not text.strip():raise ValueError('В файле нет читаемого текста.')
    w,h=A4
    page=canvas.Canvas(str(out),pagesize=A4,pageCompression=1)
    page.setTitle(path.stem)
    y=h-51
    page.setFont('Opu',11)
    from reportlab.pdfbase.pdfmetrics import getFont
    font=getFont('Opu').face
    widths=font.charWidths
    def lines(line):
        start=0
        used=0
        space=-1
        for i,ch in enumerate(line):
            used+=widths.get(ord(ch),font.defaultWidth)*.011
            if used>w-84:
                cut=space+1 if space>start else i
                yield line[start:cut].rstrip()
                start=cut
                used=sum(widths.get(ord(s),font.defaultWidth) for s in line[start:i+1])*.011
            if ch.isspace():space=i
        yield line[start:]
    for row in text.splitlines():
        checkpoint()
        for line in lines(row.expandtabs(4)):
            if y<42:
                if page.getPageNumber()>=5000:raise ValueError('Текст займёт больше 5000 страниц.')
                page.showPage()
                page.setFont('Opu',11)
                y=h-51
            page.drawString(42,y,line)
            y-=15
    page.save()
    return []

def render(path,kind,identify,member=False):
    """A converted PDF is the only print source, including for preview and zoom."""
    checkpoint=archives.checkpoint
    checkpoint()
    root=None
    if member:
        dest=path.parent
    else:
        root=Path(tempfile.mkdtemp(dir=archives.ROOT,prefix='imports-'))
        dest=root/'0'
        dest.mkdir()
    out=dest/((path.stem[:100].rstrip(' .') or 'Документ')+'.pdf')
    if out==path:out=dest/(out.stem+'_импорт.pdf')
    try:
        if kind in WORD|SLIDES|TABLES|LEGACY:limits(path)
        command=libreoffice()
        notes=[]
        method='Встроенный импорт'
        if command and kind not in TEXT|{'csv','tsv'}:
            try:
                convert_lo(command,path,kind,out,checkpoint)
                method='LibreOffice'
                if kind in DRAW:notes.append('После импорта в LibreOffice Draw проверьте границы страницы, цвета и шрифты.')
            except InterruptedError:raise
            except (OSError,ValueError) as err:
                if kind in LEGACY:raise
                notes.append('LibreOffice не смог открыть документ. Использован встроенный импорт.')
        if method!='LibreOffice':
            if kind in LEGACY:
                raise ValueError(f'Для {kind.upper()} нужен установленный LibreOffice. Можно также открыть файл в редакторе и сохранить в PDF.')
            if kind in TEXT:
                notes.extend(plain_text(path,out,checkpoint))
            else:
                if kind in TABLES:
                    from tablelayout import render as reader
                else:
                    from officelayout import render as reader
                notes.append('Проверьте шрифты и расположение элементов. Для точной вёрстки сохраните PDF в исходном редакторе.')
                notes.extend(reader(path,kind,out,checkpoint) or [])
        checkpoint()
        _,_,pages,detail,_=identify(out)
        warning='\n'.join(dict.fromkeys(notes))
        return [str(out),'PDF',path.stat().st_size,pages,detail,'|'.join(('@'+kind.upper(),path.name,method,warning))]
    except BaseException:
        if root:shutil.rmtree(root,ignore_errors=True)
        elif out!=path:out.unlink(missing_ok=True)
        raise

