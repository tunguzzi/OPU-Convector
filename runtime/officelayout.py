"""Offline office fallback. Read only packaged XML and media; never execute document code."""
from dataclasses import dataclass, replace
from functools import lru_cache
from io import BytesIO
from math import isfinite
import posixpath
import re
from urllib.parse import unquote
from zipfile import ZipFile, BadZipFile

from defusedxml import ElementTree as XML
from defusedxml.common import DefusedXmlException
from PIL import Image, ImageOps
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import ImageReader
import officefonts

A4=(210*72/25.4,297*72/25.4)
EMU=12700.
MIB=1024**2
WIDTH_LIMIT=14400
BAD_IMAGE="Не все изображения поддерживаются встроенным просмотрщиком. Проверьте макет."
COMPLEX="Проверьте схемы, диаграммы и встроенные объекты. Для точной печати сохраните PDF из исходной программы."


def clamp(value,lo,hi):
    return min(hi,max(lo,value))


def number(value,default=0,limit=1e10):
    try:
        n=float(value)
        return clamp(n,-limit,limit) if isfinite(n) else default
    except (ValueError,TypeError):
        return default


def yes(value):
    return str(value).lower() in ('1','true','yes','on','t')


def attr(el,key,default=None):
    return el.get(key,default) if el is not None else default


def val(el,path,default=None,key='val'):
    return attr(el.find(path),key,default) if el is not None else default


def rgb(code,default=None):
    if not code:
        return default
    code=code.lstrip('#')
    if re.fullmatch('[a-fA-F0-9]{6}',code):
        return int(code,16)
    return default


def fill(c,color):
    c.setFillColorRGB((color>>16)/255,(color>>8&255)/255,(color&255)/255)


def stroke(c,color,width=.5):
    c.setStrokeColorRGB((color>>16)/255,(color>>8&255)/255,(color&255)/255)
    c.setLineWidth(width)


def clip(c,x,y,w,h):
    p=c.beginPath()
    p.rect(x,y,w,h)
    c.clipPath(p,stroke=0,fill=0)


def relative(part,href):
    """Resolve archive part names only. Do not follow external or local OS paths."""
    if not href:
        return None
    href=unquote(href).replace('\\','/')
    if ':' in href or href.startswith('//') or '\0' in href:
        return None
    path=posixpath.normpath(posixpath.join(posixpath.dirname(part),href)).lstrip('/')
    return None if path.startswith('../') else path


def local(name):
    if name.startswith('{'):
        ns,name=name[1:].rsplit('}',1)
        if name=='id' and ns.endswith('/relationships'):
            return 'relid'
    return name


class Package:
    """Bound ZIP expansion, XML complexity and image size independently."""
    def __init__(self,z,out,checkpoint):
        self.z=z
        self.checkpoint=checkpoint
        self.warnings=[]
        self.page=0
        self.budget=384*MIB
        self.nodes=1100000
        self.images={}
        self.xmlcache={}
        self.links={}
        self.pixels=170_000_000
        self.c=Canvas(str(out),pagesize=A4,pageCompression=1,initialFontName='Opu')
        self.c.setCreator('ОПУ Конвектор')
        self.c.setTitle('')
        self.c.setAuthor('')

    def warn(self,s):
        if s not in self.warnings:
            self.warnings.append(s)

    def start(self,w,h):
        self.checkpoint()
        if not (1<=w<=WIDTH_LIMIT and 1<=h<=WIDTH_LIMIT):
            raise ValueError("Размер страницы выходит за пределы встроенного импорта.")
        if self.page>=3000:
            raise ValueError("Слишком много страниц для встроенного импорта.")
        self.page+=1
        self.c.setPageSize((w,h))
        self.c.translate(0,h)
        self.c.scale(1,-1)

    def data(self,name,limit):
        self.checkpoint()
        info=self.z.getinfo(name)
        if info.flag_bits & 1:
            raise ValueError("Документ защищён паролем.")
        if info.file_size>min(self.budget,limit):
            raise ValueError("Слишком большой объект в документе. Сохраните его в PDF.")
        self.budget-=info.file_size
        return self.z.read(info)

    def xml(self,part,required=True,cache=False):
        if not part or part not in self.z.NameToInfo:
            if required:
                raise ValueError("Не найден обязательный раздел документа.")
            return None
        if part in self.xmlcache:
            return self.xmlcache[part]
        raw=self.data(part,32*MIB)
        events=XML.iterparse(BytesIO(raw),events=('start','end'),forbid_dtd=True)
        depth=0
        for event,elem in events:
            if event=='start':
                depth+=1
                self.nodes-=1
                if self.nodes%4096==0:
                    self.checkpoint()
                if self.nodes<0 or depth>130:
                    raise ValueError("Документ слишком сложен для встроенного импорта.")
                elem.tag=local(elem.tag)
                if elem.attrib:
                    elem.attrib={local(k):v for k,v in elem.attrib.items()}
            else:
                depth-=1
        if cache:
            self.xmlcache[part]=events.root
        return events.root

    def rels(self,part):
        if part not in self.links:
            folder,leaf=posixpath.split(part)
            root=self.xml(posixpath.join(folder,'_rels',leaf+'.rels'),False)
            links={}
            if root is not None:
                for r in root:
                    if r.get('TargetMode','').lower()=='external':
                        continue
                    dest=relative(part,r.get('Target'))
                    if dest in self.z.NameToInfo:
                        links[r.get('Id')]=(dest,r.get('Type','').rsplit('/',1)[-1])
            self.links[part]=links
        return self.links[part]

    def linked(self,part,rid):
        return self.rels(part).get(rid,(None,None))[0]

    def linktype(self,part,kind):
        return next((dest for dest,typ in self.rels(part).values() if typ==kind),None)

    def picture(self,path):
        if not path or path not in self.z.NameToInfo:
            self.warn(BAD_IMAGE)
            return None
        if path not in self.images:
            data=self.data(path,80*MIB)
            try:
                raw=BytesIO(data)
                with Image.open(raw,formats=['JPEG','PNG','GIF','BMP','TIFF','WEBP']) as source:
                    w,h=source.size
                    if w*h>min(self.pixels,54_000_000):
                        raise ValueError("Слишком крупное изображение для встроенного импорта.")
                    self.pixels-=w*h
                    if source.format=='JPEG' and source.getexif().get(274,1)==1:
                        image=ImageReader(BytesIO(data))
                    else:
                        im=ImageOps.exif_transpose(source)
                        w,h=im.size
                        if im.mode not in ('L','RGB','RGBA','CMYK') or 'transparency' in im.info:
                            im=im.convert('RGBA')
                        image=ImageReader(im)
                    image.getRGBData()
                    form="Picture"+str(len(self.images)+1)
                    self.c.beginForm(form,0,0,1,1)
                    try:
                        self.c.drawImage(image,0,0,1,1,mask='auto')
                    finally:
                        self.c.endForm()
                    self.images[path]=Picture(form,w*.75,h*.75)
            except (OSError,ValueError,KeyError,Image.DecompressionBombError):
                self.warn(BAD_IMAGE)
                self.images[path]=None
        return self.images[path]


@dataclass(frozen=True,slots=True)
class Picture:
    name:str
    w:float
    h:float
    crop:tuple=(0,0,0,0)

    def sized(self,w,h):
        if w<=0 and h<=0:
            return self
        return replace(self,w=w if w>0 else self.w*h/self.h,h=h if h>0 else self.h*w/self.w)

    def draw(self,c,x,y):
        l,t,r,b=self.crop
        if l+r>.999 or t+b>.999 or min(self.w,self.h)<=0:
            return
        w,h=self.w/(1-l-r),self.h/(1-t-b)
        c.saveState()
        if l or t or r or b:
            clip(c,x,y,self.w,self.h)
        c.translate(x-l*w,y-t*h+h)
        c.scale(w,-h)
        c.doForm(self.name)
        c.restoreState()


def crop_rect(node):
    return tuple(clamp(number(attr(node,k))/100000.,-4,1) for k in 'ltrb')


@dataclass(frozen=True,slots=True)
class Font:
    size:float=11.
    bold:bool=False
    italic:bool=False
    color:int=0
    underline:bool=False
    strike:bool=False
    shift:float=0.
    background:object=None
    caps:bool=False

    @property
    def name(self):
        return 'Opu'+('Bold' if self.bold else '')+('Italic' if self.italic else '')


@lru_cache(maxsize=4096)
def short_width(s,font):
    return pdfmetrics.stringWidth(s,font,1)


def text_width(s,f):
    return f.size*short_width(s,f.name) if len(s)<80 else pdfmetrics.stringWidth(s,f.name,f.size)


@dataclass(slots=True)
class Line:
    runs:list
    x:float
    height:float
    baseline:float
    extra:float=0.
    background:object=None
    span:float=0.

    def draw(self,c,x,y):
        if self.background is not None:
            fill(c,self.background)
            c.rect(x,y,self.span,self.height,stroke=0,fill=1)
        x+=self.x
        base=y+self.baseline
        for item,style,w in self.runs:
            if isinstance(item,Picture):
                item.draw(c,x,base-item.h)
            else:
                py=base-style.shift
                sz=style.size
                if style.background is not None:
                    fill(c,style.background)
                    c.rect(x,py-.89*sz,w,sz*1.14,fill=1,stroke=0)
                if item.strip():
                    fill(c,style.color)
                    label=c.beginText()
                    label.setTextTransform(1,0,0,-1,x,py)
                    label.setFont(style.name,sz)
                    label.textOut(item)
                    c.drawText(label)
                if style.underline or style.strike:
                    stroke(c,style.color,max(.35,sz*.05))
                    if style.underline:c.line(x,py+sz*.11,x+w,py+sz*.11)
                    if style.strike:c.line(x,py-sz*.29,x+w,py-sz*.29)
            x+=w+self.extra*(item.count(' ') if isinstance(item,str) else 0)


def space(h):
    return Line([],0,max(0,h),0)


def wrap(runs,width,base=Font(),align='left',first=0,indent=0,right=0,leading=1.15,
         exact=None,minimum=0,tab=36,stops=(),background=None,no_wrap=False):
    """Shared rich-text layout, in points, with coordinates measured from the top left."""
    lines=[]
    row=[]
    used=0
    left=indent+first
    limit=max(1,width-left-right)
    def flush(last=False):
        nonlocal row,left,limit,used
        while row and isinstance(row[-1][0],str) and not row[-1][0].strip(' '):
            used-=row.pop()[2]
        up=down=0.
        for value,s,w in row:
            if isinstance(value,Picture):
                up=max(up,value.h)
            else:
                up=max(up,s.size*.9+s.shift)
                down=max(down,s.size*.23-s.shift)
        if up+down<=0:
            up,down=base.size*.9,base.size*.23
        height=max(.5,minimum,exact or (up+down)*leading/1.13)
        baseline=up+(height-up-down)*.5
        slop=max(0,limit-used)
        offset=slop/2 if align in ('center','ctr','centre') else slop if align in ('right','r','end') else 0
        extra=0.
        if not last and align in ('both','justify','just','distribute'):
            n=sum(s.count(' ') for s,_,_ in row if isinstance(s,str))
            if n: extra=slop/n
        compact=[]
        for value,s,w in row:
            if compact and isinstance(value,str) and isinstance(compact[-1][0],str) and compact[-1][1]==s and not extra and value!='\t':
                last_item,_,last_w=compact[-1]
                if last_item!='\t' and len(last_item)<512:
                    compact[-1]=(last_item+value,s,last_w+w)
                    continue
            compact.append((value,s,w))
        lines.append(Line(compact,left+offset,height,baseline,extra,background,width))
        row=[]
        used=0
        left=indent
        limit=max(1,width-left-right)

    for item,f in runs:
        if isinstance(item,Picture):
            if row and item.w+used>limit+.001:
                flush()
            if item.w>limit and not no_wrap:
                item=item.sized(limit,0)
            row.append((item,f,item.w))
            used+=item.w
            continue
        if f.caps:item=item.upper()
        for match in re.finditer(r'\n|\t| +|[^ \t\n]+',item.replace('\r','').replace('\u00ad','')):
            word=match[0]
            if word=='\n':
                flush(True)
                continue
            if word=='\t':
                stop=next((v for v in stops if v>left+used+.2),None)
                w=max(0,stop-left-used if stop is not None else tab-(left+used)%tab)
                row.append((word,f,w));used+=w
                continue
            whitespace=word.startswith(' ')
            if whitespace and not row and lines: continue
            w=text_width(word,f)
            if not no_wrap and used+w>limit+.01 and row and not whitespace:
                flush()
            if not no_wrap and not whitespace and w>limit+.01:
                seq=[]
                sw=0
                for ch in word:
                    cw=text_width(ch,f)
                    if sw>0 and sw+cw>limit:
                        row.append((''.join(seq),f,sw))
                        used=sw
                        flush()
                        seq=[]
                        sw=0
                    seq.append(ch)
                    sw+=cw
                word,w=''.join(seq),sw
            used+=w
            row.append((word,f,w))
    flush(True)
    return lines


def draw_lines(c,lines,x,y):
    for line in lines:
        line.draw(c,x,y)
        y+=line.height
    return y


def height(lines):
    return sum(l.height for l in lines)


@dataclass(slots=True)
class Page:
    w:float=A4[0]
    h:float=A4[1]
    left:float=54.
    right:float=54.
    top:float=54.
    bottom:float=54.

    def __post_init__(self):
        if self.w-self.left-self.right<12 or self.h-self.top-self.bottom<12:
            raise ValueError("Слишком узкая область печати в документе.")


@dataclass(slots=True)
class Cell:
    x:float
    w:float
    lines:list
    background:object=None
    border:object=0x9C9C9C
    pad:float=4.
    align:str='top'


def draw_cells(c,cells,x,y,h):
    for cell in cells:
        px=x+cell.x
        if cell.background is not None:
            fill(c,cell.background)
            c.rect(px,y,cell.w,h,fill=1,stroke=0)
        if cell.border is not None:
            stroke(c,cell.border,.55)
            c.rect(px,y,cell.w,h,stroke=1,fill=0)
        gap=max(0,h-height(cell.lines))
        dy=gap if cell.align in ('b','bottom') else gap/2 if cell.align in ('ctr','center','middle') else 0
        c.saveState()
        clip(c,px,y,cell.w,h)
        draw_lines(c,cell.lines,px+cell.pad,y+dy)
        c.restoreState()


class Flow:
    """Paginate document blocks while preserving explicit breaks and table rows."""
    def __init__(self,doc):
        self.doc=doc
        self.c=doc.c
        self.page=None
        self.y=0.
        self.used=False
        self.decorate=None

    def section(self,page,decorate=None,continuous=False):
        if continuous and self.page and (self.page.w,self.page.h)==(page.w,page.h):
            self.page=page
            self.decorate=decorate
            return
        if self.page:self.c.showPage()
        self.page=page
        self.decorate=decorate
        self.new(False)

    @property
    def width(self):
        return self.page.w-self.page.left-self.page.right

    @property
    def avail(self):
        return self.page.h-self.page.bottom-self.y

    def new(self,finish=True):
        if finish:
            self.c.showPage()
        p=self.page
        self.doc.start(p.w,p.h)
        self.y=p.top
        self.used=False
        if self.decorate:
            self.decorate(self)

    def lines(self,lines,before=0,after=0,keep=False,together=0):
        if not lines:
            return
        needed=(height(lines) if keep else lines[0].height)+together
        if self.used and self.avail<before+needed-.05 and needed<self.page.h-self.page.top-self.page.bottom:
            self.new()
        self.y+=before
        for line in lines:
            if self.avail<line.height-.1 and self.used:
                self.new()
            if line.height>self.avail+.1 and line.runs:
                self.doc.warn("Часть абзаца выше печатной области. Проверьте границы текста и изображений.")
            line.draw(self.c,self.page.left,self.y)
            self.y+=line.height
            self.used=True
        self.y+=after

    def row(self,cells,minimum=0,x=0):
        # Split an exceptionally tall cell on line boundaries, even across many pages.
        full=self.page.h-self.page.top-self.page.bottom
        h=max(minimum,max((height(cell.lines) for cell in cells),default=0))
        if h>self.avail+.05 and self.used:
            self.new()
        if h<=full+.05:
            draw_cells(self.c,cells,self.page.left+x,self.y,h)
            self.y+=h
            self.used=True
            return
        starts=[0]*len(cells)
        while True:
            batch=[]
            for i,cell in enumerate(cells):
                end=starts[i]
                local=0
                while end<len(cell.lines) and (local+cell.lines[end].height<=full or end==starts[i]):
                    local+=cell.lines[end].height
                    end+=1
                batch.append(replace(cell,lines=cell.lines[starts[i]:end]))
                starts[i]=end
            h=max((height(cell.lines) for cell in batch),default=0)
            if h>full+.05:self.doc.warn("Высокая строка таблицы выходит за границы листа.")
            draw_cells(self.c,batch,self.page.left+x,self.y,min(full,h))
            self.y+=min(full,h)
            self.used=True
            if all(start>=len(cell.lines) for start,cell in zip(starts,cells)):break
            self.new()


def render(path,kind,out,checkpoint):
    """Convert to a temporary PDF, returning plain Russian notices for the caller."""
    officefonts.register()
    kind=kind.lower().lstrip('.')
    try:
        with ZipFile(path) as archive:
            if len(archive.infolist())>30000:
                raise ValueError('Слишком много частей в офисном документе.')
            doc=Package(archive,out,checkpoint)
            if kind in ('docx','docm','dotx','dotm'):
                import docxlayout
                docxlayout.draw(doc)
            elif kind in ('pptx','pptm','ppsx','ppsm','potx','potm'):
                import pptxlayout
                pptxlayout.draw(doc)
            elif kind in ('odt','odp','ott','otp'):
                import odflayout
                odflayout.draw(doc,kind in ('odp','otp'))
            else:
                raise ValueError("Неизвестный тип офисного документа.")
            if not doc.page:
                raise ValueError("В документе нет страниц.")
            checkpoint()
            doc.c.save()
            return doc.warnings
    except (BadZipFile,XML.ParseError,DefusedXmlException) as exc:
        raise ValueError("Документ повреждён или содержит неподдерживаемые XML-данные.") from exc

