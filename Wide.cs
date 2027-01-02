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
    internal float X,Y,W,H,BaseX,BaseY,OverlapX,OverlapY,Dpi;
    internal RectangleF Bounds;
    internal Target(string data)
    {
        var parts=data.Split(new[]{','},StringSplitOptions.None);
        Key=parts[0];
        var values=parts.Skip(1).Select(value=>float.Parse(value,CultureInfo.InvariantCulture)).ToArray();
        X=values[0]; Y=values[1]; W=values[2]; H=values[3];
        if(Key.StartsWith("p") && values.Length>4)Dpi=values[4];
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
    internal Rectangle Board {get{return new Rectangle(104,118,925,434+DrawerOffset);}}
    internal Rectangle Viewport {get{return State.Wide?Board:new Rectangle(104,65,925,487+DrawerOffset);}}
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
    private void BoardImage()
    {
        if (Preview==null)
        {
            if(State.Current==null){EmptyCards(Viewport);return;}
            if(PreviewMessage=="Подготовка…") Spinner(566,309);
            using(var font=new Font(Typeface,17,FontStyle.Regular,GraphicsUnit.Pixel))
            using(var brush=new SolidBrush(Ink(Dim)))
            using(var fmt=new StringFormat{Alignment=StringAlignment.Center,LineAlignment=StringAlignment.Center})
                g.DrawString(PreviewMessage??"Выберите файл",font,brush,new RectangleF(203,321,726,112),fmt);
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
        if(PreviewMessage=="Подготовка…") Spinner(1004,146);
    }
    // Only keep the previous on-screen positions, never copies of the artwork.
    private Dictionary<string,RectangleF> arrangeFrom;
    private int arrangeTime;
    private bool waitingForLayout;
    internal void BeginArrange()
    {
        arrangeFrom=null;
        if(Still || !State.Roll || Targets.Count>64 || Zoom!=1 || !Pan.IsEmpty)return;
        var positions=new Dictionary<string,RectangleF>();
        foreach(var t in Targets)
            if(t.Key.StartsWith("p") && !t.Bounds.IsEmpty)positions[t.Key]=t.Bounds;
        if(positions.Count==0)return;
        arrangeFrom=positions;
        waitingForLayout=true;
    }
    private float ArrangePhase()
    {
        if(arrangeFrom==null)return 1;
        if(!State.Roll || Still || HeldObject!=null || DesiredZoom!=1 || !Pan.IsEmpty ||
            (PreviewMessage!=null && (!waitingForLayout || PreviewMessage!="Подготовка…")))
            arrangeFrom=null;
        if(arrangeFrom==null || waitingForLayout)return 1;
        float t=Phase(arrangeTime,0,210);
        if(t>=1)arrangeFrom=null;
        return t*t*(3-2*t);
    }
    private float arrangePhase=1;
    private void BoardArt()
    {
        PixelsPerMM=Math.Min((Board.Width-36)/PaperWidth,(Board.Height-36)/PaperHeight)*Zoom;
        float w=PaperWidth*PixelsPerMM,h=PaperHeight*PixelsPerMM;
        float x=Board.Left+(Board.Width-w)/2+Pan.X, y=Board.Top+(Board.Height-h)/2+Pan.Y;
        if(arrangePhase<1)g.FillRectangle(Brushes.White,x,y,w,h);
        else
        {
            g.DrawImage(Preview,x,y,w,h);
            DrawTile(x,y,w,h);
        }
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
                if(!HideHem && arrangePhase>=1)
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
                RectangleF start;
                if(arrangePhase<1 && arrangeFrom.TryGetValue(target.Key,out start))
                {
                    float s=1-arrangePhase;
                    rect=new RectangleF(rect.X+(start.X-rect.X)*s,rect.Y+(start.Y-rect.Y)*s,
                        rect.Width+(start.Width-rect.Width)*s,rect.Height+(start.Height-rect.Height)*s);
                    left=rect.X;top=rect.Y;
                }
                target.Bounds=rect;
                if(!moving && !rect.IntersectsWith(Board))continue;
                if(moving || arrangePhase<1)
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
                if(State.Roll && arrangePhase>=1)RollProblem(rect,x);
            }
        }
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
            : Math.Min((board.Width-24f)/screenW,(board.Height-16f)/screenH);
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
