using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Text;
using System.Linq;
using System.Reflection;

internal sealed partial class WorkspaceView
{
    internal const int Width = 1440, Height = 810;
    internal const int Canvas = 0x2d2c2b, Panel = 0x353435, Raised = 0x414042;
    internal const int Text = 0xf6f5f4, Quiet = 0xc8c6cc, Dim = 0xa6a4aa;
    internal const int Edge = 0x504f52, Low = 0x29282a;
    internal int Primary { get { return State.Wide ? 0x890000 : 0x584493; } }
    internal int Accent { get { return State.Wide ? 0xffaaa8 : 0xc3b3ff; } }
    private int Border { get { return State.Wide ? 0xc45255 : 0x927cdb; } }
    internal const int White = 0xffffff;
    internal static readonly string Typeface = Environment.OSVersion.Platform == PlatformID.Unix ? "DejaVu Sans" : "Segoe UI";
    internal static Color Ink(int rgb) { return Color.FromArgb(255, Color.FromArgb(rgb)); }
    internal readonly Dictionary<string, Rectangle> Areas = new Dictionary<string, Rectangle>();
    internal Job State = new Job();
    internal bool Dragging, Busy, CanUndo, Full;
    internal bool CanCancel,Stopping;
    internal string WorkTitle,WorkDetail;
    internal float Fraction;
    internal string Hover, Held, OpenChoice, PreviewMessage, Dimensions;
    private string status;
    private int statusTime, previewTime, clock, last;
    internal string Status
    {
        get { return status; }
        set { status=value; statusTime=Environment.TickCount; }
    }
    internal int StatusDelay {get{return string.IsNullOrEmpty(Status)||Busy ? 0 : (State.Wide?(Still?4200:4000):(Still?3900:3670))-unchecked(clock-statusTime);}}
    internal void NewPreview()
    {
        proofDirty=true;
        previewIncoming=lastPreviewKey!=SourceKey;
        int file=State.Current==null?0:State.Current.Id;
        pageDirection=previewFile==file?Math.Sign(State.Page-previewPage):0;
        previewFile=file;
        previewPage=State.Page;
        lastPreviewKey=SourceKey;
        previewTime=Environment.TickCount;
    }
    private readonly Dictionary<string,float> levels=new Dictionary<string,float>();
    private readonly Dictionary<string,int> advancing=new Dictionary<string,int>();
    private readonly Image wideLogo = Image.FromStream(Assembly.GetExecutingAssembly().GetManifestResourceStream("wide.png"));

    private static int Blend(int from,int to,float part)
    {
        part=Math.Min(1,Math.Max(0,part));
        int r=(int)Math.Round((from>>16)*(1-part)+(to>>16)*part);
        int g=(int)Math.Round((from>>8 & 255)*(1-part)+(to>>8 & 255)*part);
        int b=(int)Math.Round((from & 255)*(1-part)+(to & 255)*part);
        return (r<<16)|(g<<8)|b;
    }
    private float Transition(string key,bool on,int duration=125)
    {
        float old, target=on?1:0;
        if (!levels.TryGetValue(key,out old)) old=0;
        if(old==target){advancing.Remove(key);return target;}
        if(Still){levels[key]=target;advancing.Remove(key);return target;}
        int at;
        int elapsed=advancing.TryGetValue(key,out at)?unchecked(clock-at):12;
        float step=Math.Max(0,elapsed)/(float)duration;
        float value=old<target?Math.Min(target,old+step):Math.Max(target,old-step);
        levels[key]=value;
        if (value!=target){advancing[key]=clock;Wake();}
        else advancing.Remove(key);
        return value*value*(3-2*value);
    }
    private float Fade(int start,int duration)
    {
        if(Still)return 1;
        float part=Math.Min(1,Math.Max(0,(clock-start)/(float)duration));
        if (part<1) Wake();
        return 1-(1-part)*(1-part);
    }
    private float Light(string id,bool enabled=true)
    {
        return Transition("hover"+id,enabled && Hover==id);
    }
    private void Spinner(int x,int y)
    {
        using (var pen=new Pen(Ink(Accent),2.5f))
        {
            pen.StartCap=pen.EndCap=LineCap.Round;
            g.DrawArc(pen,x-9,y-9,18,18,Still?-45:(clock/3)%360,269);
        }
        Wake(40);
    }
    internal string SourceKey;
    internal Image Preview;
    private readonly Image logo = Image.FromStream(Assembly.GetExecutingAssembly().GetManifestResourceStream("mark.png"));
    private Graphics g;
    internal float Scale = 1;
    private int Side,Gap,entered;
    internal void Enter(){entering=true;RestartCards();}
    internal Point Physical(Point p)
    {
        return new Point((int)((p.X+Side)*Scale),(int)((p.Y+(p.Y<48?0:Gap))*Scale));
    }
    internal Point Logical(Point pt)
    {
        int x=(int)(pt.X/Scale)-Side,y=(int)(pt.Y/Scale);
        if(y<48) return new Point(x>=1284+Side?x-Side:x>=1284?1279:x,y);
        if(y<48+Gap) return new Point(x,50);
        return new Point(x,y-Gap);
    }

    private void Box(float x, float y, float w, float h, int fill, float r = 9, int border = 0, bool dashed = false)
    {
        float d = r * 2;
        using (var path = new GraphicsPath())
        using (var brush = new SolidBrush(Ink(fill)))
        {
            path.AddArc(x, y, d, d, 180, 90);
            path.AddArc(x+w-d, y, d, d, 270, 90);
            path.AddArc(x+w-d, y+h-d, d, d, 0, 90);
            path.AddArc(x, y+h-d, d, d, 90, 90);
            path.CloseFigure();
            g.FillPath(brush, path);
            if (border == 0) return;
            using (var pen = new Pen(Ink(border), dashed ? 1.6f : 1f))
            {
                if (dashed) pen.DashPattern = new float[] { 4, 4 };
                if(dashed && Dragging)pen.DashOffset=Phase(dragStart,0,600)*16;
                g.DrawPath(pen, path);
            }
        }
    }

    private void Line(int color, float weight, params int[] coords)
    {
        using (var pen = new Pen(Ink(color), weight))
        {
            pen.StartCap = pen.EndCap = LineCap.Round;
            pen.LineJoin = LineJoin.Round;
            var points = new Point[coords.Length/2];
            for (int i=0; i<points.Length; i++) points[i] = new Point(coords[2*i], coords[2*i+1]);
            g.DrawLines(pen, points);
        }
    }

    private readonly Dictionary<int,Font> fonts=new Dictionary<int,Font>();
    internal void ReleaseResources()
    {
        foreach(var font in fonts.Values) font.Dispose();
        logo.Dispose();wideLogo.Dispose();DisposeCards();
        if(proof!=null)proof.Dispose();
        nearText.Dispose();centerText.Dispose();
    }
    private readonly StringFormat nearText=TextFormat(false),centerText=TextFormat(true);
    private static StringFormat TextFormat(bool center)
    {
        return new StringFormat{FormatFlags=StringFormatFlags.NoWrap,Trimming=StringTrimming.EllipsisCharacter,
            Alignment=center?StringAlignment.Center:StringAlignment.Near,LineAlignment=StringAlignment.Center};
    }
    private void Label(string value, int x, int centerY, int w, int size=17, int color=Text, bool bold=false, bool center=false)
    {
        if(string.IsNullOrEmpty(value))return;
        int key=bold?-size:size;
        Font font;
        if(!fonts.TryGetValue(key,out font))
            fonts[key]=font=new Font(Typeface,size,bold?FontStyle.Bold:FontStyle.Regular,GraphicsUnit.Pixel);
        using (var brush = new SolidBrush(Ink(color)))
            g.DrawString(value,font,brush,new RectangleF(x,centerY-17,w,34),center?centerText:nearText);
    }

    private bool Area(string id, int x, int y, int width, int height, bool enabled=true)
    {
        if (!enabled) return false;
        Areas[id] = new Rectangle(x, y, width, height);
        return Hover == id;
    }

    internal string Hit(Point point)
    {
        foreach (var area in Areas)
            if (area.Value.Contains(point)) return area.Key;
        return "";
    }

    private void Button(string id, string caption, int x, int y, int width, bool primary=false, bool enabled=true)
    {
        Area(id,x,y,width,44,enabled);
        float hover=Light(id,enabled);
        int fill=!enabled ? Panel : primary ? Blend(Primary,Border,.46f*hover) : Blend(Raised,0x555458,hover);
        int down=(int)Math.Round(2*Transition("press"+id,Held==id && enabled,62));
        y-=(int)Math.Round(hover);
        Box(x+down, y+down, width-2*down, 44-2*down, fill, 9, enabled && primary ? Blend(Primary,Border,.48f) : Blend(Edge,Accent,.55f*hover));
        if(primary && enabled)ButtonShine(id,x,y,width,44);
        if(enabled)ButtonPulse(id,x,y,width,44);
        bool showArrow=id=="grid" && !primary;
        Label(caption, x, y+22+down/2, showArrow?width-20:width, showArrow?16:17, enabled ? White : Dim, primary, true);
        if(id=="save" && enabled)SavedCheck(x,y,width);
    }

    private void Mode(int x,int width,bool wide)
    {
        bool active=wide==State.Wide;
        string key=wide?"wide":"digital";
        Area(key,x,6,width,37);
        float hover=Light(key);
        if (!active && hover>0) Box(x,6,width,37,Blend(Low,Raised,hover),8);
        int ink=active?White:Blend(Quiet,White,hover);
        int p=x+19;
        // A short paper feed through each printer icon on pointer entry.
        float feed=Hover==key?Phase(hoverAt,0,335):1;
        int extension=(int)Math.Round(3*Math.Sin(Math.PI*feed));
        if (!wide)
        {
            Line(ink,1.5f,p+4,20,p+4,15,p+15,15,p+15,20);
            Line(ink,1.5f,p+4,29,p,29,p,20,p+19,20,p+19,29,p+15,29);
            Line(ink,1.5f,p+4,26,p+15,26,p+15,33+extension,p+4,33+extension,p+4,26);
        }
        else
        {
            Line(ink,1.5f,p,26,p,17,p+22,17,p+22,26);
            Line(ink,1.5f,p+3,22,p+19,22,p+19,32+extension,p+3,32+extension,p+3,22);
            Line(ink,1.5f,p+7,27+extension,p+15,27+extension);
        }
        Label(wide?"Широкоформатная печать":"Цифровая печать",x+50,24,width-55,16,ink,active);
    }

    private void Toggle(string key,string title,int x,int width,bool value)
    {
        Area(key,x,61,width,43);
        float u=Transition("toggle"+key,value);
        int color=Blend(Raised,Primary,u);
        Box(x,72,41,22,color,11,Blend(value?Border:0x777579,Accent,Light(key)));
        ToggleThumb(x+3,75,16,19,u);
        Label(title,x+51,83,width-51,16,Text);
    }

    private void Top()
    {
        g.DrawImage(State.Wide?wideLogo:logo,20,7,34,34);
        Label("ОПУ Конвектор",66,24,201,20,Text,true);
        Label("0.93.3",262,25,76,15,Dim);
        Box(449,4,542,41,Low,10);
        float t=Transition("mode",State.Wide,215);
        TabSlide(451,6,228,37,230,80,t,State.Wide,Blend(0x584493,0x890000,t));
        Mode(451,228,false);
        Mode(681,308,true);
        ToolsButton();
        g.TranslateTransform(Side,0);
        for (int i=0; i<3; i++)
        {
            int x = 1284 + 52*i;
            if (Area(new [] {"min", "zoom", "exit"}[i], x, 0, 52, 48))
                Box(x, 0, 52, 48, i==2 ? 0xb62b32 : Raised, 1);
        }
        Line(Text, 1.5f, 1303,24,1317,24);
        if (Full) Line(Text, 1.3f, 1358,16,1370,16,1370,27);
        Line(Text, 1.4f, 1355,18,1367,18,1367,30,1355,30,1355,18);
        Line(Text, 1.5f, 1408,18,1420,30);
        Line(Text, 1.5f, 1408,30,1420,18);
        g.TranslateTransform(-Side,0);
        Line(Edge, 1, -Side,48,1440+Side,48);
        g.TranslateTransform(0,Gap);
        if (State.Wide)
        {
            Area("drop",16,57,231,51);
            float drop=Transition("drop",Hover=="drop" || Dragging,130);
            Box(16,57,231,51,Blend(Low,Primary,.48f*drop),8,Blend(Dim,Accent,drop),true);
            int dy=(int)Math.Round(2*drop+5*DragImpulse());
            Line(Blend(Quiet,Accent,drop),1.8f,39,71+dy,39,86+dy);
            Line(Blend(Quiet,Accent,drop),1.8f,33,81+dy,39,87+dy,45,81+dy);
            Line(Quiet,1.8f,29,87,29,93,49,93,49,87);
            Label(Dragging?"Отпустите файлы":"Перетащите файлы",58,82,184,15,Text,true);
        }
        else
        {
        Area("add",22,61,216,43);
        int down=(int)Math.Round(2*Transition("pressAdd",Held=="add",62));
        Box(22+down,61+down,216-2*down,43-2*down,Blend(Primary,Border,Light("add")*.45f),9,Blend(Primary,Border,.48f));
        ButtonShine("add",22,61,216,43);
        Line(White, 2, 42,83,60,83);
        Line(White, 2, 51,74,51,92);
        Label("Добавить файлы",66,83,170,16,White,true);
        }
        Line(Edge,1,260,68,260,97);
        Area("undo",278,61,144,43,CanUndo);
        int tint=CanUndo?Blend(Text,Accent,Light("undo")):Dim;
        Line(tint,1.8f,300,72,292,79,300,86);
        Line(tint,1.8f,293,79,310,79,315,84,315,89,310,94,300,94);
        Label("Отменить",325,83,110,17,tint);
        if (State.Wide)
        {
            Line(Edge,1,440,68,440,97);
            Toggle("cut","Линия реза",468,200,State.Cut);

        }
        else
        {
            Button("grid",State.Setup.On("grid")?"Раскладка   "+State.Setup["cols"]+" × "+State.Setup["rows"]:"Раскладка и спуск",449,60,213,State.Setup.On("grid"));
            if(!State.Setup.On("grid"))Line(Quiet,1.7f,632,80,637,85,642,80);
            Button("dpi","Порог DPI",672,60,122);
        }
        int left=State.Wide?666:804;
        Button("preset","Пресеты",left,60,125);
        Button("quantity","Тираж",left+135,60,98,false,State.Current!=null);
        if(State.Roll && State.Files.Count>0)Button("rollqty","Копии",910,60,117);
        if (State.Files.Count>0)
        {
            string tally=State.Selection.Count>1?"Выбрано   "+State.Selection.Count+" из "+State.Files.Count:
                "Файлов  "+State.Files.Count+"   /   Стр.  "+State.PageCount;
            Label(tally,1041,83,210,16,State.Selection.Count>1?Accent:Quiet,false,true);
            Area("clear",1249,61,170,43);
            Label("Очистить список",1249,83,170,16,Blend(Quiet,Accent,Light("clear")),false,true);
        }
    }

    private void FileIcon(int x, int y, int color, bool pdf)
    {
        Line(color,1.6f,x,y,x+13,y,x+21,y+8,x+21,y+26,x,y+26,x,y);
        Line(color,1.6f,x+13,y,x+13,y+8,x+21,y+8);
        if (pdf)
        {
            Line(color,1.4f,x+5,y+14,x+15,y+14);
            Line(color,1.4f,x+5,y+19,x+12,y+19);
        }
        else
        {
            Line(color,1.5f,x+2,y+22,x+8,y+15,x+11,y+18,x+15,y+14,x+20,y+20);
            Box(x+5,y+8,3,3,color,1.5f);
        }
    }

    private void FileList()
    {
        Box(16,119,930,494,Panel,13,Edge);
        Area("drop",34,137,894,79);
        float drop=Transition("drop",Hover=="drop" || Dragging);
        int tint=Blend(Quiet,Accent,drop);
        Box(34,137,894,79,Blend(0x303031,Primary,.32f*drop),10,Blend(0x767579,Accent,drop),true);
        int y1=(int)(4*drop+7*DragImpulse());
        Line(tint,2,312,163+y1,312,181+y1);
        Line(tint,2,305,175+y1,312,182+y1,319,175+y1);
        Line(tint,2,299,181,299,189,325,189,325,181);
        Label(Dragging?"Отпустите для загрузки":"Перетащите файлы сюда",348,165,350,18,tint,true);
        Label("PDF, SVG, AI, изображения, Office и архивы",348,190,475,15,Quiet);
        Box(34,233,894,316,Low,9,Edge);
        Label("Имя файла",50,256,320,16,Quiet);
        Label("Формат",419,256,105,16,Quiet);
        Label("Размер",537,256,108,16,Quiet);
        Label("Габариты / стр.",660,256,165,16,Quiet);
        Label("Цвет",836,256,85,16,Quiet);
        Line(Edge,1,35,278,926,278);
        DrawRows();
        SelectionRail();
        if (State.Files.Count>6)
        {
            int h = Math.Max(22, 264*6/State.Files.Count);
            int top = 281 + (264-h)*State.First/(State.Files.Count-6);
            Box(919,top,5,h,Dim,2);
            Area("scroll",916,279,14,268);
        }
        bool active = State.Current!=null;
        Button("info","Сведения",34,559,130,false,active);
        Button("rotate","Поворот  "+State.Angle+"°",173,559,167,false,active);
        Button("remove","Удалить",350,559,118,false,active);
        int age=unchecked(clock-statusTime);
        if (!string.IsNullOrEmpty(Status) && (Busy || age<3900))
        {
            float u=Busy || Still?1:Math.Min(Fade(statusTime,190),Math.Max(0,(3900-age)/230f));
            if(!Busy && age>=3670) Wake(30);
            Label(Status,480,581+(int)(6*(1-u)),435,15,Blend(Panel,Accent,u));
        }
        else if (active)
        {
            string tag=State.Current.IsDocument?State.Current.ImportMethod+"   /   ":State.Current.Origin!=State.Current.FilePath?"Архив   /   ":"";
            Label(string.IsNullOrEmpty(Warning)?tag+State.Current.Name:Warning,480,581,435,15,string.IsNullOrEmpty(Warning)?Quiet:Accent);
        }
    }

    private class Row
    {
        internal Input File;
        internal int Y,From;
        internal bool New;
    }
    private List<Row> shown=new List<Row>(), oldRows=new List<Row>();
    private int rowStart;
    private bool priorWide;
    private void PrepareRows()
    {
        int count=Math.Max(0,Math.Min(6,State.Files.Count-State.First));
        bool changed=shown.Count!=count || State.Wide!=priorWide;
        for(int i=0;!changed && i<count;i++)
            changed=shown[i].File!=State.Files[State.First+i];
        if(!changed)return;
        var reuse=oldRows;
        oldRows=shown;
        shown=reuse;
        shown.Clear();
        if(priorWide!=State.Wide)oldRows.Clear();
        priorWide=State.Wide;
        rowStart=clock;
        for(int i=0;i<count;i++)
        {
            var file=State.Files[State.First+i];
            int y=State.Wide ? 206+57*i : 301+45*i;
            var prior=oldRows.Find(r=>r.File.Id==file.Id);
            shown.Add(new Row{File=file,Y=y,From=prior==null?y+8:prior.Y,New=prior==null});
        }
        oldRows.RemoveAll(old=>shown.Exists(item=>item.File.Id==old.File.Id));
    }
    private float RowProgress(Row item,int i)
    {
        if(item.Y==item.From || FastPaint || MovingRow>=0)return 1;
        float t=Phase(rowStart,item.New?i*14:0,155);
        return 1-(1-t)*(1-t)*(1-t);
    }
    private void DrawRows()
    {
        float amount=oldRows.Count==0?1:Fade(rowStart,140);
        if(amount>=1)oldRows.Clear();
        if(State.Files.Count==0 && amount>=1)
            Label("Добавьте макеты для печати",35,416,890,18,Dim,false,true);
        foreach(Row removed in oldRows)
            RowText(removed.File,removed.Y-(int)(7*amount),false,1-amount,Low);
        for (int row=0;row<shown.Count;row++)
        {
            int index=State.First+row;
            var item=shown[row];
            float u=RowProgress(item,row);
            int y=item.Y+(int)Math.Round((item.From-item.Y)*(1-u));
            bool selected=State.Selection.Contains(item.File.Id);
            string id="file"+index;
            Area(id,36,item.Y-22,880,44);
            float strength=Transition("selected"+row,selected);
            float hover=Transition("row"+row,Hover==id);
            int bg=Blend(Blend(Low,Raised,hover*.58f),Primary,strength*.52f);
            if (strength>0 || hover>0)
                Box(36,y-21,880,43,bg,6,Blend(bg,Border,strength));
            else if (row>0) Line(0x3e3d40,1,48,y-22,904,y-22);
            RowText(item.File,y,selected,item.New?u:1,bg);
        }
    }

    private void RowText(Input file,int y,bool selected,float alpha,int bg)
    {
        int ink=Blend(bg,Text,alpha);
        Grip(45,y-6,Blend(bg,Dim,alpha));
        FileIcon(65,y-13,Blend(bg,selected?Accent:Quiet,alpha),file.Type=="PDF");
        Label(file.Name,97,y,306,17,ink);
        Label(file.DisplayType,419,y,112,16,ink);
        Label(file.Size,537,y,119,16,ink);
        string pages=file.Pages.Length+(file.Pages.Length<file.TotalPages?" из "+file.TotalPages:"")+" стр.";
        Label(file.Type=="PDF" || file.TotalPages>1 ? pages : file.Detail,660,y,173,16,ink);
        Label(file.TotalPages>1?"—":file.Color,836,y,78,15,ink);
    }

    private void DigitalArt()
    {
        float ratio=Math.Min(420f/Preview.Width,368f/Preview.Height)*Zoom;
        float w=Preview.Width*ratio,h=Preview.Height*ratio;
        float x=1191-w/2+Pan.X,y=362-h/2+Pan.Y;
        g.DrawImage(Preview,x,y,w,h);
        DrawTile(x,y,w,h);
        if(State.Plus && !State.Setup.On("grid"))
        {
            float inset=2*w/(float)State.Width;
            using(var pen=new Pen(Ink(Border),1.3f))
            {
                pen.DashPattern=new float[]{4,3};
                g.DrawRectangle(pen,x+inset,y+inset,w-2*inset,h-2*inset);
            }
        }
    }

    private void PreviewPane()
    {
        Box(958,119,466,494,Panel,13,Edge);
        Label("Предпросмотр",978,149,210,20,Text,true);
        Label(Dimensions ?? "",1194,149,215,16,Quiet,false,true);
        if (Preview == null)
        {
            if (State.Current==null) {EmptyCards(Viewport);return;}
            if (PreviewMessage=="Подготовка…") Spinner(1191,322);
            using(var font=new Font(Typeface,16,FontStyle.Regular,GraphicsUnit.Pixel))
            using(var brush=new SolidBrush(Ink(Dim)))
            using(var fmt=new StringFormat{Alignment=StringAlignment.Center,LineAlignment=StringAlignment.Center})
                g.DrawString(PreviewMessage??"Выберите файл",font,brush,new RectangleF(990,336,400,123),fmt);
        }
        else
        {
            DrawProof(DigitalArt);
            if(Math.Abs(Zoom-1)>.001 || !Pan.IsEmpty)
                Button("center",Math.Round(DesiredZoom*100)+"%",1317,501,86);
        }
        var file = State.Current;
        if (file == null) return;
        if (file.Pages.Length>1)
        {
            Button("prev","‹",975,559,46,false,State.Page>0);
            Label((file.Pages[State.Page]+1)+" / "+file.TotalPages,1022,581,110,16,Text,false,true);
            Button("next","›",1133,559,46,false,State.Page+1<file.Pages.Length);
            Button("deletePage","Удалить страницу",1194,559,211);
        }
        else
        {
            string meta = file.Type=="PDF" || file.TotalPages>1 ? file.DisplayType+"   ·   Страница "+(file.Pages[State.Page]+1)+" из "+file.TotalPages : file.DisplayType + "   ·   " + file.Detail + (file.Color == "—" ? "" : "   ·   "+file.Color);
            Label(meta,970,582,442,16,Quiet,false,true);
        }
    }

    private void Choice(string key, string label, string value, int x, int w, bool enabled=true)
    {
        Label(label,x,650,w,15,Quiet);
        Area(key,x,667,w,43,enabled);
        float u=Transition("choice"+key,OpenChoice==key);
        Box(x,667,w,43,enabled ? Low : Panel,8,Blend(Edge,Accent,Math.Max(u,Light(key,enabled))));
        Label(value,x+10,688,w-40,16,enabled ? Text : Dim);
        int right = x+w-16;
        int bend=(int)Math.Round(3-6*u);
        Line(enabled ? Quiet : Dim,1.8f,right-11,689-bend,right-5,689+bend,right+1,689-bend);
    }

    private void Settings()
    {
        Box(16,625,1408,169,Panel,13,Edge);
        Choice("format","Формат",State.Format,35,162);
        Choice("color","Цвет",State.Format=="PNG" ? "RGB" : Job.Colors[State.Color],213,167,State.Format!="PNG");
        Choice("size","Размер",State.PaperName,396,174);
        DimensionRow(583,667,292,43);
        Choice("fit","Размещение",Job.Placement[State.Paper==0 ? 0 : State.Fit],888,241,State.Paper!=0);
        string quality = State.Format=="PNG" ? "Без потерь" :
            State.Format=="JPEG" && State.Quality==0 ? "Минимальное" : Job.Compression[State.Quality];
        Choice("quality","Сжатие",quality,1142,262,State.Format!="PNG");
        Line(Edge,1,17,725,1423,725);
        bool enabled = State.Multi;
        bool on = State.Merge && enabled;
        Area("merge",34,733,322,52,enabled);
        float knob=Transition("merge",on,190);
        Box(36,746,50,26,Blend(Edge,Primary,knob),13,Blend(on?Border:Edge,Accent,Light("merge",enabled)));
        ToggleThumb(38,748,22,24,knob,enabled);
        Label("Объединить в один файл",97,759,259,17,enabled ? Text : Dim);
        string note = State.Mixed ? "Разные форматы   ·   "+State.OutputCount+" файлов" : State.RasterPDF ? "Страницы PDF станут изображениями" :
            !enabled ? "Каждая страница — отдельный файл" :
            State.Color==2 ? "Профиль CMYK  ·  FOGRA39" :
            State.Color==1 ? "Профиль RGB  ·  sRGB" :
            State.Current!=null ? "На выходе файлов  ·  "+State.OutputCount : "";
        Label(note,367,759,410,15,Quiet);
        Button("split",State.Current!=null && State.Current.Type=="TIFF"?"Страницы TIFF":"Страницы PDF",790,737,182,false,State.Current!=null && State.Current.PageChoice);
        Button("reset","Сбросить",985,737,133);
        string save = Busy ? "Обработка…" : State.Mixed?"Сохранить все": State.OutputCount>1 ? "Сохранить все  ·  "+State.Format : "Сохранить "+State.Format;
        Button("save",save,1131,737,273,true,State.Current!=null && !Busy);
    }

    private void WorkBar()
    {
        foreach(string key in Areas.Where(pair=>pair.Value.Top>=725).Select(pair=>pair.Key).ToArray())
            Areas.Remove(key);
        Box(21,729,1398,60,Panel,9);
        Label(Stopping?"Отменяю…":WorkTitle,38,756,277,17,Text,true);
        Label(WorkDetail,323,756,790,16,Quiet);
        Line(Edge,3,40,777,1105,777);
        if(Fraction>0)
        {
            float delta=Fraction-progressShown;
            if(!Still && delta>.001f){progressShown+=delta*FluidStep(35);Wake(32);}
            else progressShown=Fraction;
            Line(Accent,3,40,777,40+(int)(1065*progressShown),777);
        }
        else if(!Stopping)
        {
            Wake(40);
            int x=Still?40:40+(int)(Math.Abs(Math.Sin(clock/680d))*920);
            Line(Accent,3,x,777,x+145,777);
        }
        Button("cancelJob",Stopping?"Отменяю…":"Отменить   ·   Esc",1131,737,273,true,!Stopping);
    }

    internal void Draw(Graphics graphics, int width, int height)
    {
        Draw(graphics,width,height,Rectangle.Empty);
    }
    internal void Draw(Graphics graphics, int width, int height, Rectangle clip)
    {
        clock=Environment.TickCount;
        int elapsed=unchecked(clock-last);
        frameTime=elapsed>80 || elapsed<0 ? 16 : Math.Max(1,elapsed);
        BeginFrame(clip,width,height);
        MotionFrame();
        PrepareRows();
        g = graphics;
        Scale = Math.Min(width/(float)Width, height/(float)Height);
        if (Scale<=0) return;
        if(frameClip==screen)g.Clear(Ink(Canvas));
        else
        {
            g.SetClip(frameClip,CombineMode.Intersect);
            using(var bg=new SolidBrush(Ink(Canvas)))g.FillRectangle(bg,frameClip);
        }
        Side=(int)Math.Round((width/Scale-Width)/2);
        Gap=(int)Math.Round((height/Scale-Height)/2);
        g.ScaleTransform(Scale,Scale);
        g.TranslateTransform(Side,0);
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
        g.InterpolationMode = (HeldObject!=null || Math.Abs(DesiredZoom-Zoom)>.002 || FastPaint) ? InterpolationMode.Bilinear : InterpolationMode.HighQualityBilinear;
        if(PanelVisible(0,0,1440,114))Top();
        else g.TranslateTransform(0,Gap);
        if(State.Wide)
        {
            if(PanelVisible(16,119,294,591))PanelIn(WideList,0);
            if(PanelVisible(322,119,740,591))PanelIn(WideBoard,25);
            if(PanelVisible(1074,119,350,591))PanelIn(Sidebar,45);
        }
        else
        {
            if(PanelVisible(16,119,930,494))PanelIn(FileList,0);
            if(PanelVisible(958,119,466,494))PanelIn(PreviewPane,28);
        }
        SortMark();
        if(State.Wide?PanelVisible(16,722,1408,72):PanelVisible(16,625,1408,169))
        {
            if(State.Wide)PanelIn(WideFooter,67);
            else PanelIn(Settings,54);
            if (CanCancel) WorkBar();
            else if (Busy) Spinner(1165,759);
        }
        if(State.Wide)
        {
            SectionLight(16,119,294,591,0);
            SectionLight(322,119,740,591,26);
            SectionLight(1074,119,350,591,52);
            SectionLight(16,722,1408,72,78);
        }
        else
        {
            SectionLight(16,119,930,494,0);
            SectionLight(958,119,466,494,32);
            SectionLight(16,625,1408,169,64);
        }
        last=clock;
    }
}
