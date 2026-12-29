"""WordprocessingML layout for the local fallback, independent of Microsoft Word."""
from dataclasses import replace
import re
from officelayout import (A4, EMU, Font, Flow, Page, Picture, Cell, attr, val, number, yes, rgb, clamp,
                          fill, stroke, wrap, height, draw_lines, space, crop_rect, COMPLEX)

HIGHLIGHTS={'yellow':0xffff00,'green':0x00ff00,'cyan':0x00ffff,'magenta':0xff00ff,'blue':0x0000ff,
            'red':0xff0000,'lightGray':0xcccccc,'darkGray':0x777777,'black':0,'white':0xffffff}


def tw(value,fallback=0):
    return number(value,fallback*20)/20


def enabled(parent,key,default=False):
    item=parent.find(key) if parent is not None else None
    return yes(item.get('val','1')) if item is not None else default


def attrs(node,*keys):
    if node is None:return {}
    return {k:node.get(k) for k in keys if k in node.attrib}


def parse_font(p,f):
    if p is None:return f
    sz=clamp(number(val(p,'sz'),f.size*2)/2,1,700)
    color=rgb(val(p,'color'),f.color)
    bg=HIGHLIGHTS.get(val(p,'highlight'),rgb(val(p,'shd',key='fill'),f.background))
    rise=val(p,'vertAlign')
    shift=tw(val(p,'position'),f.shift/10)*10
    if rise in ('subscript','superscript'):
        shift=(-.2 if rise=='subscript' else .32)*sz
        sz*=.68
    return Font(sz,enabled(p,'b',f.bold),enabled(p,'i',f.italic),color,
                val(p,'u','single' if f.underline else 'none') not in ('none','false','0'),
                enabled(p,'strike',f.strike),shift,bg,enabled(p,'caps',f.caps))


def apply_para(options,node):
    if node is None:return
    opts=options
    opts.update(attrs(node.find('spacing'),'before','after','line','lineRule'))
    opts.update(attrs(node.find('ind'),'left','right','start','end','firstLine','hanging'))
    for tag in ('keepNext','keepLines','pageBreakBefore'):
        if node.find(tag) is not None:
            opts[tag]=enabled(node,tag)
    for tag,key in (('jc','align'),('numPr/numId','num'),('numPr/ilvl','level')):
        value=val(node,tag)
        if value is not None:
            opts[key]=value
    if node.find('shd') is not None:
        opts['background']=rgb(val(node,'shd',key='fill'))
    if node.find('tabs') is not None:
        opts['stops']=tuple(sorted(tw(t.get('pos')) for t in node.findall('tabs/tab') if t.get('val')!='clear'))


def child_blocks(parent):
    for el in parent:
        if el.tag in ('p','tbl'):
            yield el
        elif el.tag in ('sdt','sdtContent','customXml','ins','moveTo'):
            yield from child_blocks(el)


def all_runs(el):
    for r in el:
        if r.tag in ('r','fldSimple','oMath','oMathPara'):
            yield r
        elif r.tag in ('hyperlink','sdt','sdtContent','smartTag','customXml','ins','moveTo','dir','bdo'):
            yield from all_runs(r)
        elif r.tag=='AlternateContent':
            choice=r.find('Choice')
            if choice is not None:
                yield from all_runs(choice)


def numerals(n,kind):
    if kind in ('lowerLetter','upperLetter'):
        ch=chr((n-1)%26+65)
        return (ch.lower() if kind=='lowerLetter' else ch)*min(8,max(1,(n+25)//26))
    if kind in ('lowerRoman','upperRoman') and 0<n<4000:
        s=''
        for v,t in [(1000,'M'),(900,'CM'),(500,'D'),(400,'CD'),(100,'C'),(90,'XC'),(50,'L'),
                    (40,'XL'),(10,'X'),(9,'IX'),(5,'V'),(4,'IV'),(1,'I')]:
            k,n=divmod(n,v);s+=t*k
        return s.lower() if kind=='lowerRoman' else s
    return str(n)


class Word:
    def __init__(self,doc):
        self.doc=doc
        self.main=doc.linktype('','officeDocument') or 'word/document.xml'
        self.flow=Flow(doc)
        styles=doc.xml(doc.linktype(self.main,'styles') or 'word/styles.xml',False)
        self.styles={}
        self.default_style='Normal'
        self.default_font=Font()
        self.defaults={}
        if styles is not None:
            self.default_font=parse_font(styles.find('docDefaults/rPrDefault/rPr'),self.default_font)
            apply_para(self.defaults,styles.find('docDefaults/pPrDefault/pPr'))
            for st in styles.findall('style'):
                key=st.get('styleId')
                if key:
                    self.styles[key]=st
                    if st.get('type')=='paragraph' and yes(st.get('default')):
                        self.default_style=key
        self.chains={}
        self.numbers={}
        self.abstract={}
        self.counters={}
        numbering=doc.xml(doc.linktype(self.main,'numbering') or 'word/numbering.xml',False)
        if numbering is not None:
            for n in numbering.findall('abstractNum'):
                self.abstract[n.get('abstractNumId')]={l.get('ilvl','0'):l for l in n.findall('lvl')}
            for n in numbering.findall('num'):
                self.numbers[n.get('numId')]=(val(n,'abstractNumId'),{l.get('ilvl','0'):l for l in n.findall('lvlOverride')})
        self.headers={}
        self.bottom_space=0.

    def chain(self,key):
        if key in self.chains:return self.chains[key]
        chain=[]
        i=key
        while i in self.styles and self.styles[i] not in chain and len(chain)<30:
            node=self.styles[i]
            chain.append(node)
            i=val(node,'basedOn')
        self.chains[key]=chain[::-1]
        return self.chains[key]

    def list_marker(self,opt):
        key=opt.get('num')
        if not key or key=='0':return ''
        lvl=int(clamp(number(opt.get('level')),0,8))
        level=str(lvl)
        nid,overrides=self.numbers.get(key,(None,{}))
        node=self.abstract.get(nid,{}).get(level)
        over=overrides.get(level)
        if over is not None and over.find('lvl') is not None:
            node=over.find('lvl')
        if node is None:
            return '•'
        apply_para(opt,node.find('pPr'))
        fmt=val(node,'numFmt','decimal')
        if fmt=='none':return ''
        pattern=val(node,'lvlText','%'+str(lvl+1)+'.')
        if fmt=='bullet':
            return pattern if pattern in ('–','-','•','·','○','▪') else '•'
        start=int(number(val(over,'startOverride',val(node,'start')),1))
        levels=self.counters.setdefault(key,{})
        levels[lvl]=levels.get(lvl,start-1)+1
        for n in list(levels):
            if n>lvl:del levels[n]
        return re.sub(r'%([1-9])',lambda m:numerals(levels.get(int(m[1])-1,1),fmt),pattern)

    def picture(self,part,drawing):
        blip=drawing.find('.//blip')
        if blip is None:
            blip=drawing.find('.//imagedata')
        if blip is None:
            self.doc.warn(COMPLEX)
            return
        target=self.doc.linked(part,blip.get('embed') or blip.get('relid'))
        im=self.doc.picture(target)
        if not im:return
        size=drawing.find('.//extent')
        if size is None:size=drawing.find('.//xfrm/ext')
        im=im.sized(number(attr(size,'cx'))/EMU,number(attr(size,'cy'))/EMU)
        return replace(im,crop=crop_rect(drawing.find('.//srcRect')))

    def runs(self,part,para,font):
        pagefield=False
        provided=False
        for run in all_runs(para):
            if run.tag=='fldSimple':
                if run.get('instr','').strip().split(' ')[0].upper()=='PAGE':
                    yield str(self.doc.page),font
                else:
                    yield from self.runs(part,run,font)
                continue
            if run.tag in ('oMath','oMathPara'):
                self.doc.warn(COMPLEX)
                yield ''.join(t.text or '' for t in run.iter('t')),font
                continue
            props=run.find('rPr')
            if enabled(props,'vanish'):continue
            f=font
            for st in self.chain(val(props,'rStyle')):
                f=parse_font(st.find('rPr'),f)
            f=parse_font(props,f)
            for item in run:
                tag=item.tag
                if tag=='t':
                    if not pagefield:
                        yield item.text or '',f
                    elif not provided:
                        yield str(self.doc.page),f
                        provided=True
                elif tag in ('tab','ptab'):
                    yield '\t',f
                elif tag=='noBreakHyphen':yield '‐',f
                elif tag in ('br','cr'):
                    if item.get('type') in ('page','column'):yield None,f
                    else:yield '\n',f
                elif tag=='instrText' and re.match(r'\s*PAGE\b',item.text or '',re.I):
                    pagefield=True
                    provided=False
                elif tag=='fldChar' and item.get('fldCharType')=='end':
                    if pagefield and not provided:yield str(self.doc.page),f
                    pagefield=False
                elif tag=='sym':
                    try:
                        point=int(item.get('char','0'),16)
                        yield ('•' if point>=0xe000 or point<32 else chr(point)),f
                    except ValueError:pass
                elif tag in ('pict','drawing','AlternateContent'):
                    box=item.find('.//txbxContent')
                    if box is not None:
                        for p in child_blocks(box):
                            if p.tag=='p':yield from self.runs(part,p,f)
                        self.doc.warn("Текст плавающих блоков перенесён в основной текст.")
                        continue
                    if item.find('.//anchor') is not None:
                        self.doc.warn("Плавающие изображения расположены в потоке текста.")
                    im=self.picture(part,item)
                    if im:yield im,f
                elif tag in ('object','footnoteReference','endnoteReference'):
                    self.doc.warn(COMPLEX)

    def paragraph(self,part,p,width,table=False):
        props=p.find('pPr')
        f=self.default_font
        opt=self.defaults.copy()
        sty=val(props,'pStyle',self.default_style)
        for st in self.chain(sty):
            apply_para(opt,st.find('pPr'))
            f=parse_font(st.find('rPr'),f)
        apply_para(opt,props)
        marker=self.list_marker(opt)
        if marker:apply_para(opt,props)
        # Paragraph mark formatting determines the height of empty lines.
        emptyfont=parse_font(props.find('rPr') if props is not None else None,f)
        left=tw(opt.get('start',opt.get('left')))
        first=tw(opt.get('firstLine'))-tw(opt.get('hanging'))
        if marker and first>=0:
            left+=16;first=-16
        rule=opt.get('lineRule','auto')
        line=opt.get('line')
        extra=dict(indent=left,right=tw(opt.get('end',opt.get('right'))),
                   leading=clamp(number(line,240)/240,0.2,12)*1.13 if rule=='auto' else 1.13,
                   exact=tw(line) if rule=='exact' else None,minimum=tw(line) if rule=='atLeast' else 0,
                   stops=opt.get('stops',()),align=opt.get('align','left'),background=opt.get('background'))
        lines=[]
        runs=[]
        if marker:
            runs.extend([(marker,f),('\t',f)])
            extra['stops']=tuple(sorted([left]+list(extra['stops'])))
        for text,style in self.runs(part,p,f):
            if text is None:
                if runs:
                    lines.extend(wrap(runs,width,emptyfont,first=first,**extra))
                    first=0
                    runs=[]
                if not table:lines.append(None)
            else:
                runs.append((text,style))
        if runs or not lines:
            lines.extend(wrap(runs,width,emptyfont,first=first,**extra))
        return lines,opt

    def table(self,part,tab):
        width=self.flow.width
        cols=[tw(c.get('w')) for c in tab.findall('tblGrid/gridCol')]
        rows=tab.findall('tr')
        if not cols:
            count=max((sum(int(clamp(number(val(cell,'tcPr/gridSpan'),1),1,256)) for cell in row.findall('tc')) for row in rows),default=1)
            cols=[1]*int(clamp(count,1,256))
        if len(cols)>512:
            raise ValueError("В таблице слишком много столбцов.")
        pref=tab.find('tblPr/tblW')
        w=tw(attr(pref,'w')) if attr(pref,'type')=='dxa' else 0
        if attr(pref,'type')=='pct':w=width*number(pref.get('w'))/5000
        if not w:w=sum(cols) if sum(cols)>len(cols) else width
        w=clamp(w,1,width)
        total=sum(cols)
        cols=[max(0,n)*w/total if total>0 and min(cols)>=0 else w/len(cols) for n in cols]
        align=val(tab,'tblPr/jc','left')
        x=(width-w)*(.5 if align=='center' else 1 if align=='right' else 0)
        style=self.styles.get(val(tab,'tblPr/tblStyle'))
        edges=tab.find('tblPr/tblBorders')
        if edges is None and style is not None:edges=style.find('tblPr/tblBorders')
        border=None
        if edges is not None:
            edge=edges.find('top')
            if any(b.get('val','single') not in ('nil','none') for b in edges):
                border=rgb(attr(edge,'color'),0x373737)
        for row in rows:
            self.doc.checkpoint()
            cells=[]
            col=int(clamp(number(val(row,'trPr/gridBefore')),0,len(cols)))
            for cell in row.findall('tc'):
                if col>=len(cols):break
                span=int(clamp(number(val(cell,'tcPr/gridSpan'),1),1,len(cols)-col))
                cw=sum(cols[col:col+span])
                bg=rgb(val(cell,'tcPr/shd',key='fill'))
                valign=val(cell,'tcPr/vAlign','top')
                pad=clamp(tw(val(cell,'tcPr/tcMar/left',key='w'),5),0,cw/3)
                lines=[space(2)]
                for el in child_blocks(cell):
                    if el.tag=='p':
                        block,info=self.paragraph(part,el,max(1,cw-2*pad),True)
                        lines.extend(block)
                    else:
                        self.doc.warn("Вложенные таблицы показаны как текст.")
                        text=' '.join(t.text or '' for t in el.iter('t'))
                        lines.extend(wrap([(text,self.default_font)],cw-2*pad))
                lines.append(space(2))
                cells.append(Cell(sum(cols[:col]),cw,lines,bg,border,pad,valign))
                col+=span
            self.flow.row(cells,tw(val(row,'trPr/trHeight')),x)
        self.bottom_space=0

    def header_footer(self,flow,firstpage,first,head,foot,background):
        if background is not None:
            fill(self.doc.c,background)
            self.doc.c.rect(0,0,flow.page.w,flow.page.h,stroke=0,fill=1)
        for kind,gap in [('header',head),('footer',foot)]:
            special='first' if first and self.doc.page==firstpage else 'even' if self.doc.page%2==0 else 'default'
            target=self.headers.get((kind,special))
            if target is None and special=='even':
                target=self.headers.get((kind,'default'))
            if not target:continue
            xml=self.doc.xml(target,False,True)
            if xml is None:continue
            lines=[]
            for item in child_blocks(xml):
                if item.tag=='p':
                    lines.extend(self.paragraph(target,item,flow.width,True)[0])
                elif item.tag=='tbl':
                    for r in item.findall('tr'):
                        content='    '.join(''.join(t.text or '' for t in col.iter('t')) for col in r.findall('tc'))
                        lines.extend(wrap([(content,self.default_font)],flow.width))
            y=gap if kind=='header' else flow.page.h-gap-height(lines)
            draw_lines(self.doc.c,lines,flow.page.left,y)
            if kind=='header':
                flow.y=max(flow.y,y+height(lines))

    def section(self,blocks,section,background):
        sz=section.find('pgSz') if section is not None else None
        mar=section.find('pgMar') if section is not None else None
        if section is not None:
            for name in ('header','footer'):
                for el in section.findall(name+'Reference'):
                    self.headers[name,el.get('type','default')]=self.doc.linked(self.main,el.get('relid'))
            if number(attr(section.find('cols'),'num'),1)>1:
                self.doc.warn("Многоколоночный текст поставлен в одну колонку.")
        page=Page(tw(attr(sz,'w'),A4[0]),tw(attr(sz,'h'),A4[1]),
                  max(0,tw(attr(mar,'left'),72)),max(0,tw(attr(mar,'right'),72)),
                  abs(tw(attr(mar,'top'),72)),abs(tw(attr(mar,'bottom'),72)))
        head,foot=tw(attr(mar,'header'),36),tw(attr(mar,'footer'),36)
        first=enabled(section,'titlePg')
        firstpage=self.doc.page+1
        self.flow.section(page,lambda f:self.header_footer(f,firstpage,first,head,foot,background),val(section,'type')=='continuous')
        self.bottom_space=0
        for i,block in enumerate(blocks):
            if i%50==0:self.doc.checkpoint()
            if block.tag=='tbl':
                self.table(self.main,block)
                continue
            if block.find('pPr/sectPr') is not None and len(block)==1:
                continue
            lines,opts=self.paragraph(self.main,block,self.flow.width)
            if opts.get('pageBreakBefore') and self.flow.used:
                self.flow.new()
            before=max(0,tw(opts.get('before'))-self.bottom_space)
            after=tw(opts.get('after'))
            segment=[]
            for line in lines:
                if line is None:
                    if segment:self.flow.lines(segment,before)
                    self.flow.new()
                    before=0
                    segment=[]
                else:segment.append(line)
            if segment:
                self.flow.lines(segment,before,after,opts.get('keepLines',False),14 if opts.get('keepNext') else 0)
            self.bottom_space=after

    def draw(self):
        root=self.doc.xml(self.main)
        body=root.find('body')
        if body is None:raise ValueError("Не найден текст документа Word.")
        bg=rgb(val(root,'background',key='color'))
        blocks=[]
        for item in child_blocks(body):
            blocks.append(item)
            section=item.find('pPr/sectPr')
            if section is not None:
                self.section(blocks,section,bg)
                blocks=[]
        if blocks or not self.doc.page:
            self.section(blocks,body.find('sectPr'),bg)
        self.doc.c.showPage()


def draw(doc):
    Word(doc).draw()

