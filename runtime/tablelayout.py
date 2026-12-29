"""Local spreadsheet print layout. No macros, network, formula evaluation or temporary CSV."""
import csv
import io
import math
import posixpath
import re
import struct
import zipfile
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path

from defusedxml import ElementTree as xml
from defusedxml.common import DefusedXmlException
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.units import mm
import officefonts


# Bounds also apply to implicit repetitions in ODS and far-apart worksheet cells.
MAX_CELLS = 250_000
MAX_TEXT = 12_000_000
MAX_PAGES = 2_000
MAX_ROWS = 150_000
MAX_COLS = 2_048
TOO_LARGE = "Таблица слишком велика для встроенного просмотра. Сохраните нужную область в PDF из редактора."
NO_CACHE = "В некоторых ячейках нет готового значения формулы. Пересчитайте книгу и сохраните её в редакторе."
CACHED = "Формулы показаны по сохранённым значениям без пересчёта."
DRAWINGS = "Некоторые рисунки, диаграммы или объекты листа не перенесены. Проверьте макет в предпросмотре."
CUSTOM = "Сложное оформление таблиц может отличаться от оригинала."
PAPERS = {1:(215.9,279.4), 3:(279.4,431.8), 4:(431.8,279.4), 5:(215.9,355.6),
          6:(139.7,215.9), 7:(184.15,266.7), 8:(297,420), 9:(210,297), 11:(148,210),
          12:(257,364), 13:(182,257), 14:(215.9,330.2), 66:(420,594), 70:(105,148)}
BLACK = '19191B'
WHITE = 'FFFFFF'
PALETTE = ("000000 FFFFFF FF0000 00FF00 0000FF FFFF00 FF00FF 00FFFF "
           "000000 FFFFFF FF0000 00FF00 0000FF FFFF00 FF00FF 00FFFF "
           "800000 008000 000080 808000 800080 008080 C0C0C0 808080 "
           "9999FF 993366 FFFFCC CCFFFF 660066 FF8080 0066CC CCCCFF "
           "000080 FF00FF FFFF00 00FFFF 800080 800000 008080 0000FF "
           "00CCFF CCFFFF CCFFCC FFFF99 99CCFF FF99CC CC99FF FFCC99 "
           "3366FF 33CCCC 99CC00 FFCC00 FF9900 FF6600 666699 969696 "
           "003366 339966 003300 333300 993300 993366 333399 333333").split()
DEFAULT_THEME = 'FFFFFF 000000 E7E6E6 44546A 4472C4 ED7D31 A5A5A5 FFC000 5B9BD5 70AD47 0563C1 954F72'.split()
GRID = (.35, 'CAD0D8', False)


def _truth(v):
    return str(v).lower() in ('true','1','yes','on')


def _number(v, fallback, low=0, high=10000):
    try:
        n = float(v)
        return min(high,max(low,n)) if math.isfinite(n) else fallback
    except (TypeError, ValueError):
        return fallback


def _length(v, fallback):
    m = re.fullmatch(r'([0-9.]+)(cm|mm|pt|in|pc|px)?', str(v))
    if not m:
        return fallback
    return _number(m[1],0)*{'cm':10*mm,'mm':mm,'in':72,'pt':1,'pc':12,'px':.75,None:1}[m[2]]


def _rgb(value, default=None):
    if value and re.fullmatch(r'#?(?:[A-Fa-f0-9]{2})?[A-Fa-f0-9]{6}',value):
        return value[-6:].upper()
    return default


def _address(ref):
    m = re.fullmatch(r'\$?([A-Za-z]{1,3})\$?(\d{1,7})',ref)
    if not m:
        raise ValueError("Неверный адрес ячейки таблицы.")
    col = 0
    for ch in m[1].upper():
        col = col*26+ord(ch)-64
    row = int(m[2])
    if not 1<=row<=1048576 or col>16384:
        raise ValueError("Адрес ячейки за пределами листа.")
    return row-1, col-1


def _range(ref):
    a, _, b = ref.partition(':')
    y,x = _address(a)
    bottom,right = _address(b or a)
    return y,x,max(y,bottom),max(x,right)


def _font(bold=False,italic=False):
    return 'Opu'+('Bold' if bold else '')+('Italic' if italic else '')


@dataclass(frozen=True)
class Style:
    font: str = 'Opu'
    size: float = 10
    color: str = BLACK
    fill: str = None
    h: str = 'general'
    v: str = 'bottom'
    wrap: bool = False
    underline: bool = False
    borders: tuple = (None,)*4  # left, top, right, bottom
    fmt: str = ''


DEFAULT = Style()


@dataclass
class Sheet:
    name: str
    paper: tuple = (210*mm,297*mm)
    orientation: str = ''
    margins: tuple = (14*mm,15*mm,14*mm,15*mm)
    scale: float = 1
    fit_w: int = 0
    fit_h: int = 0
    center_x: bool = False
    center_y: bool = False
    grid: bool = False
    across: bool = False
    auto: bool = False
    default_w: float = 51
    default_h: float = 15
    cells: dict = field(default_factory=dict)
    widths: dict = field(default_factory=dict)
    heights: dict = field(default_factory=dict)
    merges: dict = field(default_factory=dict)
    images: list = field(default_factory=list)
    areas: list = field(default_factory=list)
    row_breaks: set = field(default_factory=set)
    col_breaks: set = field(default_factory=set)
    title_rows: tuple = ()
    title_cols: tuple = ()
    last_r: int = -1
    last_c: int = -1

    def extent(self,r,c):
        self.last_r = max(self.last_r,r)
        self.last_c = max(self.last_c,c)

    def put(self,job,r,c,text,style=DEFAULT,numeric=False):
        if not text and not style.fill and not any(style.borders):
            return
        text = str(text).replace('\r\n','\n').replace('\r','\n').replace('\t','    ')
        text = re.sub(r'[\x00-\x08\x0b-\x1f]', '', text)
        job.reserve(len(text))
        self.cells.setdefault(r,{})[c] = (text,style,numeric)
        self.extent(r,c)

    def merge(self,r,c,bottom,right):
        if r==bottom and c==right:
            return
        if len(self.merges)>=MAX_CELLS:
            raise ValueError(TOO_LARGE)
        self.merges[r,c] = bottom,right
        self.extent(bottom,right)


class Job:
    def __init__(self,checkpoint):
        self.checkpoint = checkpoint
        self.messages = {}
        self.xml_size = self.cells = self.text = self.pages = self.pixels = self.placements = 0

    def warn(self,message):
        self.messages[message] = None

    def reserve(self,length):
        self.cells += 1
        self.text += length
        if self.cells>MAX_CELLS or self.text>MAX_TEXT or length>65_536:
            raise ValueError(TOO_LARGE)
        if self.cells%512==0:
            self.checkpoint()

    def read(self,source,entry=None):
        """Read only specific XML parts. No extraction or entity expansion."""
        if entry is not None:
            try:
                info = source.getinfo(entry)
            except KeyError:
                return None
            if info.flag_bits&1:
                raise ValueError("Таблица защищена паролем.")
            size = info.file_size
        else:
            size = source.stat().st_size
        self.xml_size += size
        if size>32*1024**2 or self.xml_size>128*1024**2:
            raise ValueError(TOO_LARGE)
        self.checkpoint()
        with (source.open(info) if entry is not None else source.open('rb')) as stream:
            tree = xml.iterparse(stream,events=('start','end'),forbid_dtd=True)
            depth = count = 0
            for event,elem in tree:
                if event == 'end':
                    depth -= 1
                    continue
                count += 1
                depth += 1
                if count>800_000 or depth>100:
                    raise ValueError(TOO_LARGE)
                if count%8192==0:
                    self.checkpoint()
                elem.tag = elem.tag.rsplit('}',1)[-1]
                if elem.attrib:
                    elem.attrib = {k.rsplit('}',1)[-1]:v for k,v in elem.attrib.items()}
            return tree.root


BUILTIN = {1:'0',2:'0.00',3:'#,##0',4:'#,##0.00',5:'$#,##0',6:'$#,##0',7:'$#,##0.00',8:'$#,##0.00',
           9:'0%',10:'0.00%',11:'0.00E+00',14:'dd.mm.yyyy',15:'dd-mmm-yy',16:'dd-mmm',
           17:'mmm-yy',18:'h:mm AM/PM',19:'h:mm:ss AM/PM',20:'h:mm',21:'h:mm:ss',
           22:'dd.mm.yyyy h:mm',37:'#,##0',38:'#,##0',39:'#,##0.00',40:'#,##0.00',
           45:'mm:ss',46:'[h]:mm:ss',47:'mm:ss.0',49:'@'}


def _date(value,fmt,mac):
    if '[h]' in fmt:
        sec = round(value*86400)
        return f'{sec//3600}:{sec//60%60:02}:{sec%60:02}'
    epoch = datetime(1904,1,1) if mac else datetime(1899,12,30 if value>=60 else 31)
    dt = epoch+timedelta(seconds=round(value*86400))
    parts = []
    date = any(ch in fmt for ch in 'dy') or ('m' in fmt and not ('h' in fmt or 's' in fmt))
    if date:
        fields = []
        if 'd' in fmt: fields.append(f'{dt.day:02}')
        if 'm' in fmt: fields.append(f'{dt.month:02}')
        if 'y' in fmt: fields.append(str(dt.year) if 'yyyy' in fmt else f'{dt.year%100:02}')
        parts.append('.'.join(fields))
    if 'h' in fmt or 's' in fmt:
        parts.append(dt.strftime(('%H:' if 'h' in fmt else '')+'%M'+(':%S' if 's' in fmt else '')))
    return ' '.join(parts)


def _formatted(raw,fmt,mac=False):
    """Use cached numeric values. Never run expressions supplied by workbooks."""
    try:
        num = float(raw)
    except (ValueError,TypeError):
        return str(raw)
    if not math.isfinite(num):
        return str(raw)
    general = format(num,'.15g').replace('.',',')
    if not fmt or fmt.lower() in ('general','@'):
        return general
    fmt = fmt[:300].split(';')[0]
    simple = re.sub(r'"[^"]*"|\\.|\[(?!h\])[^\]]+\]|_.|\*.', '', fmt.lower())
    if re.search(r'[ydhs]|m{2}',simple):
        try:
            return _date(num,simple,mac) or general
        except (OverflowError,ValueError):
            return general
    pattern = re.search(r'[0#,]+(?:\.[0#]+)?',simple)
    if not pattern:
        return general
    units,_,fraction = pattern[0].partition('.')
    percent = '%' in simple
    value = num*100 if percent else num
    precision = min(15,len(fraction))
    if 'e+' in simple or 'e-' in simple:
        return f'{value:.{precision}E}'.replace('.',',')
    if not math.isfinite(value):
        return general
    result = format(abs(value),f'{"," if "," in units else ""}.{precision}f')
    if fraction.endswith('#'):
        main,_,frac = result.partition('.')
        frac = frac.rstrip('0').ljust(fraction.count('0'),'0')
        result = main+('.'+frac if frac else '')
    if units.count('0')>1:
        result = result.zfill(min(33,units.count('0'))+precision+int(precision>0))
    result = ('-' if value<0 else '')+result.replace(',',' ').replace('.',',')
    if percent: result += '%'
    # Currency codes in locale tags such as [$-409] have no printable symbol.
    currency = re.search(r'[₽€£¥$]', re.sub(r'\[\$(?=[^\]]*?\-)', '[', fmt))
    if currency:
        result += ' '+currency[0]
    else:
        suffix = re.search(r'"([^"]+)"\s*$',fmt)
        if suffix: result += suffix[1]
    return result


def _xcolor(node,theme,default=None):
    if node is None:
        return default
    value = _rgb(node.get('rgb'))
    for attr,palette in (('indexed',PALETTE),('theme',theme)):
        if attr in node.attrib:
            idx = int(node.get(attr))
            value = palette[idx] if 0<=idx<len(palette) else default
    if not value:
        return default
    tint = _number(node.get('tint'),0,-1,1)
    if tint:
        def tinted(ch):
            return round(ch*(1+tint) if tint<0 else ch+(255-ch)*tint)
        value = ''.join(f'{tinted(ch):02X}' for ch in bytes.fromhex(value))
    return value


def _xstyles(job,book):
    styles = job.read(book,'xl/styles.xml')
    if styles is None:
        return [DEFAULT]
    theme = DEFAULT_THEME.copy()
    root = job.read(book,'xl/theme/theme1.xml')
    if root is not None:
        for i,k in enumerate('lt1 dk1 lt2 dk2 accent1 accent2 accent3 accent4 accent5 accent6 hlink folHlink'.split()):
            swatch = root.find('.//clrScheme/'+k)
            if swatch is not None and len(swatch):
                theme[i] = _rgb(swatch[0].get('lastClr') or swatch[0].get('val'),theme[i])
    fmts = BUILTIN.copy()
    for f in styles.findall('numFmts/numFmt'):
        fmts[int(f.get('numFmtId'))] = f.get('formatCode','')[:300]
    fonts, fills, borders = [],[],[]
    for f in styles.findall('fonts/font'):
        def flag(k):
            item = f.find(k)
            return item is not None and item.get('val') not in ('0','false','none')
        size = f.find('sz')
        fonts.append(Style(font=_font(flag('b'),flag('i')),underline=flag('u'),
                           size=_number(size.get('val'),10,4,144) if size is not None else 10,
                           color=_xcolor(f.find('color'),theme,BLACK)))
    for f in styles.findall('fills/fill'):
        pattern = f.find('patternFill')
        fills.append(_xcolor(pattern.find('fgColor'),theme) if pattern is not None and
                     pattern.get('patternType') not in ('none','gray125',None) else None)
    for b in styles.findall('borders/border'):
        edges=[]
        for edge in ('left','top','right','bottom'):
            side=b.find(edge)
            kind=side.get('style') if side is not None else None
            if not kind or kind=='none':
                edges.append(None)
            else:
                width={'thick':1.7,'medium':1.1,'double':1.25,'hair':.25}.get(kind,.6)
                edges.append((width,_xcolor(side.find('color'),theme,BLACK),'dash' in kind.lower() or kind=='dotted'))
        borders.append(tuple(edges))
    result=[]
    for f in styles.findall('cellXfs/xf'):
        def lookup(items,attr,default):
            i = int(f.get(attr,'0'))
            return items[i] if 0<=i<len(items) else default
        a = f.find('alignment')
        align = a.attrib if a is not None else {}
        if align.get('textRotation','0')!='0':
            job.warn(CUSTOM)
        result.append(replace(lookup(fonts,'fontId',DEFAULT),fill=lookup(fills,'fillId',None),
                              borders=lookup(borders,'borderId',DEFAULT.borders),
                              fmt=fmts.get(int(f.get('numFmtId','0')),''),
                              h=align.get('horizontal','general'),v=align.get('vertical','bottom'),
                              wrap=_truth(align.get('wrapText'))))
    return result or [DEFAULT]


def _col_width(chars):
    return max(1, round(7*chars + (4 if chars<1 else 0))*.75)


def _paper(s,code,landscape):
    if code in PAPERS:
        s.paper = tuple(value*mm for value in PAPERS[code])
    if landscape in ('portrait','landscape'):
        s.orientation = landscape


def _xprint(s,data,definitions,index,job):
    setup = data.find('pageSetup')
    if setup is not None:
        _paper(s,int(setup.get('paperSize','9')),setup.get('orientation'))
        if 'paperWidth' in setup.attrib and 'paperHeight' in setup.attrib:
            s.paper = (_length(setup.get('paperWidth'),s.paper[0]),_length(setup.get('paperHeight'),s.paper[1]))
        s.across = setup.get('pageOrder')=='overThenDown'
        opts = data.find('sheetPr/pageSetUpPr')
        if ((opts is not None and _truth(opts.get('fitToPage')))
            or ('scale' not in setup.attrib and ('fitToWidth' in setup.attrib or 'fitToHeight' in setup.attrib))):
            s.fit_w=int(_number(setup.get('fitToWidth'),1))
            s.fit_h=int(_number(setup.get('fitToHeight'),1))
        else:
            s.scale=_number(setup.get('scale'),100,10,400)/100
    margins = data.find('pageMargins')
    if margins is not None:
        s.margins = tuple(_number(margins.get(k),.5,0,100)*72 for k in ('left','top','right','bottom'))
    options = data.find('printOptions')
    if options is not None:
        s.grid = _truth(options.get('gridLines'))
        s.center_x = _truth(options.get('horizontalCentered'))
        s.center_y = _truth(options.get('verticalCentered'))
    for key,breaks in (('rowBreaks/brk',s.row_breaks),('colBreaks/brk',s.col_breaks)):
        breaks.update(int(e.get('id')) for e in data.findall(key) if _truth(e.get('man','1')))
    for definition in definitions:
        name = definition.get('name','').lower().split('.')[-1]
        if name not in ('print_area','print_titles'):
            continue
        scope=definition.get('localSheetId')
        if scope is not None and int(scope)!=index:
            continue
        for match in re.finditer(r"(?:'((?:[^']|'')+)'|([^!,]+))!([^,]+)",definition.text or ''):
            if (match[1] or match[2]).strip().replace("''","'")!=s.name:
                continue
            ref=match[3].replace('$','').strip()
            if name=='print_area':
                if re.fullmatch(r'[A-Za-z]+:[A-Za-z]+',ref):
                    a,b=ref.split(':')
                    ref=f'{a}1:{b}1048576'
                if re.fullmatch(r'\d+:\d+',ref):
                    a,b=ref.split(':')
                    ref=f'A{a}:XFD{b}'
                try:
                    s.areas.append(_range(ref))
                except ValueError:
                    job.warn("Проверьте область печати. Для динамического диапазона использованы заполненные ячейки.")
            elif re.fullmatch(r'\d+:\d+',ref):
                s.title_rows=tuple(int(x)-1 for x in ref.split(':'))
            elif re.fullmatch(r'[A-Za-z]+:[A-Za-z]+',ref):
                s.title_cols=tuple(_address(x+'1')[1] for x in ref.split(':'))


def _xstring(elem):
    if elem is None:
        return ''
    text=''.join(t.text or '' for t in elem.findall('t')+elem.findall('r/t'))
    return text.replace('_x000D_','\r').replace('_x000A_','\n').replace('_x005F_','_')


def _relations(job,book,part,kind):
    base,name=posixpath.split(part)
    entries=job.read(book,posixpath.join(base,'_rels',name+'.rels'))
    if entries is None: return {}
    return {entry.get('Id'):posixpath.normpath(posixpath.join(base,entry.get('Target',''))).lstrip('/')
            for entry in entries if entry.get('TargetMode')!='External' and entry.get('Type','').endswith('/'+kind)}


def _axis_at(values,default,index):
    return default*index+sum(v-default for i,v in values.items() if i<index)


def _reaches(values,default,position):
    remaining=position
    for i in range(MAX_ROWS):
        remaining-=values.get(i,default)
        if remaining<=.01: return i
    raise ValueError(TOO_LARGE)


def _drawings(job,book,s,part,link):
    """Resolve embedded raster pictures in local OOXML parts only."""
    from PIL import Image
    from reportlab.lib.utils import ImageReader
    drawing=_relations(job,book,part,'drawing').get(link)
    tree=job.read(book,drawing) if drawing else None
    if tree is None:
        job.warn(DRAWINGS)
        return
    links=_relations(job,book,drawing,'image')
    images={}
    def point(node):
        col,row=int(node.findtext('col','0')),int(node.findtext('row','0'))
        if not 0<=col<16384 or not 0<=row<1048576: raise ValueError(TOO_LARGE)
        return (_axis_at(s.widths,s.default_w,col)+int(node.findtext('colOff','0'))/12700,
                _axis_at(s.heights,s.default_h,row)+int(node.findtext('rowOff','0'))/12700)
    if len(tree)>500: raise ValueError(TOO_LARGE)
    for anchor in tree:
        job.checkpoint()
        flags=anchor.find('clientData')
        if flags is not None and not _truth(flags.get('fPrintsWithSheet','1')): continue
        image=anchor.find('pic/blipFill/blip')
        if image is None or not image.get('embed') or image.get('embed') not in links:
            job.warn(DRAWINGS)
            continue
        filename=links[image.get('embed')]
        if filename not in images:
            if filename not in book.NameToInfo or book.getinfo(filename).file_size>24*1024**2:
                job.warn(DRAWINGS)
                continue
            data=io.BytesIO(book.read(filename))
            try:
                with Image.open(data,formats=['JPEG','PNG','GIF','BMP','TIFF','WEBP']) as picture:
                    job.pixels+=picture.width*picture.height
                    if job.pixels>48_000_000: raise ValueError(TOO_LARGE)
                data.seek(0)
                images[filename]=ImageReader(data)
            except (OSError,Image.DecompressionBombError):
                job.warn(DRAWINGS)
                continue
        start=anchor.find('from')
        pos=anchor.find('pos')
        if start is not None:
            x,y=point(start)
        elif pos is not None:
            x,y=int(pos.get('x',0))/12700,int(pos.get('y',0))/12700
        else:
            job.warn(DRAWINGS)
            continue
        end=anchor.find('to')
        extent=anchor.find('ext')
        if end is not None:
            right,bottom=point(end)
        elif extent is not None:
            right,bottom=x+int(extent.get('cx',0))/12700,y+int(extent.get('cy',0))/12700
        else:
            job.warn(DRAWINGS)
            continue
        if right<=x or bottom<=y: continue
        crop=anchor.find('pic/blipFill/srcRect')
        transform=anchor.find('pic/spPr/xfrm')
        if (crop is not None and crop.attrib) or (transform is not None and transform.get('rot')):
            job.warn(CUSTOM)
        s.images.append((x,y,right,bottom,images[filename]))
        s.extent(_reaches(s.heights,s.default_h,bottom),_reaches(s.widths,s.default_w,right))


def _xlsx(job,path):
    with zipfile.ZipFile(path) as book:
        root=job.read(book,'xl/workbook.xml')
        rel=job.read(book,'xl/_rels/workbook.xml.rels')
        if root is None or rel is None:
            raise ValueError("В книге нет сведений о листах.")
        paths={r.get('Id'):posixpath.normpath(posixpath.join('xl',r.get('Target',''))).lstrip('/')
               for r in rel if r.get('TargetMode')!='External' and r.get('Type','').endswith('/worksheet')}
        opts=root.find('workbookPr')
        mac=opts is not None and _truth(opts.get('date1904'))
        styles=_xstyles(job,book)
        strings=job.read(book,'xl/sharedStrings.xml')
        shared=[_xstring(si) for si in strings] if strings is not None else []
        del strings
        definitions=root.findall('definedNames/definedName')
        for index,tab in enumerate(root.findall('sheets/sheet')):
            if tab.get('state','visible')!='visible' or tab.get('id') not in paths:
                continue
            data=job.read(book,paths[tab.get('id')])
            if data is None:
                raise ValueError("Не удалось прочитать лист книги.")
            s=Sheet(tab.get('name') or f'Лист {index+1}')
            if data.find('conditionalFormatting') is not None or data.find('headerFooter') is not None:
                job.warn(CUSTOM)
            _xprint(s,data,definitions,index,job)
            props=data.find('sheetFormatPr')
            if props is not None:
                s.default_h=_number(props.get('defaultRowHeight'),15,1,409)
                if props.get('defaultColWidth'):
                    s.default_w=_col_width(_number(props.get('defaultColWidth'),9,0,255))
            col_styles={}
            expanded=0
            for col in data.findall('cols/col'):
                start=int(col.get('min'))-1
                end=int(col.get('max'))
                if not 0<=start<end<=16384:
                    raise ValueError("Некорректный диапазон столбцов.")
                expanded+=end-start
                if expanded>1_000_000: raise ValueError(TOO_LARGE)
                w=_col_width(_number(col.get('width'),s.default_w/5.25,0,255))
                for i in range(start,end):
                    s.widths[i]=0 if _truth(col.get('hidden')) or col.get('width')=='0' else w
                    if col.get('style'): col_styles[i]=col.get('style')
            for merge in data.findall('mergeCells/mergeCell'):
                s.merge(*_range(merge.get('ref','')))
            r=-1
            for row in data.iterfind('sheetData/row'):
                r=int(row.get('r',r+2))-1
                if _truth(row.get('hidden')):
                    s.heights[r]=0
                    continue
                if 'ht' in row.attrib:
                    s.heights[r]=_number(row.get('ht'),s.default_h,0,409)
                c=-1
                for cell in row.iterfind('c'):
                    c=_address(cell.get('r'))[1] if cell.get('r') else c+1
                    if s.widths.get(c)==0:
                        continue
                    idx=int(cell.get('s',row.get('s',col_styles.get(c,0))))
                    style=styles[idx] if 0<=idx<len(styles) else DEFAULT
                    val=cell.findtext('v') or ''
                    typ=cell.get('t','n')
                    numeric=typ=='n'
                    if cell.find('f') is not None:
                        if not val and typ not in ('str','inlineStr'):
                            job.warn(NO_CACHE)
                            val,typ,numeric='[нет расчёта]','e',False
                        else:
                            job.warn(CACHED)
                    if typ=='inlineStr':
                        val=_xstring(cell.find('is'))
                    elif typ=='s' and val:
                        i=int(val)
                        if not 0<=i<len(shared): raise ValueError("Некорректная ссылка на текст ячейки.")
                        val=shared[i]
                    elif typ=='b':
                        val='ИСТИНА' if _truth(val) else 'ЛОЖЬ'
                    elif typ=='d' and val:
                        try:
                            dt=datetime.fromisoformat(val)
                            val=dt.strftime('%d.%m.%Y'+(' %H:%M' if dt.hour or dt.minute else ''))
                        except ValueError: pass
                    elif numeric and val:
                        val=_formatted(val,style.fmt,mac)
                    s.put(job,r,c,val,style,numeric)
            for drawing in data.findall('drawing'):
                _drawings(job,book,s,paths[tab.get('id')],drawing.get('id'))
            del data
            yield s


def _xls_setup(book,index,s,job):
    """xlrd exposes row/column breaks but omits Print Setup. Read only BIFF metadata."""
    if book.biff_version<50 or book.mem is None or index>=len(book._sh_abs_posn):
        return
    offset=book._sh_abs_posn[index]
    mem=book.mem
    margins=list(s.margins)
    fit=False
    n=0
    while 0<=offset<=len(mem)-4:
        rec,length=struct.unpack_from('<HH',mem,offset)
        offset+=4
        if rec==0x0A or offset+length>len(mem):
            break
        if rec==0x81 and length>=2:
            fit=bool(struct.unpack_from('<H',mem,offset)[0]&0x100)
        elif rec==0xA1 and length>=12:
            paper,scale,_,width,height,flags=struct.unpack_from('<6H',mem,offset)
            if not flags&4:
                _paper(s,paper,'portrait' if flags&2 else 'landscape')
                s.across=bool(flags&1)
                if fit: s.fit_w,s.fit_h=width,height
                elif 10<=scale<=400: s.scale=scale/100
        elif rec in (0x26,0x27,0x28,0x29) and length==8:
            margins[(0x26,0x28,0x27,0x29).index(rec)]=_number(struct.unpack_from('<d',mem,offset)[0],.5,0,100)*72
        elif rec==0x2B and length>=2:
            s.grid=bool(mem[offset])
        elif rec==0x83 and length>=2:
            s.center_x=bool(mem[offset])
        elif rec==0x84 and length>=2:
            s.center_y=bool(mem[offset])
        elif rec==0x06:
            job.warn(CACHED)
        elif rec in (0xEC,0x7F):
            job.warn(DRAWINGS)
        offset+=length
        n+=1
        if n%2048==0: job.checkpoint()
    s.margins=tuple(margins)


def _xls_style(book,idx):
    def color(index,default=BLACK):
        triplet=book.colour_map.get(index)
        return bytes(triplet).hex().upper() if triplet else default
    xf=book.xf_list[idx]
    f=book.font_list[xf.font_index]
    a=xf.alignment
    b=xf.background
    fill=color(b.pattern_colour_index,None) if b.fill_pattern else None
    borders=[]
    for edge in ('left','top','right','bottom'):
        line=getattr(xf.border,edge+'_line_style',0)
        ink=color(getattr(xf.border,edge+'_colour_index',0))
        borders.append(({2:1,5:1.55}.get(line,.6),ink,line in (3,4,7,8)) if line else None)
    fmt=book.format_map.get(xf.format_key)
    return Style(_font(f.bold,f.italic),_number(f.height/20,10,4,144),color(f.colour_index),fill,
                 {1:'left',2:'center',3:'right'}.get(a.hor_align,'general'),
                 {0:'top',1:'center'}.get(a.vert_align,'bottom'),bool(a.text_wrapped),bool(f.underlined),
                 tuple(borders),fmt.format_str if fmt else '')


def _xls(job,path):
    import xlrd
    if path.stat().st_size>48*1024**2:
        raise ValueError(TOO_LARGE)
    # xlrd logs unsupported features directly to stdout by default. Keep the app pipe clean.
    try:
        book=xlrd.open_workbook(str(path),formatting_info=True,on_demand=True,ragged_rows=True,logfile=io.StringIO())
    except xlrd.XLRDError as exc:
        if 'encrypt' in str(exc).lower():
            raise ValueError("Книга защищена паролем.") from exc
        raise ValueError("Не удалось открыть книгу XLS. Проверьте её в редакторе.") from exc
    styles={}
    try:
        for index in range(book.nsheets):
            job.checkpoint()
            sheet=book.sheet_by_index(index)
            if sheet.visibility:
                book.unload_sheet(index)
                continue
            s=Sheet(sheet.name)
            _xls_setup(book,index,s,job)
            for name in book.name_obj_list:
                if name.name.lower() not in ('print_area','print_titles') or not name.result:
                    continue
                ranges=name.result.value
                if not isinstance(ranges,list): continue
                for area in ranges:
                    if getattr(area,'shtxlo',-1)!=index:
                        continue
                    if name.name.lower()=='print_area':
                        s.areas.append((area.rowxlo,area.colxlo,area.rowxhi-1,area.colxhi-1))
                    elif area.colxlo==0 and area.colxhi>=256:
                        s.title_rows=(area.rowxlo,area.rowxhi-1)
                    elif area.rowxlo==0 and area.rowxhi>=65536:
                        s.title_cols=(area.colxlo,area.colxhi-1)
            s.row_breaks={br[0] for br in sheet.horizontal_page_breaks}
            s.col_breaks={br[0] for br in sheet.vertical_page_breaks}
            for r,b,c,right in sheet.merged_cells:
                s.merge(r,c,b-1,right-1)
            if sheet.default_row_height:
                s.default_h=sheet.default_row_height/20
            for c in range(sheet.ncols):
                column=sheet.colinfo_map.get(c)
                s.widths[c]=0 if column and column.hidden else _col_width(sheet.computed_column_width(c)/256)
            for r in range(sheet.nrows):
                if r%512==0:
                    job.checkpoint()
                line=sheet.rowinfo_map.get(r)
                if line and line.hidden:
                    s.heights[r]=0
                    continue
                if line and line.height and not line.has_default_height:
                    s.heights[r]=line.height/20
                for c in range(sheet.row_len(r)):
                    cell=sheet.cell(r,c)
                    if cell.ctype==xlrd.XL_CELL_EMPTY or s.widths[c]==0:
                        continue
                    idx=cell.xf_index
                    if idx not in styles:
                        styles[idx]=_xls_style(book,idx)
                    st=styles[idx]
                    numeric=cell.ctype in (xlrd.XL_CELL_NUMBER,xlrd.XL_CELL_DATE)
                    val=cell.value
                    if cell.ctype==xlrd.XL_CELL_BOOLEAN:
                        val='ИСТИНА' if val else 'ЛОЖЬ'
                    elif cell.ctype==xlrd.XL_CELL_ERROR:
                        val=xlrd.error_text_from_code.get(val,'#ОШИБКА')
                    elif numeric:
                        val=_formatted(val,st.fmt or ('dd.mm.yyyy' if cell.ctype==xlrd.XL_CELL_DATE else ''),book.datemode)
                    s.put(job,r,c,val,st,numeric)
            book.unload_sheet(index)
            yield s
    finally:
        book.release_resources()


def _delimited(job,path,kind):
    if path.stat().st_size>24*1024**2:
        raise ValueError(TOO_LARGE)
    raw=path.read_bytes()
    if raw.startswith((b'\xff\xfe',b'\xfe\xff')):
        txt=raw.decode('utf-16')
    elif b'\0' in raw[:2048]:
        if raw[:2048].count(0)*4<len(raw[:2048]):
            raise ValueError("Ожидался текстовый файл CSV или TSV.")
        txt=raw.decode('utf-16-be' if raw[:1]==b'\0' else 'utf-16-le')
    else:
        try: txt=raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            txt=raw.decode('cp1251')
            job.warn("Кодировка таблицы определена как Windows-1251. Проверьте текст.")
    if '\0' in txt:
        raise ValueError("Ожидался текстовый файл CSV или TSV.")
    del raw
    sep='\t' if kind=='tsv' else None
    option=re.match(r'^sep=(.)\r?\n',txt,re.I)
    if option and option[1] in (',',';','|','\t'):
        sep,txt=option[1],txt[option.end():]
    if not sep:
        # Count separators outside quoted cells on a small sample. Avoid guessing from
        # commas inside decimal numbers in common Russian semicolon-separated files.
        sample=txt[:8192]
        best=(0,0,0)
        for candidate in ('\t',';','|',','):
            widths=[len(rec) for rec in csv.reader(io.StringIO(sample),delimiter=candidate) if rec]
            if widths and widths[0]>1:
                score=(widths.count(widths[0]),-len(set(widths)),widths[0])
                if score>best: sep,best=candidate,score
    s=Sheet(path.stem,auto=True,grid=True,default_h=20,center_x=True,default_w=30)
    header=Style('OpuBold',10,WHITE,'3C4562',v='center',wrap=True)
    normal=Style(v='center',wrap=True)
    alt=replace(normal,fill='F3F5F9')
    csv_input=io.StringIO(txt,newline='')
    for r,record in enumerate(csv.reader(csv_input,delimiter=sep or ',')):
        if r>=MAX_ROWS or len(record)>MAX_COLS:
            raise ValueError(TOO_LARGE)
        for c,txt in enumerate(record):
            st=header if r==0 else (normal if r%2 else alt)
            numeric=bool(r and re.fullmatch(r'[-+]?\d[\d \u00a0]*(?:[.,]\d+)?%?',txt))
            s.put(job,r,c,txt,st,numeric)
            width=stringWidth(txt[:200],st.font,st.size)+13
            s.widths[c]=min(230,max(s.widths.get(c,40),width))
    if s.last_r>0:
        s.title_rows=(0,0)
    yield s


def _ods_styles(parts):
    styles,pages,masters,nums={},{},{},{}
    for root in parts:
        if root is None: continue
        for item in root.iter():
            name=item.get('name')
            if not name: continue
            if item.tag=='style':
                attr=dict(item.attrib)
                for prop in item:
                    if prop.tag.endswith('-properties'):
                        attr.update(prop.attrib)
                styles[name]=attr
            elif item.tag=='page-layout':
                props=item.find('page-layout-properties')
                if props is not None: pages[name]=props.attrib
            elif item.tag=='master-page':
                masters[name]=item.get('page-layout-name')
            elif item.tag=='date-style': nums[name]='dd.mm.yyyy'+(' hh:mm' if item.find('hours') is not None else '')
            elif item.tag=='time-style': nums[name]='hh:mm:ss'
            elif item.tag in ('number-style','percentage-style','currency-style'):
                prop=item.find('number')
                if prop is None or 'decimal-places' not in prop.attrib: continue
                count=int(_number(prop.get('decimal-places'),0,0,15))
                fmt=('#,##' if _truth(prop.get('grouping')) else '')+'0'+('.'+'0'*count if count else '')
                nums[name]=fmt+('%' if item.tag=='percentage-style' else item.findtext('currency-symbol',''))
    def resolve(name):
        attrs={}
        seen={name}
        while name in styles:
            attr=styles[name]
            attrs={**attr,**attrs}
            parent=attr.get('parent-style-name')
            if not parent or parent==name: break
            if parent not in styles: break
            if parent in seen: break
            seen.add(parent)
            if len(seen)>20: break
            name=parent
        return attrs
    complete={}
    for name in styles:
        complete[name]=resolve(name)
    return complete,pages,masters,nums


def _ods_style(attr,nums):
    borders=[]
    for side in ('left','top','right','bottom'):
        edge=attr.get('border-'+side,attr.get('border','none')).split()
        if edge and edge[0]!='none':
            borders.append((max(.35,_length(edge[0],.6)),_rgb(edge[-1],BLACK),'dashed' in edge or 'dotted' in edge))
        else:
            borders.append(None)
    align=attr.get('text-align','general')
    valign=attr.get('vertical-align','bottom')
    return Style(_font(attr.get('font-weight')=='bold',attr.get('font-style')=='italic'),
                 max(4,min(144,_length(attr.get('font-size'),10))),_rgb(attr.get('color'),BLACK),
                 _rgb(attr.get('background-color')),{'start':'left','end':'right'}.get(align,align),
                 'center' if valign=='middle' else valign,attr.get('wrap-option')=='wrap',
                 attr.get('text-underline-style','none')!='none',tuple(borders),nums.get(attr.get('data-style-name'),''))


def _odtext(node):
    if node.tag=='s': return ' '*min(256,max(1,int(node.get('c',1))))
    if node.tag=='tab': return '\t'
    if node.tag=='line-break': return '\n'
    return (node.text or '')+''.join(_odtext(child)+(child.tail or '') for child in node)


def _ods(job,path,kind):
    if kind=='fods':
        root=job.read(path)
        external=None
    else:
        with zipfile.ZipFile(path) as book:
            external=job.read(book,'styles.xml')
            root=job.read(book,'content.xml')
    if root is None or root.find('.//spreadsheet') is None:
        raise ValueError("Нет таблиц в документе OpenDocument.")
    styles,pages,masters,nums=_ods_styles([external,root])
    if root.find('.//frame') is not None or root.find('.//chart') is not None:
        job.warn(DRAWINGS)
    cache={}
    for table in root.find('.//spreadsheet').findall('table'):
        props=styles.get(table.get('style-name'),{})
        if props.get('display')=='false' or table.get('print')=='false':
            continue
        s=Sheet(table.get('name','Лист'))
        layout=pages.get(masters.get(props.get('master-page-name','Default')),{})
        s.paper=tuple(_length(layout.get(k),default) for k,default in zip(('page-width','page-height'),s.paper))
        s.orientation=layout.get('print-orientation','')
        s.margins=tuple(_length(layout.get('margin-'+k,layout.get('margin')),default)
                        for k,default in zip(('left','top','right','bottom'),s.margins))
        s.fit_w=int(_number(layout.get('scale-to-X'),0))
        s.fit_h=int(_number(layout.get('scale-to-Y'),0))
        s.scale=_number(layout.get('scale-to','100%').rstrip('%'),100,10,400)/100
        s.grid='grid' in layout.get('print','').split()
        ranges=table.get('print-ranges','')
        for ref in re.finditer(r'\.([A-Za-z$]+\$?\d+):(?:(?:[$]?\x27[^\x27]*\x27|[^\s.]*)\.)?([A-Za-z$]+\$?\d+)',ranges):
            s.areas.append(_range(ref[1]+':'+ref[2]))
        if ranges and not s.areas: job.warn(CUSTOM)
        c=0
        defaults={}
        for col in table.iter('table-column'):
            count=int(col.get('number-columns-repeated','1'))
            if count<1 or c>16384: raise ValueError(TOO_LARGE)
            data=styles.get(col.get('style-name'),{})
            width=_length(data.get('column-width'),s.default_w) if col.get('visibility','visible')=='visible' else 0
            if data.get('break-before')=='page': s.col_breaks.add(c)
            for x in range(c,min(c+count,16384)):
                s.widths[x]=width
                defaults[x]=col.get('default-cell-style-name')
            c+=count
        r=0
        headers=table.find('table-header-rows')
        if headers is not None:
            s.title_rows=(0,len(headers.findall('table-row'))-1)
        for row in table.iter('table-row'):
            repeat=int(row.get('number-rows-repeated','1'))
            if repeat<1 or repeat>1048576: raise ValueError(TOO_LARGE)
            props=styles.get(row.get('style-name'),{})
            if props.get('break-before')=='page': s.row_breaks.add(r)
            if row.get('visibility','visible')!='visible':
                for y in range(r,min(r+repeat,MAX_ROWS)): s.heights[y]=0
                r+=repeat
                continue
            height=_length(props.get('row-height'),s.default_h)
            row_values=[]
            c=0
            for cell in row:
                if cell.tag not in ('table-cell','covered-table-cell'): continue
                count=int(cell.get('number-columns-repeated','1'))
                if count<1 or count>16384: raise ValueError(TOO_LARGE)
                if cell.tag=='covered-table-cell':
                    c+=count
                    continue
                style=cell.get('style-name') or row.get('default-cell-style-name') or defaults.get(c)
                if style not in cache: cache[style]=_ods_style(styles.get(style,{}),nums)
                st=cache[style]
                text='\n'.join(_odtext(p) for p in cell.findall('p'))
                numeric=cell.get('value-type') in ('float','currency','date','percentage','time')
                if not text:
                    val=cell.get('value')
                    if val is not None:
                        text=_formatted(val,st.fmt or ('0.##%' if cell.get('value-type')=='percentage' else ''))
                    else:
                        text=cell.get('date-value') or cell.get('string-value') or cell.get('time-value') or cell.get('boolean-value','')
                if cell.get('formula'):
                    if text: job.warn(CACHED)
                    else:
                        job.warn(NO_CACHE)
                        text='[нет расчёта]'
                sy,sx=int(cell.get('number-rows-spanned','1')),int(cell.get('number-columns-spanned','1'))
                if text or (sy,sx)!=(1,1) or ((st.fill or any(st.borders)) and repeat*count<=MAX_COLS):
                    if repeat*count>MAX_CELLS: raise ValueError(TOO_LARGE)
                    row_values.append((c,count,text,st,numeric,sy,sx))
                c+=count
            if row_values:
                if r+repeat>MAX_ROWS: raise ValueError(TOO_LARGE)
                for y in range(r,r+repeat):
                    s.heights[y]=height
                    for start,count,text,st,numeric,sy,sx in row_values:
                        for x in range(start,start+count):
                            s.put(job,y,x,text,st,numeric)
                            if sy>1 or sx>1: s.merge(y,x,y+sy-1,x+sx-1)
            r+=repeat
        yield s


def _wrap(text,style,w):
    """Wrap without losing long account numbers, unspaced URLs or explicit line breaks."""
    lines=[]
    width=max(1,w-5)
    def fits(s): return stringWidth(s,style.font,style.size)<=width
    for part in text.split('\n'):
        if not part:
            lines.append('')
            continue
        while part:
            if len(part)<512 and fits(part):
                lines.append(part)
                break
            n=1
            while n<len(part) and fits(part[:n*2]): n*=2
            hi=min(len(part),n*2)
            n=min(n,hi)
            while n<hi:
                mid=(n+hi+1)//2
                if fits(part[:mid]): n=mid
                else: hi=mid-1
            if n<len(part):
                space=part.rfind(' ',0,n+1)
                if space>0: n=space
            lines.append(part[:n])
            part=part[n:].lstrip(' ')
            if len(lines)>2048: raise ValueError(TOO_LARGE)
    return lines


def _segments(indices,sizes,limit,breaks,repeat,protected):
    # Avoid cutting through merged labels. Each title is included only once per page.
    titles=[i for i in indices if repeat and repeat[0]<=i<=repeat[1]]
    title_set=set(titles)
    if sum(sizes[x] for x in titles)>=limit-.01:
        titles=[]
        title_set.clear()
    rest=[x for x in indices if x not in title_set]
    groups=[]
    page=titles.copy()
    initial=sum(sizes[i] for i in titles)
    used=initial
    i=0
    while i<len(rest):
        item=rest[i]
        j=i+1
        length=sizes[item]
        while j<len(rest) and rest[j] in protected and rest[j] not in breaks and length+sizes[rest[j]]<=limit-initial+.01:
            length+=sizes[rest[j]]
            j+=1
        if len(page)>len(titles) and (used+length>limit+.01 or item in breaks):
            groups.append(page)
            if len(groups)>MAX_PAGES: raise ValueError(TOO_LARGE)
            page=titles.copy()
            used=initial
        page.extend(rest[i:j])
        used+=length
        i=j
    if page: groups.append(page)
    return groups


def _measure(job,s,area):
    first,left,bottom,right=area
    bottom,right=min(bottom,s.last_r),min(right,s.last_c)
    if first>bottom or left>right:
        return
    if bottom-first>=MAX_ROWS or right-left>=MAX_COLS:
        raise ValueError(TOO_LARGE)
    rows=[r for r in range(first,bottom+1) if s.heights.get(r,s.default_h)>0]
    cols=[c for c in range(left,right+1) if s.widths.get(c,s.default_w)>0]
    if not rows or not cols:
        return
    widths={c:s.widths.get(c,s.default_w) for c in cols}
    heights={r:s.heights.get(r,s.default_h) for r in rows}
    spanning_x,spanning_y=set(),set()
    wrapped={}
    occupied=0
    for r in rows:
        if r%512==0: job.checkpoint()
        for c,(text,style,numeric) in s.cells.get(r,{}).items():
            if c not in widths: continue
            b,x=s.merges.get((r,c),(r,c))
            b,x=min(bottom,b),min(right,x)
            if x>c or b>r:
                occupied+=(x-c+1)*(b-r+1)
                if occupied>2_000_000: raise ValueError(TOO_LARGE)
                spanning_x.update(range(c+1,x+1))
                spanning_y.update(range(r+1,b+1))
            if not text: continue
            width=widths[c] if c==x else sum(widths.get(k,0) for k in range(c,x+1))
            if style.wrap or (not numeric and stringWidth(text,style.font,style.size)>width*1.25):
                lines=_wrap(text,style,width)
                wrapped[r,c]=lines
            else:
                lines=text.split('\n')
            need=len(lines)*style.size*1.16+3
            if r==b:
                heights[r]=max(heights[r],need)
            else:
                available=sum(heights.get(y,0) for y in range(r,b+1))
                if available<need:
                    heights[r]+=need-available
    page_w,page_h=s.paper
    if min(page_w,page_h)<20*mm or max(page_w,page_h)>3000*mm:
        raise ValueError("Неподдерживаемый размер бумаги в таблице.")
    margin_l,margin_t,margin_r,margin_b=s.margins
    total_w,total_h=sum(widths.values()),sum(heights.values())
    orientation=s.orientation
    if not orientation and s.auto:
        orientation='landscape' if total_w>page_w-margin_l-margin_r else 'portrait'
    if (orientation=='portrait' and page_w>page_h) or (orientation=='landscape' and page_h>page_w):
        page_w,page_h=page_h,page_w
    space_w,space_h=page_w-margin_l-margin_r,page_h-margin_t-margin_b
    if min(space_w,space_h)<10*mm:
        raise ValueError("Поля таблицы выходят за границы листа.")
    scale=s.scale
    if s.fit_w: scale=min(scale,s.fit_w*space_w/total_w)
    elif not s.col_breaks:
        scale=min(scale,max(.65,space_w/total_w))
    if s.fit_h: scale=min(scale,s.fit_h*space_h/total_h)
    scale=min(scale,space_w/max(widths.values()),space_h/max(heights.values()))
    if scale<.05:
        raise ValueError("Таблица не помещается на странице. Разделите область печати в редакторе.")
    if scale<.55: job.warn("Для размещения таблицы на листе текст уменьшен. Проверьте читаемость.")
    partitions_x=_segments(cols,widths,space_w/scale,s.col_breaks,s.title_cols,spanning_x)
    partitions_y=_segments(rows,heights,space_h/scale,s.row_breaks,s.title_rows,spanning_y)
    if job.pages+len(partitions_x)*len(partitions_y)>MAX_PAGES: raise ValueError(TOO_LARGE)
    if s.across:
        pages=((ys,xs) for ys in partitions_y for xs in partitions_x)
    else:
        pages=((ys,xs) for xs in partitions_x for ys in partitions_y)
    for ys,xs in pages:
        w=sum(widths[x] for x in xs)
        h=sum(heights[y] for y in ys)
        factor=min(scale,space_w/w,space_h/h)
        dx=margin_l+(space_w-factor*w)/2 if s.center_x else margin_l
        dy=page_h-margin_t-(space_h-factor*h)/2 if s.center_y else page_h-margin_t
        yield (page_w,page_h),xs,ys,widths,heights,factor,dx,dy,wrapped


def _coords(indices,sizes):
    out={}
    pos=0
    for i in indices:
        out[i]=pos
        pos+=sizes[i]
    return out


def _paint_text(doc,style,lines,x,y,w,h,numeric):
    if not lines: return
    font,size=style.font,style.size
    widest=max(stringWidth(t,font,size) for t in lines)
    if widest<=0: return
    pad=min(2.5,w*.08,h*.10)
    size*=min(1,(w-2*pad)/widest,(h-2*pad)/(len(lines)*size*1.1))
    spacing=size*1.1
    free=max(0,h-len(lines)*spacing-2*pad)
    y-=pad+.85*size+(0 if style.v=='top' else free/2 if style.v=='center' else free)
    doc.setFont(font,size)
    doc.setFillColor('#'+style.color)
    for line in lines:
        if line:
            line_width=stringWidth(line,font,size)
            if style.h in ('center','centerContinuous'): left=x+(w-line_width)/2
            elif style.h=='right' or (style.h=='general' and numeric): left=x+w-line_width-pad
            else: left=x+pad
            doc.drawString(left,y,line)
            if style.underline:
                doc.setStrokeColor('#'+style.color)
                doc.setLineWidth(size*.055)
                doc.line(left,y-size*.11,left+line_width,y-size*.11)
        y-=spacing


def _paint(job,doc,s,layout):
    page,xs,ys,widths,heights,scale,dx,dy,wrapped=layout
    x_pos,y_pos=_coords(xs,widths),_coords(ys,heights)
    doc.setPageSize(page)
    doc.saveState()
    doc.translate(dx,dy)
    doc.scale(scale,scale)
    covered=set()
    cells=[]
    for r in ys:
        job.checkpoint()
        values=s.cells.get(r,{})
        for c in xs if s.grid else values:
            if c not in x_pos or (r,c) in covered: continue
            text,style,numeric=values.get(c,('',DEFAULT,False))
            b,right=s.merges.get((r,c),(r,c))
            x,y=x_pos[c],-y_pos[r]
            if b>r or right>c:
                xx=xs[bisect_left(xs,c):bisect_right(xs,right)]
                yy=ys[bisect_left(ys,r):bisect_right(ys,b)]
                covered.update((i,j) for i in yy for j in xx)
                w,h=sum(widths[j] for j in xx),sum(heights[i] for i in yy)
                if (right>xs[-1] and right<=s.last_c) or (b>ys[-1] and b<=s.last_r):
                    job.warn("Граница страницы пересекает объединённые ячейки. Проверьте макет.")
            else:
                w,h=widths[c],heights[r]
            if style.fill and style.fill!=WHITE:
                doc.setFillColor('#'+style.fill)
                doc.rect(x,y-h,w,h,stroke=0,fill=1)
            cells.append((x,y,w,h,style,numeric,wrapped.get((r,c)) or text.split('\n') if text else ()))
            if len(cells)>MAX_CELLS: raise ValueError(TOO_LARGE)
    previous=None
    for k,(x,y,w,h,st,_,_) in enumerate(cells):
        if k%512==0: job.checkpoint()
        if not s.grid and not any(st.borders): continue
        edges=((x,y,x,y-h),(x,y,x+w,y),(x+w,y,x+w,y-h),(x,y-h,x+w,y-h))
        for line,edge in zip(st.borders,edges):
            line=line or (GRID if s.grid else None)
            if not line: continue
            if previous!=line:
                weight,ink,dashed=line
                doc.setLineWidth(weight)
                doc.setStrokeColor('#'+ink)
                doc.setDash([2,1.5] if dashed else [])
                previous=line
            doc.line(*edge)
    doc.setDash([])
    for k,(x,y,w,h,st,numeric,lines) in enumerate(cells):
        if k%512==0: job.checkpoint()
        if lines: _paint_text(doc,st,lines,x,y,w,h,numeric)
    if s.images:
        ox=_axis_at(s.widths,s.default_w,xs[0])
        oy=_axis_at(s.heights,s.default_h,ys[0])
        width=x_pos[xs[-1]]+widths[xs[-1]]
        height=y_pos[ys[-1]]+heights[ys[-1]]
        clip=doc.beginPath()
        clip.rect(0,-height,width,height)
        doc.clipPath(clip,stroke=0,fill=0)
        for x,y,right,bottom,obj in s.images:
            if right<=ox or bottom<=oy or x>=ox+width or y>=oy+height: continue
            job.checkpoint()
            doc.drawImage(obj,x-ox,oy-bottom,right-x,bottom-y,mask='auto')
    doc.restoreState()
    doc.showPage()
    job.pages+=1


def render(path,kind,out,checkpoint):
    """Convert workbook sheets to real vector PDF pages, returning operator warnings."""
    path,out=Path(path),Path(out)
    job=Job(checkpoint)
    kind=kind.lower().lstrip('.')
    checkpoint()
    if kind in ('xlsx','xltx','xlsm','xltm'):
        sheets=_xlsx(job,path)
    elif kind in ('xls','xlt'):
        sheets=_xls(job,path)
    elif kind in ('csv','tsv'):
        sheets=_delimited(job,path,kind)
    elif kind in ('ods','ots','fods'):
        sheets=_ods(job,path,kind)
    else:
        raise ValueError("Такой тип таблицы не поддерживается.")
    officefonts.register()
    doc=Canvas(str(out),pageCompression=1,initialFontName='Opu',initialFontSize=10)
    doc.setTitle(path.stem)
    doc.setAuthor('ОПУ Конвектор')
    try:
        for index,sheet in enumerate(sheets):
            job.checkpoint()
            if sheet.last_r<0 or sheet.last_c<0: continue
            if len(sheet.areas)>100: raise ValueError(TOO_LARGE)
            first=True
            for area in sheet.areas or [(0,0,sheet.last_r,sheet.last_c)]:
                for layout in _measure(job,sheet,area):
                    if first:
                        key=f'sheet{index}'
                        doc.bookmarkPage(key)
                        doc.addOutlineEntry(sheet.name,key)
                        first=False
                    _paint(job,doc,sheet,layout)
        if not job.pages:
            raise ValueError("В таблице нет видимых данных для печати.")
        checkpoint()
        doc.save()
    except DefusedXmlException as exc:
        raise ValueError("Таблица содержит неподдерживаемые объявления XML.") from exc
    except (xml.ParseError,zipfile.BadZipFile,UnicodeError,csv.Error) as exc:
        raise ValueError("Не удалось прочитать данные таблицы. Проверьте файл в редакторе.") from exc
    finally:
        sheets.close()
    return list(job.messages)

