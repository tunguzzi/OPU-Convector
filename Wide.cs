using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Linq;
using System.Collections.Generic;
using System.Globalization;
using System.Windows.Forms;

internal sealed class Target
{
    internal string Key;
    internal float X,Y,W,H,BaseX,BaseY,OverlapX,OverlapY;
    internal RectangleF Bounds;
    internal Target(string data)
    {
        var parts=data.Split(new[]{','},StringSplitOptions.None);
        Key=parts[0];
        var values=parts.Skip(1).Select(value=>float.Parse(value,CultureInfo.InvariantCulture)).ToArray();
        X=values[0]; Y=values[1]; W=values[2]; H=values[3];
        if(Key=="t" && values.Length>=6){OverlapX=values[4];OverlapY=values[5];}
        BaseX=W==0?values[4]:X;
        BaseY=W==0?values[5]:Y;
    }
    internal void ShadeOverlap(Graphics g,float left,float top,float scale)
    {
        if(OverlapX<=0 && OverlapY<=0)return;
        float w=W*scale,h=H*scale;
        float dx=OverlapX>0?Math.Min(w,Math.Max(2,OverlapX*scale)):0;
        float dy=OverlapY>0?Math.Min(h,Math.Max(2,OverlapY*scale)):0;
        using(var fill=new SolidBrush(Color.FromArgb(153,255,194,61)))
        {
            if(dx>0)g.FillRectangle(fill,left+w-dx,top,dx,h);
            if(dy>0)g.FillRectangle(fill,left,top+h-dy,w-dx,dy);
        }
    }
    internal string Coords(float dx,float dy)
    {
        return string.Format(CultureInfo.InvariantCulture,"{0:0.###}:{1:0.###}",Math.Max(0,BaseX+dx),Math.Max(0,BaseY+dy));
    }
}

internal sealed partial class WorkspaceView
{
    internal List<Target> Targets=new List<Target>();
    internal Target HeldObject;
    internal PointF Shift,Pan;
    internal float PaperWidth,PaperHeight,PixelsPerMM,Zoom=1,DesiredZoom=1;
    internal string Density,Warning,EyeCounts;
    internal int MovingRow=-1,Destination=-1;
    internal string SelectedObject="";
    internal static readonly Rectangle Board=new Rectangle(337,189,710,440);
    internal Rectangle Viewport {get{return State.Wide?Board:new Rectangle(969,172,444,380);}}
    private PointF anchor;
    internal void FocusZoom(float factor,PointF focus)
    {
        anchor=focus;
        DesiredZoom=Math.Max(.5f,Math.Min(12f,DesiredZoom*factor));
    }
    private void TickZoom()
    {
        float old=Zoom;
        float diff=DesiredZoom-Zoom;
        if(!Still && Math.Abs(diff)>.002f) { Zoom+=diff*FluidStep(36); Wake(); }
        else Zoom=DesiredZoom;
        if(Zoom!=old) Pan=new PointF(anchor.X+(Pan.X-anchor.X)*Zoom/old,anchor.Y+(Pan.Y-anchor.Y)*Zoom/old);
    }
    private List<Target> lastTargets;
    private readonly Dictionary<string,Target> rollItems=new Dictionary<string,Target>();
    internal Target ActiveTarget {get{
        string key=State.Current==null?"":"p"+State.Current.Id+"_"+State.Current.Pages[State.Page];
        if(!State.Roll || Targets.Count==0)return null;
        if(lastTargets!=Targets)
        {
            rollItems.Clear();
            foreach(var item in Targets)rollItems[item.Key]=item;
            lastTargets=Targets;
        }
        Target result;
        if(SelectedObject!=null && (SelectedObject==key || SelectedObject.StartsWith(key+"_",StringComparison.Ordinal))
            && rollItems.TryGetValue(SelectedObject,out result))return result;
        rollItems.TryGetValue(key,out result);
        return result;
    }}
    internal bool Interactive {get {return Preview!=null && State.Wide && PreviewMessage==null;}}
    internal Target At(Point pos)
    {
        if (!Interactive || !Board.Contains(pos)) return null;
        for(int i=Targets.Count-1;i>=0;i--)
        {
            var t=Targets[i];
            if(t.Bounds.Contains(pos) && (t.Key[0]=='g' || t.Key[0]=='p'))return t;
        }
        return null;
    }
    internal void Center()
    {
        ClearTile();
        DesiredZoom=Zoom=1;
        Pan=PointF.Empty;
    }
    private void Grip(int x,int y,int color)
    {
        for(int i=0;i<3;i++)
            for(int j=0;j<2;j++) Box(x+j*5,y+i*5,2.4f,2.4f,color,1.2f);
    }
    private void WideList()
    {
        Box(16,119,294,591,Panel,13,Edge);
        Label("Файлы",32,150,180,19,Text,true);
        Label(State.Roll?"Копии":"Размер",225,150,77,15,Quiet);
        Box(27,176,272,348,Low,8,Edge);
        if(State.Files.Count==0)
            Label("Перетащите макеты",29,335,266,16,Dim,false,true);
        for(int row=0;row<shown.Count;row++)
        {
            int index=State.First+row;
            var item=shown[row];
            var f=item.File;
            float u=RowProgress(item,row);
            int y=item.Y+(int)Math.Round((item.From-item.Y)*(1-u));
            string key="file"+index;
            bool active=State.Selection.Contains(f.Id);
            Area(key,29,item.Y-27,State.Roll?185:259,55);
            float strength=Transition("wsel"+row,active,130);
            int bg=Blend(Blend(Low,Raised,Transition("wover"+row,Hover==key)*.6f),Primary,strength*.58f);
            Box(29,y-27,259,54,bg,7,Blend(bg,Border,strength));
            float opacity=item.New?u:1;
            int subtle=Blend(bg,active?Accent:Dim,opacity);
            Grip(39,y-6,subtle);
            Label(f.Name,56,y-9,155,15,Blend(bg,Text,opacity),active);
            if(State.Roll)QuantityBadge(index,f,item.Y,bg);
            else Label(f.Size,208,y-9,80,14,Blend(bg,Quiet,opacity));
            Label(f.DisplayType+"    ·    "+(f.TotalPages>1 ? f.Pages.Length+" стр." : f.Detail),56,y+11,State.Roll?156:220,13,subtle);
        }
        SelectionRail();
        if (State.Files.Count>6)
        {
            int h=Math.Max(22,338*6/State.Files.Count);
            Box(291,180+(338-h)*State.First/(State.Files.Count-6),4,h,Dim,2);
            Area("scroll",289,177,12,345);
        }
        bool activeFile=State.Current!=null;
        Button("info","Сведения",28,538,135,false,activeFile);
        Button("remove","Удалить",172,538,126,false,activeFile);
        Button("split",State.Current!=null && State.Current.Type=="TIFF"?"Страницы TIFF":"Страницы PDF",28,592,270,false,activeFile && State.Current.PageChoice);
        Button("reset","Сбросить настройки",28,648,270);
    }
    private void SideChoice(string id,string label,string value,int y,bool enabled=true)
    {
        Label(label,1092,y,140,15,Quiet);
        Area(id,1221,y-18,187,36,enabled);
        float u=Transition("choice"+id,OpenChoice==id,120);
        Box(1221,y-18,187,36,enabled?Low:Panel,7,Blend(Edge,Accent,Math.Max(u,Light(id,enabled))));
        Label(value,1229,y,155,15,enabled?Text:Dim);
        int n=(int)Math.Round(3-6*u);
        Line(enabled?Quiet:Dim,1.5f,1383,y-n,1389,y+n,1395,y-n);
    }
    private void Sidebar()
    {
        Box(1074,119,350,591,Panel,13,Edge);
        Label("Параметры макета",1091,150,304,19,Text,true);
        SizeSidebar();
    }
    private void BoardImage()
    {
        if (Preview==null)
        {
            if(State.Current==null){EmptyCards(Viewport);return;}
            if(PreviewMessage=="Подготовка…") Spinner(693,365);
            using(var font=new Font(Typeface,17,FontStyle.Regular,GraphicsUnit.Pixel))
            using(var brush=new SolidBrush(Ink(Dim)))
            using(var fmt=new StringFormat{Alignment=StringAlignment.Center,LineAlignment=StringAlignment.Center})
                g.DrawString(PreviewMessage??"Выберите файл",font,brush,new RectangleF(395,380,595,112),fmt);
            return;
        }
        DrawProof(BoardArt);
        if(State.Roll)
        {
            var active=ActiveTarget;
            var save=g.Save();
            g.SetClip(Board,CombineMode.Intersect);
            if(active!=null && active.Key==SelectedObject && active!=HeldObject)
                RollHighlight(active.Bounds,false);
            if(HeldObject!=null)RollHighlight(HeldObject.Bounds,true);
            MoveReadout();
            g.Restore(save);
        }
        if(PreviewMessage=="Подготовка…") Spinner(1021,214);
    }
    private void BoardArt()
    {
        PixelsPerMM=Math.Min((Board.Width-36)/PaperWidth,(Board.Height-36)/PaperHeight)*Zoom;
        float w=PaperWidth*PixelsPerMM,h=PaperHeight*PixelsPerMM;
        float x=Board.Left+(Board.Width-w)/2+Pan.X, y=Board.Top+(Board.Height-h)/2+Pan.Y;
        g.DrawImage(Preview,x,y,w,h);
        DrawTile(x,y,w,h);
        if(State.Roll)
        {
            DarkenMargins(g,x,y,PixelsPerMM,PaperHeight,State.Setup);
            using(var ruler=new Pen(Ink(Dim),1))
                for(int k=0;k<=20;k++) g.DrawLine(ruler,x+w*k/20,y-3,x+w*k/20,y-(k%5==0?12:7));
        }
        foreach(var target in Targets)
        {
            float left=x+target.X*PixelsPerMM,top=y+target.Y*PixelsPerMM;
            bool moving=target==HeldObject;
            if(moving){left+=Shift.X;top+=Shift.Y;}
            if(target.Key=="h")
            {
                if(!HideHem)
                {
                    using(var edge=new Pen(Color.FromArgb(170,0,0,0),2.3f))
                    using(var guide=new Pen(Color.White,1.3f))
                    {
                        guide.DashPattern=new float[]{4,4};
                        g.DrawRectangle(edge,left,top,target.W*PixelsPerMM,target.H*PixelsPerMM);
                        g.DrawRectangle(guide,left,top,target.W*PixelsPerMM,target.H*PixelsPerMM);
                    }
                }
                continue;
            }
            if(target.Key.StartsWith("g"))
            {
                float radius=Math.Max(5,(float)State.Setup["diameter"]*PixelsPerMM/2);
                target.Bounds=new RectangleF(left-radius-3,top-radius-3,2*radius+6,2*radius+6);
                if(!moving && !target.Bounds.IntersectsWith(Board))continue;
                using(var pen=new Pen(moving?Ink(Accent):Color.White,2))
                {
                    g.DrawEllipse(Pens.Black,left-radius-1,top-radius-1,2*radius+2,2*radius+2);
                    g.DrawEllipse(pen,left-radius,top-radius,2*radius,2*radius);
                }
            }
            else
            {
                var rect=new RectangleF(left,top,target.W*PixelsPerMM,target.H*PixelsPerMM);
                target.Bounds=rect;
                if(!moving && !rect.IntersectsWith(Board))continue;
                if(moving)
                {
                    var src=new RectangleF(target.X/PaperWidth*Preview.Width,target.Y/PaperHeight*Preview.Height,
                        target.W/PaperWidth*Preview.Width,target.H/PaperHeight*Preview.Height);
                    g.DrawImage(Preview,rect,src,GraphicsUnit.Pixel);
                }
                bool tile=target.Key=="t";
                if(tile) target.ShadeOverlap(g,left,top,PixelsPerMM);
                bool selected=moving || target.Key==SelectedObject;
                using(var pen=new Pen(Ink(tile?0xff8787:selected?0xff5055:0x88868a),selected?2:1))
                {
                    if(tile) pen.DashStyle=DashStyle.Dash;
                    g.DrawRectangle(pen,left,top,rect.Width,rect.Height);
                }
                if(State.Roll)RollProblem(rect,x);
            }
        }
    }
    private void WideBoard()
    {
        Box(322,119,740,591,Panel,13,Edge);
        RollTabs();
        if(!State.Roll && (Editing!=null || State.Paper!=0) && !Original.IsEmpty)
        {
            Label(string.Format("Файл   {0:0.##} × {1:0.##} мм",Original.Width,Original.Height),608,143,225,13,Quiet,false,true);
            Label("Итог   "+(Dimensions??"—"),608,165,225,14,Text,false,true);
        }
        else if(State.Roll)
        {
            Label("Рабочая ширина  "+State.Usable.ToString("0.#")+" мм",608,143,225,14,Text,true,true);
            Label(Dimensions??"",608,165,225,13,Quiet,false,true);
        }
        else Label(Dimensions??"",608,154,220,15,Quiet,false,true);
        Button("minus","−",840,132,45);
        Button("center",Math.Round(DesiredZoom*100)+"%",891,132,99);
        Button("plus","+",996,132,50);
        Box(336,188,712,442,Low,9,Edge);
        BoardImage();
        bool active=State.Current!=null;
        if(!State.Roll)
        {
            Button("prev","‹",338,648,45,false,active && State.Page>0);
            Label(active?(State.Current.Pages[State.Page]+1)+" / "+State.Current.TotalPages:"—",384,670,96,16,Quiet,false,true);
            Button("next","›",481,648,45,false,active && State.Page+1<State.Current.Pages.Length);
            Button("rotate","Поворот  "+State.Angle+"°",537,648,171,false,active);
            Button("deletePage","Убрать стр.",719,648,138,false,active && State.Current.Pages.Length>1);
            Button("dpi",Density??"DPI",867,648,177);
        }
        else
        {
            Button("auto","Авто",337,648,104);
            var target=ActiveTarget;
            string[] ids=target==null?new string[0]:target.Key.Split('_');
            string serial=ids.Length>2?(int.Parse(ids[2])+1).ToString():"1";
            string title=target==null?"Координаты на рулоне":string.Format("Копия {0}    ·    X   {1:0.##} мм    Y   {2:0.##} мм",serial,target.X,target.Y);
            Button("coords",title,452,648,465,false,target!=null && (decimal)target.W<=State.Usable);
            Button("dpi","DPI",929,648,116);
        }
    }
    private void WideFooter()
    {
        bool active=State.Current!=null;
        Box(16,722,1408,72,Panel,13,Edge);
        Button("rollcfg","Рулон   "+State.Setup["rollW"]+" мм",32,736,219);
        if(State.Roll)
        {
            if(active && Preview!=null && PreviewMessage==null)
                Label(string.Format("Расход   {0:0.###} м   ·   {1:0.##} м²",PaperHeight/1000,PaperHeight*PaperWidth/1e6),267,758,329,16,Quiet);
        }
        else if(State.Multi) ToggleAtFooter();
        else if(State.Separate) Label("Части в отдельных PDF",271,758,317,15,Quiet);
        else if(State.Mixed) Label("Разные форматы   ·   "+State.OutputCount+" файлов",271,758,317,15,Quiet);
        int age=unchecked(clock-statusTime);
        string statusLine=age<4200 || Busy?Status:"";

        string message=!string.IsNullOrEmpty(statusLine)?statusLine:Warning;
        if(string.IsNullOrEmpty(message) && !State.Roll && State.Setup.On("eyes") && !HideEye)
            message="Всего "+Targets.Count(a=>a.Key.StartsWith("g"))+"   ·   "+EyeCounts;
        float amount=1;
        if(!Busy && !Still && !string.IsNullOrEmpty(statusLine))
        {
            amount=Math.Min(Fade(statusTime,170),Math.Max(0,(4200-age)/200f));
            if(age>=4000)Wake(30);
        }
        Label(message??"",601,758+(int)(5*(1-amount)),490,15,Blend(Panel,Accent,amount));
        if (!string.IsNullOrEmpty(Warning)) Area("warning",599,737,490,42);
        Button("save",Busy?"Обработка…":State.Roll?"Сохранить рулон в PDF":State.Separate?"Сохранить в папку":State.Mixed?"Сохранить все":"Сохранить "+State.OutputFormat,1101,736,303,true,active && !Busy);
    }
    private void ToggleAtFooter()
    {
        Area("merge",272,734,316,47);
        float u=Transition("merge",State.Merge,150);
        Box(275,745,48,25,Blend(Edge,Primary,u),12,Blend(Edge,Accent,Light("merge")));
        ToggleThumb(278,748,19,23,u);
        Label("Объединить в один файл",333,758,259,16);
    }
    private void SortMark()
    {
        if(MovingRow<0 || Destination<0) return;
        Rectangle r;
        if(!Areas.TryGetValue("file"+Destination,out r)) return;
        int line=Destination>MovingRow?r.Bottom:r.Top;
        Line(Accent,3,r.Left,line,r.Right,line);
    }
}

// The fitted image stays interactive while the worker decodes the visible crop.
internal sealed partial class WorkspaceView
{
    internal Image Tile;
    internal RectangleF TileFraction;

    internal void ClearTile()
    {
        proofDirty=true;
        if(Tile!=null) Tile.Dispose();
        Tile=null;
    }

    private void DrawTile(float x,float y,float width,float height)
    {
        if(Tile==null || DesiredZoom<1.35f) return;
        var r=TileFraction;
        g.DrawImage(Tile,x+width*r.Left,y+height*r.Top,width*r.Width,height*r.Height);
    }

    internal RectangleF VisibleFraction(out Size pixels)
    {
        var board=Viewport;
        float screenW=State.Wide?PaperWidth:Preview.Width, screenH=State.Wide?PaperHeight:Preview.Height;
        float ratio=State.Wide
            ? Math.Min((board.Width-36)/screenW,(board.Height-36)/screenH)
            : Math.Min(420f/screenW,368f/screenH);
        screenW*=ratio*Zoom; screenH*=ratio*Zoom;
        var bounds=new RectangleF((board.Width-screenW)/2+Pan.X,(board.Height-screenH)/2+Pan.Y,screenW,screenH);
        var visible=RectangleF.Intersect(bounds,new RectangleF(-24,-24,board.Width+48,board.Height+48));
        float pixelRatio=Math.Min(2.2f, Math.Max(1.35f,Scale*1.35f));
        pixels=new Size(Math.Max(1,(int)Math.Ceiling(visible.Width*pixelRatio)),
                        Math.Max(1,(int)Math.Ceiling(visible.Height*pixelRatio)));
        if(visible.Width<1 || visible.Height<1) return RectangleF.Empty;
        return new RectangleF((visible.Left-bounds.Left)/screenW,(visible.Top-bounds.Top)/screenH,
                              visible.Width/screenW,visible.Height/screenH);
    }
}

internal sealed partial class MainWindow
{
    private readonly Timer tileTimer=new Timer { Interval=165 };
    private int tileRevision;
    private bool tileLoading;

    private void CancelTile()
    {
        tileRevision++;
        tileTimer.Stop();
        ui.ClearTile();
    }

    private void RequestTile()
    {
        tileRevision++;
        tileTimer.Stop();
        if(ui.DesiredZoom>=1.35f && !closing) tileTimer.Start();
        else ui.ClearTile();
    }

    private async void LoadTile()
    {
        if(closing || ui.Preview==null || ui.PreviewMessage!=null || State.Current==null || ui.DesiredZoom<1.35f) return;
        if(panning || tileLoading || Math.Abs(ui.DesiredZoom-ui.Zoom)>.003f) {tileTimer.Start();return;}
        Size pixels;
        var rect=ui.VisibleFraction(out pixels);
        if(rect.IsEmpty) return;
        var token=tileRevision;
        string crop=string.Format(CultureInfo.InvariantCulture,";viewTile={0:R}:{1:R}:{2:R}:{3:R}:{4}:{5}",
                                   rect.X,rect.Y,rect.Width,rect.Height,pixels.Width,pixels.Height);
        string visibility=State.Wide?(ui.HideCut?";hideCut=1":"")+(ui.HideEye?";hideEye=1":""):"";
        var sources=State.Roll ? State.Sources() : new[]{State.Current.Serialize(State.Page)};
        var request=new[]{"preview",State.Options+visibility+crop}.Concat(sources).ToArray();
        tileLoading=true;
        try
        {
            var bitmap=await System.Threading.Tasks.Task.Run(()=>{
                var result=previewProcessor.Request(request);
                using(var data=new System.IO.MemoryStream(Convert.FromBase64String(result[0])))
                using(var img=Image.FromStream(data)) return new Bitmap(img);
            });
            if(token!=tileRevision || closing || ui.DesiredZoom<1.35f) { bitmap.Dispose(); return; }
            ui.ClearTile();
            ui.Tile=bitmap;
            ui.TileFraction=rect;
            Invalidate();
        }
        catch(Exception)
        {
            if(!closing && token==tileRevision && ui.DesiredZoom>=1.35f)
            {
                ui.Status="Доступен только уменьшенный предпросмотр";
                Invalidate();
            }
        }
        finally { tileLoading=false; }
    }
}
