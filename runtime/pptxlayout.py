"""DrawingML presentation fallback with slide masters, layouts and vector artwork."""
from dataclasses import replace
from math import cos,sin,pi
from colorsys import rgb_to_hls,hls_to_rgb
from reportlab.lib.colors import Color
from officelayout import (EMU, Font, attr, val, number, yes, rgb, clamp, fill, stroke,
                          clip, wrap, height, draw_lines, space, crop_rect, COMPLEX)

PALETTE={'dk1':0,'lt1':0xffffff,'dk2':0x203864,'lt2':0xe7e6e6,'accent1':0x4472c4,'accent2':0xed7d31,
         'accent3':0xa5a5a5,'accent4':0xffc000,'accent5':0x5b9bd5,'accent6':0x70ad47}
PRESET={'white':0xffffff,'black':0,'red':0xff0000,'blue':0x0000ff,'green':0x008000,'yellow':0xffff00,
        'gray':0x808080,'orange':0xffa500,'purple':0x800080,'pink':0xffc0cb,'cyan':0x00ffff}
BASE_MAP={'tx1':'dk1','tx2':'dk2','bg1':'lt1','bg2':'lt2'}
SIMPLE={'ellipse','roundRect','rect','line','straightConnector1','triangle','rtTriangle','diamond',
        'hexagon','chevron','rightArrow','leftArrow','downArrow','upArrow','star5','pentagon','parallelogram'}


def channels(color):
    return [(color>>s&255)/255 for s in (16,8,0)]


def emu(value,default=0):
    return number(value,default*EMU)/EMU


def get_first(nodes,path):
    for node in nodes:
        if node is not None:
            result=node.find(path)
            if result is not None:return result
    return None


def geometry(c,kind,w,h):
    p=c.beginPath()
    if kind=='ellipse':p.ellipse(0,0,w,h)
    elif kind=='roundRect':p.roundRect(0,0,w,h,min(w,h)/6)
    elif kind in ('line','straightConnector1'):
        p.moveTo(0,0);p.lineTo(w,h)
    elif kind=='rect' or kind not in SIMPLE:p.rect(0,0,w,h)
    else:
        arrow=[(0,.25),(.63,.25),(.63,0),(1,.5),(.63,1),(.63,.75),(0,.75)]
        points={
            'triangle':[(0,1),(.5,0),(1,1)],'rtTriangle':[(0,0),(0,1),(1,1)],
            'diamond':[(0,.5),(.5,0),(1,.5),(.5,1)],
            'hexagon':[(.25,0),(.75,0),(1,.5),(.75,1),(.25,1),(0,.5)],
            'chevron':[(0,0),(.68,0),(1,.5),(.68,1),(0,1),(.32,.5)],
            'rightArrow':arrow,'leftArrow':[(1-x,y) for x,y in arrow],
            'downArrow':[(y,x) for x,y in arrow],'upArrow':[(y,1-x) for x,y in arrow],
            'pentagon':[(.5,0),(1,.38),(.81,1),(.19,1),(0,.38)],
            'parallelogram':[(.2,0),(1,0),(.8,1),(0,1)]}.get(kind)
        if kind=='star5':
            points=[(.5+sin(i*pi/5)*(.5 if i%2==0 else .19),.5-cos(i*pi/5)*(.5 if i%2==0 else .19)) for i in range(10)]
        p.moveTo(points[0][0]*w,points[0][1]*h)
        for x,y in points[1:]:p.lineTo(w*x,h*y)
        p.close()
    return p


def custom(c,node,w,h):
    paths=node.findall('pathLst/path')
    path=c.beginPath()
    valid=False
    for part in paths:
        sx=w/max(1,number(part.get('w'),w*EMU))
        sy=h/max(1,number(part.get('h'),h*EMU))
        for seg in part:
            pts=[]
            for pt in seg.findall('pt'):
                if not pt.get('x','').lstrip('-').isdigit() or not pt.get('y','').lstrip('-').isdigit():
                    return None
                pts.extend([clamp(number(pt.get('x'))*sx,-1e6,1e6),clamp(number(pt.get('y'))*sy,-1e6,1e6)])
            if seg.tag=='moveTo' and len(pts)==2:
                path.moveTo(*pts);valid=True
            elif seg.tag=='lnTo' and len(pts)==2:path.lineTo(*pts)
            elif seg.tag=='cubicBezTo' and len(pts)==6:path.curveTo(*pts)
            elif seg.tag=='close':path.close()
            else:return None
    return path if valid else None


def ph_of(shape):
    return shape.find('./*/nvPr/ph') if shape is not None else None


def placeholders(root):
    by_index,by_type={},{}
    if root is not None:
        for el in root.findall('cSld/spTree/sp'):
            ph=ph_of(el)
            if ph is None:continue
            by_index[ph.get('idx','0')]=el
            by_type.setdefault(ph.get('type','obj'),el)
    return by_index,by_type


def axis(node,sub,key,default=0):
    return emu(val(node,sub,key=key),default)


def level_format(prop,key):
    box=prop.find(key)
    if box is None:return None
    fixed=val(box,'spcPts')
    return ('points',number(fixed)/100) if fixed is not None else ('ratio',number(val(box,'spcPct'))/100000)


def position(c,x,y,w,h,angle,flipx=False,flipy=False):
    c.translate(x+w/2,y+h/2)
    if angle:c.rotate(angle)
    if flipx or flipy:c.scale(-1 if flipx else 1,-1 if flipy else 1)
    c.translate(-w/2,-h/2)


class Slides:
    def __init__(self,doc):
        self.doc=doc
        self.c=doc.c
        self.main=doc.linktype('','officeDocument') or 'ppt/presentation.xml'
        self.root=doc.xml(self.main)
        self.w=axis(self.root,'sldSz','cx',720)
        self.h=axis(self.root,'sldSz','cy',540)
        self.base=self.root.find('defaultTextStyle')
        self.pal=PALETTE.copy()
        self.cmap=BASE_MAP.copy()
        self.master=None

    def color(self,parent,default=None):
        if parent is None:return default
        for item in parent:
            kind=item.tag
            code=item.get('val')
            if kind=='srgbClr':color=rgb(code)
            elif kind=='sysClr':color=rgb(item.get('lastClr'))
            elif kind=='schemeClr':color=self.pal.get(self.cmap.get(code,code))
            elif kind=='prstClr':color=PRESET.get(code)
            else:continue
            if color is None:return default
            if not len(item):return color
            col=channels(color)
            for transform in item:
                t=number(transform.get('val'))/100000
                key=transform.tag
                if key=='tint':col=[1-(1-v)*t for v in col]
                elif key=='shade':col=[v*t for v in col]
                elif key in ('lumMod','lumOff','satMod','satOff'):
                    h,l,s=rgb_to_hls(*col)
                    if key=='lumMod':l*=t
                    elif key=='lumOff':l+=t
                    elif key=='satMod':s*=t
                    elif key=='satOff':s+=t
                    col=hls_to_rgb(h,clamp(l,0,1),clamp(s,0,1))
            return sum(int(clamp(v,0,1)*255+.5)<<n for v,n in zip(col,[16,8,0]))
        return default

    def font(self,node,f):
        if node is None:return f
        sz=clamp(number(node.get('sz'),100*f.size)/100,1,700)
        color=self.color(node.find('solidFill'),f.color)
        return Font(sz,yes(node.get('b',f.bold)),yes(node.get('i',f.italic)),color,
                    node.get('u','sng' if f.underline else 'none')!='none',
                    node.get('strike','sngStrike' if f.strike else 'noStrike')!='noStrike',
                    number(node.get('baseline'))/100000*sz,self.color(node.find('highlight')),
                    node.get('cap','all' if f.caps else 'none')=='all')

    def content(self,body,styles,base,width,scale,align,no_wrap):
        lines=[]
        counts={}
        for i,p in enumerate(body.findall('p')):
            prop=p.find('pPr')
            level=int(clamp(number(attr(prop,'lvl')),0,8))
            lvl='lvl'+str(level+1)+'pPr'
            options={}
            f=base
            bullet=None
            layers=[]
            for style in styles:
                if style is None:continue
                layers.extend((style.find('defPPr'),style.find(lvl)))
            layers.append(prop)
            for pr in layers:
                if pr is None:continue
                options.update(pr.attrib)
                f=self.font(pr.find('defRPr'),f)
                for k in ('lnSpc','spcBef','spcAft'):
                    value=level_format(pr,k)
                    if value is not None:options[k]=value
                if pr.find('buNone') is not None:bullet=None
                if pr.find('buChar') is not None:bullet=val(pr,'buChar','•','char')
                if pr.find('buAutoNum') is not None:bullet='auto'
            left=emu(options.get('marL'))
            first=emu(options.get('indent'))
            if bullet=='auto':
                counts[level]=counts.get(level,0)+1
                bullet=str(counts[level])+'.'
            spans=[]
            if bullet:
                if ord(bullet[:1])>=0xe000:bullet='•'
                if first>=0:
                    left+=f.size*.82;first=-f.size*.82
                spans.extend([(bullet,f),('\t',f)])
            for r in p:
                if r.tag in ('r','fld'):
                    text=r.findtext('t') or ''
                    if r.get('type')=='slidenum':text=str(self.doc.page)
                    spans.append((text,self.font(r.find('rPr'),f)))
                elif r.tag=='br':
                    spans.append(('\n',f))
            def scaled(font):
                return replace(font,size=font.size*scale,shift=font.shift*scale)
            def gap(key):
                mode,n=options.get(key,('points',0))
                return max(0,n*scale*(f.size if mode=='ratio' else 1))
            if i and gap('spcBef')>0:
                lines.append(space(gap('spcBef')))
            lineMode,n=options.get('lnSpc',('ratio',1))
            lines+=wrap([(s,scaled(st)) for s,st in spans],width,scaled(f),options.get('algn',align),
                        first,left,emu(options.get('marR')),1.14*clamp(n,.3,5) if lineMode=='ratio' else 1.14,
                        n*scale if lineMode=='points' else None,stops=(left,) if bullet else (),no_wrap=no_wrap)
            if gap('spcAft')>0:
                lines.append(space(gap('spcAft')))
        return lines

    def textbox(self,body,parents,w,h,role=None,base=None,cell=None):
        if body is None or min(w,h)<.1:return
        if not any(t.text for t in body.iter('t')):return
        settings={}
        scale=1
        autofit=False
        for p in parents[::-1]:
            node=p.find('txBody/bodyPr')
            if node is not None:
                settings.update(node.attrib)
                if node.find('normAutofit') is not None:
                    scale=clamp(number(val(node,'normAutofit',key='fontScale'),100000)/100000,.1,1)
                    autofit=True
                if node.find('noAutofit') is not None:autofit=False
        if cell is not None:
            settings.update(cell.attrib)
        ins='mar' if cell is not None else ''
        l,t,r,b=[emu(settings.get(ins+side.upper() if ins else side+'Ins'),default)
                 for side,default in zip('ltrb',(7.2,3.6,7.2,3.6))]
        left,top=clamp(l,0,w/3),clamp(t,0,h/3)
        width=max(1,w-left-max(0,r));ht=max(1,h-top-max(0,b))
        roleKey='titleStyle' if role in ('title','ctrTitle') else 'bodyStyle' if role in ('body','obj','subTitle') else 'otherStyle'
        theme=self.master.find('txStyles/'+roleKey) if self.master is not None else None
        styles=[] if cell is not None else [self.base,theme]
        for parent in parents[::-1]:
            styles.append(parent.find('txBody/lstStyle'))
        owner=parents[0]
        anchor=settings.get('anchor','t')
        auto_shape=owner.find('spPr/prstGeom') is not None and not role and owner.find('nvSpPr/cNvSpPr') is not None
        align='ctr' if auto_shape and not yes(val(owner,'nvSpPr/cNvSpPr',key='txBox')) else 'l'
        if base is None:
            clr=self.color(owner.find('style/fontRef'),self.pal.get(self.cmap.get('tx1','dk1'),0))
            base=Font(size=32 if roleKey=='titleStyle' else 18,color=clr)
        rotated=settings.get('vert') in ('vert','vert270')
        c=self.c
        c.saveState()
        try:
            if rotated:
                c.translate(w/2,h/2)
                c.rotate(90 if settings.get('vert')=='vert' else -90)
                c.translate(-h/2,-w/2)
                width,ht=ht,width
            if settings.get('rot'):
                c.translate(w/2,h/2);c.rotate(number(settings['rot'])/60000);c.translate(-w/2,-h/2)
            nowrap=settings.get('wrap')=='none'
            lines=self.content(body,styles,base,width,scale,align,nowrap)
            if autofit and height(lines)>ht+.2:
                for _ in range(3):
                    scale=max(.3,scale*max(.6,(ht/height(lines))**.65))
                    lines=self.content(body,styles,base,width,scale,align,nowrap)
                    if height(lines)<=ht+.2:break
            if height(lines)>ht+2 and cell is not None:
                self.doc.warn("Текст не помещается в одну из ячеек презентации.")
            y=top+(ht-height(lines))*(.5 if anchor=='ctr' else 1 if anchor=='b' else 0)
            draw_lines(c,lines,left,y)
        finally:c.restoreState()

    def photo(self,part,node,w,h):
        blip=node.find('blip')
        pic=self.doc.picture(self.doc.linked(part,attr(blip,'embed')))
        if pic:replace(pic.sized(w,h),crop=crop_rect(node.find('srcRect'))).draw(self.c,0,0)

    def paint(self,part,props,path,w,h,default=None):
        c=self.c
        if props is not None:
            if props.find('noFill') is not None:return
            image=props.find('blipFill')
            if image is not None:
                c.saveState()
                c.clipPath(path,stroke=0,fill=0)
                self.photo(part,image,w,h)
                c.restoreState()
                return
            grad=props.find('gradFill')
            if grad is not None:
                colors={}
                for gs in grad.findall('gsLst/gs')[:100]:
                    key=clamp(number(gs.get('pos'))/100000,0,1)
                    colors[key]=Color(*channels(self.color(gs,default or 0)))
                if len(colors)>1 and w>0 and h>0:
                    a=number(val(grad,'lin',key='ang'))*pi/(180*60000)
                    span=(abs(cos(a))*w+abs(sin(a))*h)/2
                    dx,dy=span*cos(a),span*sin(a)
                    c.saveState()
                    c.clipPath(path,stroke=0,fill=0)
                    c.linearGradient(w/2-dx,h/2-dy,w/2+dx,h/2+dy,[colors[k] for k in sorted(colors)],sorted(colors),extend=True)
                    c.restoreState()
                    return
            solid=props.find('solidFill')
            default=self.color(solid,default)
            if solid is not None:
                opacity=clamp(number(val(solid,'.//alpha'),100000)/100000,0,1)
                if opacity<1:c.setFillAlpha(opacity)
            if props.find('pattFill') is not None:
                default=self.color(props.find('pattFill/fgClr'),default)
        if default is not None:
            fill(c,default)
            c.drawPath(path,stroke=0,fill=1)


    def table(self,part,tbl,w,h):
        c=self.c
        cols=[emu(col.get('w')) for col in tbl.findall('tblGrid/gridCol')]
        rows=tbl.findall('tr')
        heights=[emu(row.get('h')) for row in rows]
        if not cols or not rows or len(cols)>512 or min(cols)<=0 or min(heights)<=0:
            self.doc.warn(COMPLEX)
            return
        xs=[0];ys=[0]
        for cw in cols:xs.append(xs[-1]+cw)
        for rh in heights:ys.append(ys[-1]+rh)
        props=tbl.find('tblPr')
        header=yes(attr(props,'firstRow'))
        bands=yes(attr(props,'bandRow'))
        themed=props is not None and props.find('tableStyleId') is not None
        for i,row in enumerate(rows):
            self.doc.checkpoint()
            for j,cell in enumerate(row.findall('tc')):
                if j>=len(cols) or yes(cell.get('hMerge')) or yes(cell.get('vMerge')):continue
                dx=int(clamp(number(cell.get('gridSpan'),1),1,len(cols)-j))
                dy=int(clamp(number(cell.get('rowSpan'),1),1,len(rows)-i))
                cw=xs[j+dx]-xs[j];ch=ys[i+dy]-ys[i]
                first=themed and header and i==0
                bg=self.pal['accent1'] if first else (0xe6edf5 if bands and i%2 else 0xffffff) if themed else None
                color=0xffffff if first else 0
                tc=cell.find('tcPr')
                c.saveState()
                c.translate(xs[j],ys[i])
                self.paint(part,tc,geometry(c,'rect',cw,ch),cw,ch,bg)
                c.setFillAlpha(1)
                for side,coords in [('L',(0,0,0,ch)),('R',(cw,0,cw,ch)),('T',(0,0,cw,0)),('B',(0,ch,cw,ch))]:
                    ln=tc.find('ln'+side) if tc is not None else None
                    if ln is not None and ln.find('noFill') is not None:continue
                    ink=self.color(ln.find('solidFill'),0xb7c2d0) if ln is not None else 0xffffff if themed else 0xb7c2d0
                    stroke(c,ink,emu(attr(ln,'w'),.8));c.line(*coords)
                clip(c,0,0,cw,ch)
                self.textbox(cell.find('txBody'),[cell],cw,ch,base=Font(18,first,color=color),cell=tc)
                c.restoreState()

    def shape(self,part,node,inherit,depth=0):
        c=self.c
        if depth>40:return
        if node.tag=='AlternateContent':
            fallback=node.find('Fallback')
            if fallback is not None:
                for s in fallback:self.shape(part,s,inherit,depth+1)
            else:self.doc.warn(COMPLEX)
            return
        if node.tag not in ('sp','cxnSp','graphicFrame','pic','grpSp'):
            if node.tag in ('oleObj','contentPart'):self.doc.warn(COMPLEX)
            return
        if yes(val(node,'./*/cNvPr',key='hidden')):return
        ph=ph_of(node)
        if ph is not None and not inherit:return
        parents=[node]
        role=None
        if ph is not None:
            idx=ph.get('idx','0')
            role=ph.get('type','obj')
            layout=self.byidx.get(idx)
            if layout is not None:
                parents.append(layout)
                if role=='obj':role=attr(ph_of(layout),'type','obj')
            normalized='title' if role=='ctrTitle' else 'body' if role in ('obj','subTitle','pic','tbl','chart') else role
            parent=self.bytype.get(normalized)
            if parent is not None:parents.append(parent)
        group=node.tag=='grpSp'
        props='grpSpPr' if group else 'spPr'
        tr=get_first(parents,props+'/xfrm')
        if tr is None:tr=node.find('xfrm')
        if tr is None and not group:
            self.doc.warn("Не удалось определить положение некоторых объектов слайда.")
            return
        x,y=axis(tr,'off','x'),axis(tr,'off','y')
        w,h=axis(tr,'ext','cx'),axis(tr,'ext','cy')
        angle=number(attr(tr,'rot'))/60000
        flipx,flipy=yes(attr(tr,'flipH')),yes(attr(tr,'flipV'))
        c.saveState()
        try:
            position(c,x,y,w,h,angle,flipx,flipy)
            if group:
                sw,sh=axis(tr,'chExt','cx'),axis(tr,'chExt','cy')
                if sw>0 and sh>0:
                    c.scale(clamp(w/sw,.00001,10000),clamp(h/sh,.00001,10000))
                c.translate(-axis(tr,'chOff','x'),-axis(tr,'chOff','y'))
                for sub in node:self.shape(part,sub,inherit,depth+1)
                return
            if node.tag=='graphicFrame':
                table=node.find('graphic/graphicData/tbl')
                if table is not None:self.table(part,table,w,h)
                else:self.doc.warn(COMPLEX)
                return
            spec=node.find('spPr')
            kind=val(node,'spPr/prstGeom','line' if node.tag=='cxnSp' else 'rect','prst')
            path=None
            shape=node.find('spPr/custGeom')
            if shape is not None:
                path=custom(c,shape,w,h)
                if not path:self.doc.warn(COMPLEX)
            if not path:
                if kind not in SIMPLE:self.doc.warn("Сложные фигуры слайдов показаны упрощённо.")
                path=geometry(c,kind,w,h)
            if node.tag=='pic':
                img=node.find('blipFill')
                if img is not None:
                    c.saveState()
                    c.clipPath(path,stroke=0,fill=0)
                    self.photo(part,img,w,h)
                    c.restoreState()
            elif kind not in ('line','straightConnector1'):
                ref=node.find('style/fillRef')
                default=self.color(ref) if number(attr(ref,'idx'))>0 else None
                c.saveState()
                self.paint(part,spec,path,w,h,default)
                c.restoreState()
            ln=node.find('spPr/ln')
            ref=node.find('style/lnRef')
            border=self.color(ref) if number(attr(ref,'idx'))>0 else None
            if ln is not None:
                border=None if ln.find('noFill') is not None else self.color(ln.find('solidFill'),border)
            if border is not None:
                c.saveState()
                stroke(c,border,clamp(emu(attr(ln,'w'),1),.01,400))
                dash=val(ln,'prstDash','solid')
                if dash!='solid':c.setDash([1 if 'dot' in dash.lower() else 5,3])
                c.drawPath(path,stroke=1,fill=0)
                c.restoreState()
            if flipx or flipy:position(c,0,0,w,h,0,flipx,flipy)
            self.textbox(node.find('txBody'),parents,w,h,role)
        finally:c.restoreState()

    def slide(self,part):
        doc=self.doc
        page=doc.xml(part)
        layoutpart=doc.linktype(part,'slideLayout')
        masterpart=doc.linktype(layoutpart,'slideMaster') if layoutpart else None
        theme=doc.linktype(masterpart,'theme') if masterpart else None
        layout=doc.xml(layoutpart,False,True)
        self.master=doc.xml(masterpart,False,True)
        colors=doc.xml(theme,False,True)
        self.byidx,_=placeholders(layout)
        _,self.bytype=placeholders(self.master)
        self.pal=PALETTE.copy()
        self.cmap=BASE_MAP.copy()
        if colors is not None:
            scheme=colors.find('themeElements/clrScheme')
            if scheme is not None:
                for item in scheme:self.pal[item.tag]=self.color(item,self.pal.get(item.tag,0))
        deck=[(masterpart,self.master),(layoutpart,layout),(part,page)]
        for _,slide in deck:
            if slide is None:continue
            for key in ('clrMap','clrMapOvr/overrideClrMapping'):
                mapping=slide.find(key)
                if mapping is not None:self.cmap.update(mapping.attrib)
        doc.start(self.w,self.h)
        for path,slide in reversed(deck):
            if slide is None:continue
            bg=slide.find('cSld/bg')
            if bg is None:continue
            self.c.saveState()
            self.paint(path,bg.find('bgPr'),geometry(self.c,'rect',self.w,self.h),
                       self.w,self.h,self.color(bg.find('bgRef'),0xffffff))
            self.c.restoreState()
            break
        for path,slide in deck:
            if slide is None:continue
            if slide is self.master and (not yes(page.get('showMasterSp','1')) or not yes(attr(layout,'showMasterSp','1'))):
                continue
            tree=slide.find('cSld/spTree')
            if tree is None:continue
            for k,shape in enumerate(tree):
                if k%32==0:doc.checkpoint()
                self.shape(path,shape,slide is page)
        self.c.showPage()

    def draw(self):
        for slide in self.root.findall('sldIdLst/sldId'):
            part=self.doc.linked(self.main,slide.get('relid'))
            if not part:raise ValueError("В презентации отсутствует слайд.")
            self.slide(part)


def draw(doc):
    Slides(doc).draw()

