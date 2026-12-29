"""Offline ODT and ODP layout. Keep ODF page boxes, text and simple objects vector."""
from math import degrees
import re
from officelayout import (A4, COMPLEX, BAD_IMAGE, Page, Flow, Font, Cell, relative,
                          wrap, draw_cells, draw_lines, fill, stroke, clip, height,
                          attr, number, space, rgb, clamp, yes)


UNITS = {'mm':72/25.4, 'cm':72/2.54, 'in':72, 'pt':1, 'pc':12, 'px':.75, '':1}
LENGTH = re.compile(r'([+-]?(?:\d+(?:\.\d*)?|\.\d+))(mm|cm|in|pt|pc|px|%)?')


def distance(v, default=0, ref=0):
    m = LENGTH.fullmatch(str(v).strip())
    if not m:
        return default
    n,unit = m.groups()
    return clamp(number(n)*(ref/100 if unit=='%' else UNITS[unit or '']),-50000,50000)


def count(el,key,maximum=1024):
    n = int(number(el.get(key),1))
    if not 1<=n<=maximum:
        raise ValueError('Слишком много повторов в документе OpenDocument.')
    return n


def text_style(style, base):
    size = clamp(distance(style.get('font-size'), base.size, base.size),1,720)
    bold = style.get('font-weight')
    shift = base.shift
    if 'text-position' in style:
        pos = style['text-position'].split()
        if pos:
            shift = {'super':.35*size, 'sub':-.2*size}.get(pos[0],distance(pos[0],0,size))
            if len(pos)>1:
                size = clamp(distance(pos[1],size,size),1,720)
    return Font(size,
                (bold=='bold' or number(bold)>=600) if bold else base.bold,
                style.get('font-style') in ('italic','oblique') if 'font-style' in style else base.italic,
                rgb(style.get('color'),base.color),
                style['text-underline-style']!='none' if 'text-underline-style' in style else base.underline,
                style['text-line-through-style']!='none' if 'text-line-through-style' in style else base.strike,
                shift,
                rgb(style['highlight']) if 'highlight' in style else base.background,
                style.get('text-transform')=='uppercase' if 'text-transform' in style else base.caps)


def background(style):
    if style.get('fill')=='solid':
        return rgb(style.get('fill-color'))
    return rgb(style.get('background-color'))


def border(s):
    if not s or s=='none':
        return None
    return rgb(s.split()[-1],0)


def props(item):
    result = {}
    if 'master-page-name' in item.attrib:
        result['master-page-name']=item.get('master-page-name')
    for child in item:
        if not child.tag.endswith('-properties'):
            continue
        for key,value in child.attrib.items():
            if key=='background-color' and child.tag=='text-properties':
                key='highlight'
            result[key]=value
    return result


class OpenDocument:
    def __init__(self,doc,slides):
        self.doc=doc
        self.c=doc.c
        self.slides=slides
        self.styles={}
        self.cache={}
        self.defaults={}
        self.lists={}
        self.masters={}
        self.layouts={}
        self.images={}
        self.cells=0
        self.expanded=0
        self.body=None
        self.measure=0
        for path in ('styles.xml','content.xml'):
            root=doc.xml(path,path=='content.xml')
            if root is None:
                continue
            for section in root:
                if section.tag=='body':
                    self.body=section.find('presentation' if slides else 'text')
                if section.tag not in ('styles','automatic-styles','master-styles'):
                    continue
                for item in section:
                    name=item.get('name')
                    family=item.get('family')
                    if item.tag=='style':
                        self.styles[family,name]=(item.get('parent-style-name'),props(item))
                    elif item.tag=='default-style':
                        self.defaults[family]=props(item)
                    elif item.tag=='page-layout':
                        self.layouts[name]=item
                    elif item.tag=='master-page':
                        self.masters[name]=item
                    elif item.tag=='list-style':
                        for level in item:
                            self.lists[name,level.get('level','1')]=level
                    elif item.tag=='fill-image':
                        self.images[name]=relative(path,item.get('href'))
        if self.body is None:
            raise ValueError('Не найдено содержимое OpenDocument.')

    def style(self,family,name,depth=0):
        if not name or depth>=24:
            return self.defaults.get(family,{})
        key=(family,name)
        if key not in self.cache:
            parent,own=self.styles.get(key,(None,{}))
            self.cache[key]={**self.style(family,parent,depth+1),**own}
        return self.cache[key]

    def pic(self,frame):
        for el in frame.findall('image'):
            item=self.doc.picture(relative('content.xml',el.get('href')))
            if item:
                return item.sized(distance(frame.get('width')),distance(frame.get('height')))
        self.doc.warn(BAD_IMAGE)

    def runs(self,el,font):
        if el.text:
            yield el.text,font
        for child in el:
            tag=child.tag
            if tag=='s':
                n=count(child,'c',10000)
                self.expanded+=n
                if self.expanded>3_000_000:
                    raise ValueError('Слишком много пробелов в документе OpenDocument.')
                yield ' '*n,font
            elif tag=='line-break':
                yield '\n',font
            elif tag=='tab':
                yield '\t',font
            elif tag in ('page-number','page-number-field'):
                yield str(self.doc.page),font
            elif tag=='frame':
                if child.find('image') is not None:
                    pic=self.pic(child)
                    if pic:yield pic,font
                elif child.find('text-box') is not None:
                    for p in child.findall('text-box/p'):
                        yield from self.runs(p,font)
                else:self.doc.warn(COMPLEX)
            elif tag in ('annotation','note','note-body','tracked-changes','script','binary-data','object','object-ole'):
                if tag in ('note','object','object-ole'):self.doc.warn(COMPLEX)
            else:
                style=self.style('text',child.get('style-name')) if child.get('style-name') else {}
                if style.get('display')!='none':
                    yield from self.runs(child,text_style(style,font))
            if child.tail:
                yield child.tail,font

    def blocks(self,node,level=0,listname=None,prefix=''):
        for child in node:
            if child.tag in ('p','h','table'):
                yield child,level,prefix
                prefix=''
            elif child.tag=='list':
                name=child.get('style-name',listname)
                info=self.lists.get((name,str(level+1)))
                index=int(number(attr(info,'start-value'),1))
                for item in child:
                    if item.tag not in ('list-item','list-header'):continue
                    index=int(number(item.get('start-value'),index))
                    mark='• '
                    if info is not None and info.tag=='list-level-style-number':
                        mark=info.get('num-prefix','')+str(index)+info.get('num-suffix','.')+' '
                    yield from self.blocks(item,level+1,name,mark if item.tag=='list-item' else '')
                    index+=1
            elif child.tag in ('section','index-body','table-of-content','list-item','list-header'):
                if child.get('display')!='none':yield from self.blocks(child,level,listname)
            elif child.tag in ('object','object-ole','applet','plugin','forms'):
                self.doc.warn(COMPLEX)

    def paragraph(self,el,width,depth,prefix,parent=None):
        style={**(parent or {}),**self.style('paragraph',el.get('style-name'))}
        base=text_style(style,Font(18 if self.slides else 11))
        left=distance(style.get('margin-left'),0,width)
        right=distance(style.get('margin-right'),0,width)
        first=distance(style.get('text-indent'),0,width)
        gap=style.get('line-height','')
        exact=distance(gap) if not gap.endswith('%') else None
        leading=1.15*(number(gap[:-1],100)/100 if gap.endswith('%') else 1)
        if depth:
            if not left:left=depth*base.size*1.35
            if not first:first=-base.size*1.2
        seq=list(self.runs(el,base))
        if prefix:seq.insert(0,(prefix,base))
        self.measure+=sum(len(s) for s,f in seq if isinstance(s,str))
        if self.measure>6_000_000 or len(seq)>100000:
            raise ValueError('Документ слишком сложен для встроенного импорта.')
        lines=wrap(seq,width,base,align=style.get('text-align','left'),first=first,indent=left,right=right,
                   leading=clamp(leading,.75,12),exact=exact,tab=max(1,distance(style.get('tab-stop-distance'),36)),
                   background=rgb(style.get('background-color')))
        return lines, max(0,distance(style.get('margin-top'))),max(0,distance(style.get('margin-bottom')))

    def text(self,node,width,parent=None):
        lines=[]
        for el,depth,prefix in self.blocks(node):
            if el.tag=='table':
                self.doc.warn(COMPLEX)
                continue
            block,before,after=self.paragraph(el,width,depth,prefix,parent)
            if before:lines.append(space(before))
            lines.extend(block)
            if after:lines.append(space(after))
        return lines

    def table(self,table,width):
        cols=[]
        rows=[]
        def parts(el):
            for item in el:
                if item.tag in ('table-row','table-column'):
                    yield item
                elif item.tag in ('table-header-rows','table-header-columns','table-rows','table-columns','table-row-group','table-column-group'):
                    yield from parts(item)
        for part in parts(table):
            if part.tag=='table-row':
                rows.append(part)
            else:
                st=self.style('table-column',part.get('style-name'))
                size=distance(st.get('column-width')) or number(st.get('rel-column-width','').rstrip('*'),1)
                cols.extend([max(.1,size)]*count(part,'number-columns-repeated'))
                if len(cols)>1024:raise ValueError('Слишком много столбцов в таблице.')
        if not rows:return
        if not cols:
            n=sum(count(c,'number-columns-repeated') for c in rows[0] if c.tag in ('table-cell','covered-table-cell'))
            if not 1<=n<=1024:raise ValueError('Проверьте число столбцов в таблице.')
            cols=[1]*n
        scale=width/sum(cols)
        edges=[0]
        for size in cols:edges.append(edges[-1]+size*scale)
        for row in rows:
            self.doc.checkpoint()
            style=self.style('table-row',row.get('style-name'))
            min_h=distance(style.get('row-height',style.get('min-row-height')))
            j=0
            cells=[]
            for item in row:
                if item.tag not in ('table-cell','covered-table-cell'):continue
                repeated=count(item,'number-columns-repeated')
                if item.tag=='covered-table-cell':
                    j+=repeated
                    continue
                st=self.style('table-cell',item.get('style-name',row.get('default-cell-style-name')))
                span=count(item,'number-columns-spanned')
                if count(item,'number-rows-spanned')>1:self.doc.warn('Проверьте объединённые строки таблицы.')
                for _ in range(repeated):
                    self.cells+=1
                    if self.cells>100000:raise ValueError('Слишком много ячеек в документе.')
                    if j>=len(cols):
                        self.doc.warn('В таблице недостаёт описаний столбцов. Проверьте ячейки справа.')
                        break
                    w=edges[min(len(cols),j+span)]-edges[j]
                    pad=clamp(distance(st.get('padding-left',st.get('padding')),3),0,w*.45)
                    top=distance(st.get('padding-top',st.get('padding')),2)
                    bottom=distance(st.get('padding-bottom',st.get('padding')),2)
                    lines=[space(top),*self.text(item,max(1,w-pad*2),st),space(bottom)]
                    cells.append(Cell(edges[j],w,lines,background(st),border(st.get('border',st.get('border-bottom'))),
                                      pad,st.get('vertical-align',st.get('textarea-vertical-align','top'))))
                    j+=1
            for _ in range(count(row,'number-rows-repeated',3000)):
                self.cells+=len(cells)
                if self.cells>200000:raise ValueError('Слишком много повторов строк в таблице.')
                yield cells,min_h


    def layout(self,name):
        master=self.masters.get(name,next(iter(self.masters.values()),None))
        layout=self.layouts.get(attr(master,'page-layout-name'),next(iter(self.layouts.values()),None))
        props=layout.find('page-layout-properties') if layout is not None else None
        w,h=(720,540) if self.slides else A4
        w=distance(attr(props,'page-width'),w)
        h=distance(attr(props,'page-height'),h)
        return master,layout,props,w,h

    def section(self,flow,name):
        master,layout,props,w,h=self.layout(name)
        margins=[distance(attr(props,'margin-'+side,attr(props,'margin')),54) for side in ('left','right','top','bottom')]
        header=master.find('header') if master is not None else None
        footer=master.find('footer') if master is not None else None
        top,bottom=margins[2:]
        def allowance(key):
            opts=layout.find(key+'-style/header-footer-properties') if layout is not None else None
            return max(16,distance(attr(opts,'min-height')),distance(attr(opts,'height')))
        if header is not None:margins[2]+=allowance('header')
        if footer is not None:margins[3]+=allowance('footer')
        def decorate(f):
            if header is not None:
                draw_lines(self.c,self.text(header,f.width),f.page.left,top)
            if footer is not None:
                lines=self.text(footer,f.width)
                draw_lines(self.c,lines,f.page.left,h-bottom-height(lines))
        flow.section(Page(w,h,*margins),decorate)

    def word(self):
        flow=Flow(self.doc)
        page_break=False
        for el,level,prefix in self.blocks(self.body):
            self.doc.checkpoint()
            style=self.style('table' if el.tag=='table' else 'paragraph',el.get('style-name'))
            if flow.page is None or style.get('master-page-name'):
                self.section(flow,style.get('master-page-name'))
            elif flow.used and (page_break or style.get('break-before')=='page'):
                flow.new()
            page_break=style.get('break-after')=='page'
            if el.tag=='table':
                width=distance(style.get('width',style.get('rel-width')),flow.width,flow.width)
                width=clamp(width,1,flow.width)
                x=distance(style.get('margin-left'))
                if style.get('align')=='center':x=(flow.width-width)/2
                if style.get('align')=='right':x=flow.width-width
                flow.y+=max(0,distance(style.get('margin-top')))
                for cells,minimum in self.table(el,width):
                    flow.row(cells,minimum,x)
                flow.y+=max(0,distance(style.get('margin-bottom')))
            else:
                lines,before,after=self.paragraph(el,flow.width,level,prefix)
                flow.lines(lines,before,after,style.get('keep-together')=='always')
                color=border(style.get('border-bottom'))
                if color is not None:
                    stroke(self.c,color)
                    self.c.line(flow.page.left,flow.y-after,flow.page.w-flow.page.right,flow.y-after)

    def transform(self,value):
        for op,params in reversed(re.findall(r'([A-Za-z]+)\s*\(([^()]*)\)',value)):
            a=params.replace(',',' ').split()
            if op=='translate' and a:
                self.c.translate(distance(a[0]),distance(a[1]) if len(a)>1 else 0)
            elif op=='rotate' and a:
                self.c.rotate(-degrees(number(a[0])))
            elif op=='scale' and a:
                self.c.scale(number(a[0],1),number(a[1] if len(a)>1 else a[0],1))
            else:
                self.doc.warn(COMPLEX)

    def shape(self,el):
        if el.tag in ('notes','theme','animations','seq','par','event-listeners','desc','title','glue-point'):return
        if el.get('display')=='none' or yes(el.get('placeholder')):return
        self.doc.checkpoint()
        c=self.c
        c.saveState()
        try:
            self.transform(el.get('transform',''))
            if el.tag=='g':
                for child in el:self.shape(child)
                return
            name=el.get('style-name')
            family='presentation' if ('presentation',name) in self.styles else 'graphic'
            st=self.style(family,name)
            if el.tag in ('line','connector'):
                stroke(c,rgb(st.get('stroke-color'),0),distance(st.get('stroke-width')) or .75)
                c.line(*(distance(el.get(k)) for k in ('x1','y1','x2','y2')))
                return
            if el.tag not in ('frame','custom-shape','rect','ellipse','circle'):
                self.doc.warn(COMPLEX)
                return
            w,h=distance(el.get('width')),distance(el.get('height'))
            c.translate(distance(el.get('x')),distance(el.get('y')))
            self.object(el,st,w,h)
        finally:
            c.restoreState()

    def object(self,el,style,w,h):
        c=self.c
        color=background(style)
        outline=style.get('stroke','none')!='none'
        if color is not None:fill(c,color)
        if outline:stroke(c,rgb(style.get('stroke-color'),0),distance(style.get('stroke-width')) or .75)
        if style.get('fill') in ('gradient','hatch','bitmap'):self.doc.warn(COMPLEX)
        if color is not None or outline:
            kind=attr(el.find('enhanced-geometry'),'type',el.tag).lower()
            flags=dict(fill=int(color is not None),stroke=int(outline))
            if kind in ('ellipse','circle','ooxml-ellipse'):
                c.ellipse(0,0,w,h,**flags)
            elif kind in ('ooxml-roundrect','round-rectangle') or 'corner-radius' in el.attrib:
                c.roundRect(0,0,w,h,distance(el.get('corner-radius'),min(w,h)*.15),**flags)
            else:
                if kind not in ('rectangle','rect','frame','ooxml-rect'):self.doc.warn(COMPLEX)
                c.rect(0,0,w,h,**flags)
        table=el.find('table')
        if table is not None:
            y=0
            for cells,minimum in self.table(table,max(w,1)):
                row_h=max(minimum,max((height(cell.lines) for cell in cells),default=0))
                draw_cells(c,cells,0,y,row_h)
                y+=row_h
            return
        if el.find('image') is not None:
            pic=self.pic(el)
            if pic:pic.draw(c,0,0)
            return
        if el.find('object') is not None or el.find('object-ole') is not None:
            self.doc.warn(COMPLEX)
            return
        body=el.find('text-box')
        if body is None:body=el
        left,right,top,bottom=[distance(style.get('padding-'+side,style.get('padding'))) for side in ('left','right','top','bottom')]
        parent={**style,**self.style('paragraph',el.get('text-style-name'))}
        lines=self.text(body,max(1,w-left-right),parent)
        if not lines:return
        content=height(lines)
        available=h-top-bottom
        align=style.get('textarea-vertical-align')
        delta=max(0,available-content)
        y=top+(delta/2 if align=='middle' else delta if align=='bottom' else 0)
        c.translate(left,y)
        if 0<available<content and style.get('auto-grow-height')!='true':
            scale=available/content
            if scale<.9:self.doc.warn('Текст уменьшен для размещения внутри рамки. Проверьте слайды.')
            c.scale(scale,scale)
        draw_lines(c,lines,0,0)

    def presentation(self):
        for page in self.body.findall('page'):
            if page.get('visibility')=='hidden':continue
            master,_,_,w,h=self.layout(page.get('master-page-name'))
            self.doc.start(w,h)
            style={**self.style('drawing-page',attr(master,'style-name')),
                   **self.style('drawing-page',page.get('style-name'))}
            if yes(style.get('background-visible','true')):
                color=background(style)
                if color is not None:
                    fill(self.c,color)
                    self.c.rect(0,0,w,h,fill=1,stroke=0)
                elif style.get('fill')=='bitmap':
                    pic=self.doc.picture(self.images.get(style.get('fill-image-name')))
                    if pic:pic.sized(w,h).draw(self.c,0,0)
                    else:self.doc.warn(BAD_IMAGE)
                elif style.get('fill') in ('gradient','hatch'):self.doc.warn(COMPLEX)
            if master is not None and yes(style.get('background-objects-visible','true')):
                for el in master:
                    if not el.get('class'):self.shape(el)
            for el in page:self.shape(el)
            self.c.showPage()


def draw(doc,slides):
    model=OpenDocument(doc,slides)
    if slides:model.presentation()
    else:model.word()
