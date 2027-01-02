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
    internal const int Canvas = 0x18181e, Panel = 0x25252e, Raised = 0x33333e;
    internal const int Text = 0xf6f5f4, Quiet = 0xc8c6cc, Dim = 0xa6a4aa;
    internal const int Edge = 0x51515d, Low = 0x1d1d25;
    internal int Primary { get { return State.Wide ? 0xa31832 : 0x69439e; } }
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
        PrepareTransition();
        RememberThumbnail();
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
        using (var brush = new SolidBrush(Acrylic && fill==Panel?Color.FromArgb(239,Ink(fill)):Ink(fill)))
        {
            path.AddArc(x, y, d, d, 180, 90);
            path.AddArc(x+w-d, y, d, d, 270, 90);
            path.AddArc(x+w-d, y+h-d, d, d, 0, 90);
            path.AddArc(x, y+h-d, d, d, 90, 90);
            path.CloseFigure();
            g.FillPath(brush,path);
            if(!dashed && w>=32 && h>=27 && border!=0)
            {
                bool control=h<64;
                using(var light=new LinearGradientBrush(new RectangleF(x,y-1,w,h+2),
                    Color.FromArgb(control?(fill==Primary?64:24):17,Color.White),Color.FromArgb(8,Color.Black),90f))
                    g.FillPath(light,path);
            }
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
        ReleaseGlass();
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
        if(enabled && Hover==id)Glint(x,y,width,44);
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

    private void Top()
    {
        g.DrawImage(State.Wide?wideLogo:logo,20,7,34,34);
        Label("ОПУ Конвектор",66,24,201,20,Text,true);
        Label("0.95",262,25,76,15,Dim);
        Box(449,4,542,41,Low,20,Edge);
        float t=Transition("mode",State.Wide,280);
        TabSlide(451,6,228,37,230,80,t,State.Wide,Blend(0x69439e,0xa31832,t));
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
            int y=ListTop+ListStep*i+ListStep/2;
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
    private void DigitalArt()
    {
        var area=Viewport;
        float ratio=Math.Min((area.Width-24f)/Preview.Width,(area.Height-16f)/Preview.Height)*Zoom;
        float w=Preview.Width*ratio,h=Preview.Height*ratio;
        float x=area.Left+(area.Width-w)/2+Pan.X,y=area.Top+(area.Height-h)/2+Pan.Y;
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

    private void Choice(string key, string label, string value, int x, int w, bool enabled=true)
    {
        Label(label,x,651,w,15,Quiet);
        Area(key,x,667,w,43,enabled);
        float u=Transition("choice"+key,OpenChoice==key);
        Box(x,667,w,43,enabled ? Low : Panel,8,Blend(Edge,Accent,Math.Max(u,Light(key,enabled))));
        Label(value,x+10,688,w-40,16,enabled ? Text : Dim);
        int right = x+w-16;
        int bend=(int)Math.Round(3-6*u);
        Line(enabled ? Quiet : Dim,1.8f,right-11,689-bend,right-5,689+bend,right+1,689-bend);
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
        string done=Fraction>0?Math.Round(100*Fraction)+"%   ·   ":"";
        Button("cancelJob",Stopping?"Отменяю…":done+"Отменить   Esc",1131,737,273,true,!Stopping);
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
        if(frameClip==screen)g.Clear(Background);
        else
        {
            g.SetClip(frameClip,CombineMode.Intersect);
            var oldMode=g.CompositingMode;
            g.CompositingMode=CompositingMode.SourceCopy;
            using(var bg=new SolidBrush(Background))g.FillRectangle(bg,frameClip);
            g.CompositingMode=oldMode;
        }
        Side=(int)Math.Round((width/Scale-Width)/2);
        Gap=(int)Math.Round((height/Scale-Height)/2);
        g.ScaleTransform(Scale,Scale);
        g.TranslateTransform(Side,0);
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit;
        g.InterpolationMode = (HeldObject!=null || Math.Abs(DesiredZoom-Zoom)>.002 || FastPaint) ? InterpolationMode.Bilinear : InterpolationMode.HighQualityBilinear;
        GlassWorkspace();
        last=clock;
    }
}
