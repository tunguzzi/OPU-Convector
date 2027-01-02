using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Linq;

internal sealed partial class WorkspaceView
{
    internal bool Acrylic, Folded;
    internal Point Pointer;
    internal int DrawerOffset;
    private bool DrawerMoving;
    private Color Background {get{return Color.FromArgb(Acrylic?226:255,Ink(Canvas));}}
    internal int ListTop {get{return State.Wide?104:170;}}
    internal int ListStep {get{return State.Wide?39:46;}}
    internal Rectangle FileRegion {get{return new Rectangle(1048,64,376,State.Wide?324:426);}}
    private readonly Dictionary<int,Bitmap> thumbs=new Dictionary<int,Bitmap>();
    private readonly Queue<int> recentThumbs=new Queue<int>();

    private void ReleaseGlass()
    {
        foreach(var bitmap in thumbs.Values)bitmap.Dispose();
        thumbs.Clear();recentThumbs.Clear();
        ForgetPrevious();
    }

    private void RememberThumbnail()
    {
        if(State.Current==null || State.Roll || Preview==null)return;
        int key=State.Current.Id;
        Bitmap old;
        if(thumbs.TryGetValue(key,out old))old.Dispose();
        else recentThumbs.Enqueue(key);
        if(recentThumbs.Count>80)
        {
            int remove=recentThumbs.Dequeue();
            thumbs[remove].Dispose();thumbs.Remove(remove);
        }
        float scale=72f/Math.Max(Preview.Width,Preview.Height);
        var b=new Bitmap(Math.Max(1,(int)(Preview.Width*scale)),Math.Max(1,(int)(Preview.Height*scale)));
        using(var gr=Graphics.FromImage(b)){
            gr.InterpolationMode=InterpolationMode.HighQualityBilinear;
            gr.DrawImage(Preview,0,0,b.Width,b.Height);
        }
        thumbs[key]=b;
    }

    private void Glint(int x,int y,int w,int h)
    {
        if(Still || MotionLevel!=0 || Pointer.X<x || Pointer.X>x+w)return;
        float center=Math.Min(x+w-9,Math.Max(x+9,Pointer.X));
        float half=Math.Min(38,Math.Min(center-x-6,x+w-6-center));
        using(var brush=new LinearGradientBrush(new PointF(center-half,y),new PointF(center+half,y),Color.Transparent,Color.White))
        {
            brush.InterpolationColors=new ColorBlend(3){
                Colors=new[]{Color.FromArgb(0,Color.White),Color.FromArgb(160,Color.White),Color.FromArgb(0,Color.White)},
                Positions=new[]{0f,.5f,1f}};
            g.FillRectangle(brush,center-half,y,half*2,1.5f);
        }
    }

    private void GlassWorkspace()
    {
        panelBounds=screen;
        float slide=Transition("drawer",Folded,240);
        DrawerOffset=(int)Math.Round(slide*78);
        DrawerMoving=slide>0 && slide<1;
        if(PanelVisible(0,0,1440,48))Top();
        else g.TranslateTransform(0,Gap);
        if(PanelVisible(14,60,84,643))PanelIn(ToolDock,0);
        if(PanelVisible(101,59,937,640))PanelIn(Artboard,25);
        if(PanelVisible(1046,60,382,642))PanelIn(FilesPane,40);
        if(PanelVisible(13,616,1414,182))
        {
            PanelIn(Tray,58);
            if(CanCancel)WorkBar();
            else if(Busy)Spinner(1100,759);
        }
        if(!Still && unchecked((uint)(clock-entered))<310)
        {
            panelBounds=screen;
            SectionLight(17,111,70,297,0);
            SectionLight(1048,64,376,546,34);
            SectionLight(16,620+DrawerOffset,1408,174-DrawerOffset,63);
        }
    }

    private void ToolDock()
    {
        string[] names=State.Wide?new[]{"ink","rotate","preset","rollcfg","split"}:
            new[]{"ink","rotate","preset","grid","book"};
        Box(18,112,68,296,0x26262f,23,0x595964);
        for(int i=0;i<names.Length;i++)
        {
            string key=names[i];
            bool enabled=!Busy && (key=="rollcfg" || key=="preset" || key=="grid" ||
                State.Current!=null && (key!="split" || State.Current.PageChoice));
            int cy=148+i*56;
            Area(key,26,cy-25,52,50,enabled);
            float hover=Light(key,enabled);
            bool active=OpenChoice==key || key=="grid" && State.Setup.On("grid") ||
                key=="rotate" && State.Angle!=0;
            float amount=Transition("dock"+key,active || (enabled && Hover==key),145);
            if(amount>0)Box(26,cy-25,52,50,Blend(Panel,Primary,amount*.86f),15,Blend(Panel,Border,amount));
            if(Hover==key)Glint(26,cy-25,52,50);
            var save=g.Save();
            g.TranslateTransform(52,cy);
            float zoom=1+.08f*hover-.09f*Transition("dockpress"+key,Held==key,80);
            g.ScaleTransform(zoom,zoom);
            int c=enabled?Text:0x858591;
            using(var pen=new Pen(Ink(c),1.85f))
            {
                pen.LineJoin=LineJoin.Round;
                switch(key)
                {
                    case "ink":
                        g.DrawEllipse(pen,-8,-13,16,16);g.DrawEllipse(pen,-14,-2,16,16);g.DrawEllipse(pen,-2,-2,16,16);break;
                    case "rotate":
                        g.RotateTransform(20*hover);
                        g.DrawArc(pen,-11,-11,22,22,42,286);
                        Line(c,2,10,-13,10,-5,2,-5);break;
                    case "preset":Line(c,2,-9,12,-9,-12,9,-12,9,12,0,6,-9,12);break;
                    case "grid":
                        for(int k=0;k<4;k++)g.DrawRectangle(pen,-12+k%2*14,-12+k/2*14,10,10);
                        break;
                    case "book":
                        Line(c,2,0,-8,-5,-11,-13,-11,-13,8,-5,8,0,11,5,8,13,8,13,-11,5,-11,0,-8,0,11);break;
                    case "rollcfg":
                        g.DrawEllipse(pen,-14,-10,11,20);g.DrawEllipse(pen,-11,-5,5,10);
                        Line(c,2,-9,-10,9,-10,13,-7,13,6,16,10,-8,10);break;
                    case "split":
                        Line(c,2,-11,-3,-11,-12,11,-12,11,-3);Line(c,2,-11,3,-11,12,11,12,11,3);
                        Line(c,2,-14,0,-8,0);Line(c,2,-3,0,3,0);Line(c,2,8,0,14,0);break;
                }
            }
            g.Restore(save);
        }
    }

    private void DropZone(int y,int h)
    {
        Area("drop",1064,y,344,h);
        float t=Transition("drop",Hover=="drop" || Dragging,130);
        int color=Blend(Quiet,Accent,t);
        Box(1064,y,344,h,Blend(Low,Primary,t*.35f),12,Blend(0x747480,Accent,t),true);
        int cy=y+h/2;
        int dy=cy-(int)(3*t+5*DragImpulse());
        Line(color,1.8f,1098,dy+5,1098,dy-9);
        Line(color,1.8f,1092,dy-3,1098,dy-9,1104,dy-3);
        Line(color,1.8f,1088,cy+4,1088,cy+10,1108,cy+10,1108,cy+4);
        Label(Dragging?"Отпустите для загрузки":"Перетащите файлы сюда",1125,cy,275,16,color);
    }

    private void FilesPane()
    {
        bool wide=State.Wide,active=State.Current!=null;
        var panel=FileRegion;
        Box(panel.X,panel.Y,panel.Width,panel.Height+DrawerOffset,Panel,18,0x565662);
        Label("Файлы",1065,86,110,20,Text,true);
        Label(State.Selection.Count>1?State.Selection.Count+" из "+State.Files.Count:State.Files.Count.ToString(),
            1174,87,80,16,Quiet);
        if(active)
        {
            Area("clear",1250,72,158,29);
            float u=Light("clear");
            Box(1250,72,158,29,Blend(0x41364f,0x6a4e8e,u),14,Blend(0x746089,0xc0adfa,u));
            Label("Очистить список",1250,86,158,13,Text,false,true);
        }
        if(!wide)DropZone(113,47);
        else if(!active)DropZone(111,245+DrawerOffset);
        if(!wide && !active)Label("PDF, изображения, Office и архивы",1060,299,352,15,Dim,false,true);
        var clip=g.Save();
        g.SetClip(new Rectangle(1056,ListTop,354,ListStep*6+DrawerOffset),CombineMode.Intersect);
        float alpha=oldRows.Count>0?Fade(rowStart,130):1;
        if(alpha>=1)oldRows.Clear();
        foreach(var old in oldRows)RowContents(old.File,old.Y-(int)(6*alpha),1-alpha,Panel,false);
        for(int i=0;i<shown.Count;i++)
        {
            int index=State.First+i;
            Row r=shown[i];
            int y=r.Y;
            float u=RowProgress(r,i);
            int visual=y+(int)Math.Round((r.From-y)*(1-u));
            string key="file"+index;
            bool selected=State.Selection.Contains(r.File.Id);
            Area(key,1061,y-ListStep/2,State.Roll?267:340,ListStep);
            float on=Transition("rowActive"+i,selected,135);
            int bg=Blend(Blend(Panel,Raised,Light(key)),Primary,on*.57f);
            if(bg!=Panel)Box(1061,visual-ListStep/2+1,340,ListStep-2,bg,10,Blend(bg,Border,on));
            RowContents(r.File,visual,r.New?u:1,bg,selected);
            if(State.Roll)
            {
                Area("qty"+index,1328,y-17,73,34);
                Box(1332,visual-14,62,28,Low,9,Blend(Edge,Accent,Light("qty"+index)));
                Label("× "+State.RollQuantity(r.File),1332,visual,62,14,White,true,true);
            }
        }
        SelectionRail();
        g.Restore(clip);
        SortMark();
        if(State.Files.Count>6)
        {
            int h=Math.Max(22,ListStep*36/State.Files.Count);
            Box(1411,ListTop+(6*ListStep-h)*State.First/(State.Files.Count-6),4,h,Dim,2);
            Area("scroll",1402,ListTop,17,ListStep*6);
        }
        if(active)
        {
            int bottom=panel.Bottom+DrawerOffset-24;
            Mini("info","Сведения",1064,bottom,167,true);
            Mini("remove","Удалить",1241,bottom,166,true);
        }
        int sy=panel.Bottom+8+DrawerOffset;
        int sh=wide?82:112;
        float hover=Light("scan",active);
        Area("scan",1048,sy,376,sh,active);
        Box(1048,sy,376,sh,Blend(Panel,Raised,hover),16,Blend(Edge,Accent,hover));
        if(active)
        {
            var f=State.Current;
            Label(f.Name,1066,sy+(wide?16:21),307,16,Text,true);
            Line(Quiet,1.8f,1393,sy+sh/2-5,1398,sy+sh/2,1393,sy+sh/2+5);
            Label("Страница "+(f.Pages[State.Page]+1)+" из "+f.TotalPages+"    ·    "+f.DisplayType,1066,sy+(wide?40:48),321,14,Quiet);
            decimal limit=State.Setup[wide?"dpiWide":"dpiDigital"];
            string value=Density;
            bool warn=!string.IsNullOrEmpty(Warning);
            if(State.Roll)
            {
                var item=ActiveTarget;
                value=item==null?null:item.Dpi>0?item.Dpi.ToString("0")+" DPI":"PDF";
                warn=item!=null && item.Dpi>0 && item.Dpi<(float)limit-.5f;
            }
            string density=value=="PDF"?"PDF   ·   Растр не найден":string.IsNullOrEmpty(value)?"Проверить макеты":value+" при норме "+limit.ToString("0")+" DPI";
            int y=sy+(wide?63:78);
            int tone=warn?0xffbe6f:value==null?Dim:0x89dfba;
            using(var brush=new SolidBrush(Ink(tone)))g.FillEllipse(brush,1069,y-4,9,9);
            Label(density,1086,y,313,14,warn?tone:Quiet);
            if(!wide)Label("Проверить макеты",1066,sy+98,315,12,Accent);
        }
        else Label("Здесь появятся данные файла",1057,sy+sh/2,358,15,Dim,false,true);
        if(wide)MarksPanel(sy+sh+8);
    }

    private void RowContents(Input f,int y,float alpha,int bg,bool active)
    {
        int c=Blend(bg,Text,alpha);
        Grip(1073,y-6,Blend(bg,Dim,alpha));
        Bitmap bitmap;
        if(thumbs.TryGetValue(f.Id,out bitmap))
        {
            float s=(State.Wide?28:34)/(float)Math.Max(bitmap.Width,bitmap.Height);
            g.DrawImage(bitmap,1106-bitmap.Width*s/2,y-bitmap.Height*s/2,bitmap.Width*s,bitmap.Height*s);
        }
        else FileIcon(1096,y-13,Blend(bg,active?Accent:Quiet,alpha),f.Type=="PDF");
        int width=State.Roll?192:260;
        Label(f.Name,1132,y-9,width,15,c,active);
        string info=f.DisplayType+"  ·  "+f.Size+"  ·  "+(f.Type=="PDF"||f.TotalPages>1?f.Pages.Length+" стр.":f.Detail);
        Label(info,1132,y+9,width,12,Blend(bg,Quiet,alpha));
    }

    private void Mini(string id,string caption,int x,int y,int w,bool enabled)
    {
        Area(id,x,y-16,w,32,enabled);
        float light=Light(id,enabled);
        Box(x,y-16,w,32,Blend(Raised,Primary,light*.55f),10,Blend(Edge,Accent,light));
        Label(caption,x,y,w,14,enabled?Text:Dim,false,true);
    }
    private void MarksPanel(int y)
    {
        var c=State.Setup;
        Box(1048,y,376,124,Panel,16,Edge);
        string[] keys={"cutset","hem","eye","tiles"};
        string[] labels={"Линия реза","Подгиб","Люверсы","На части"};
        decimal hem=c["hemL"]+c["hemT"]+c["hemR"]+c["hemB"];
        bool equal=c["hemL"]==c["hemR"] && c["hemL"]==c["hemT"] && c["hemL"]==c["hemB"];
        string[] values={State.Cut?(c["cutStyle"]==2?"По контуру":c["cutStyle"]==1?"Сплошная":"Пунктир"):c.On("marks")?"Метки":"Нет",
            hem==0?"Нет":equal?"По "+c["hemL"]+" мм":"По сторонам",c.On("eyes")?"Ø 6 мм":"Нет",
            State.Roll?"Только в «Макет»":State.Parts?"Нахлёст "+c["overlap"]+" мм":"Нет"};
        for(int i=0;i<4;i++)
        {
            int cy=y+17+30*i;
            if(i<3)
            {
                string eye="view"+keys[i];
                Area(eye,1056,cy-14,36,28);
                bool hidden=i==0?HideCut:i==1?HideHem:HideEye;
                int color=Blend(hidden?Dim:Accent,White,Light(eye));
                using(var pen=new Pen(Ink(color),1.5f)){
                    g.DrawBezier(pen,1065,cy,1070,cy-8,1077,cy-8,1083,cy);
                    g.DrawBezier(pen,1065,cy,1070,cy+8,1077,cy+8,1083,cy);
                    g.DrawEllipse(pen,1072,cy-2,4,4);
                }
                if(hidden)Line(color,2,1065,cy-7,1083,cy+7);
            }
            bool enabled=i!=3 || !State.Roll;
            Area(keys[i],1093,cy-14,317,28,enabled);
            int c1=enabled?Blend(Text,Accent,Light(keys[i])):Dim;
            Label(labels[i],1095,cy,115,14,c1);
            Label(values[i],1216,cy,172,14,Quiet);
            if(enabled)Line(c1,1.5f,1395,cy-4,1399,cy,1395,cy+4);
        }
    }
}
