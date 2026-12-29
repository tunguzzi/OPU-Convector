using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;

internal sealed partial class WorkspaceView
{
    // One paint clock for the whole workspace. All motions settle and stop.
    private int frameTime;
    private string pressId, lastHeld;
    private int pressedAt;
    private float FluidStep(double tau)
    {
        return (float)(1-Math.Exp(-frameTime/tau));
    }
    private string lastHover, lastPreviewKey, lastObject;
    private int hoverAt, selectionAt;
    private bool entering=true, previousRoll, previousDrag;
    private bool previewIncoming;
    private int dragStart;
    private float progressShown;

    private void MotionFrame()
    {
        if(entering)
        {
            entered=clock;
            entering=false;
            previousRoll=State.Roll;
            levels["rollTab"]=State.Roll?1:0;
        }
        else if(previousRoll!=State.Roll)
        {
            previousRoll=State.Roll;
            RestartCards();
        }
        if(Hover!=lastHover){lastHover=Hover;hoverAt=clock;}
        if(Held!=lastHeld)
        {
            if(!string.IsNullOrEmpty(Held)){pressId=Held;pressedAt=clock;}
            lastHeld=Held;
        }
        // Never keep a screenshot of a closed job.
        if(Preview==null && proof!=null){proof.Dispose();proof=null;}
        if((!State.Roll || Targets.Count==0) && lastTargets!=null){rollItems.Clear();lastTargets=null;}
        if(Dragging && !previousDrag)dragStart=clock;
        previousDrag=Dragging;
        if(!CanCancel)progressShown=0;
        if(SelectedObject!=lastObject)
        {
            lastObject=SelectedObject;
            selectionAt=clock;
        }
    }

    private float Phase(int start,int delay,int length)
    {
        int age=unchecked(clock-start);
        if(age<0 || age>=delay+length)return 1;
        Animating=true;
        return age<=delay?0:(age-delay)/(float)length;
    }

    private void ToolsButton()
    {
        const int left=1057, top=6, width=193, height=37;
        Area("tools",left,top,width,height,!Busy);
        float active=Transition("toolsActive",OpenChoice=="tools" || (!Busy && Hover=="tools"),175);
        int color=Busy?Dim:Blend(Quiet,White,active);
        int down=Held=="tools"?1:0;
        Box(left+down,top+down,width-2*down,height-2*down,Blend(Panel,Primary,active*.57f),8,
            Blend(Edge,Accent,active));
        // Three sliders travel independently on focus.
        for(int i=0;i<3;i++)
        {
            int y=18+i*6+down;
            int x=1074+(int)Math.Round((i==1?13:5)+(i==1?-8:8)*active);
            Line(Busy?Dim:Accent,1.5f,1074,y,x-3,y);
            Line(Busy?Dim:Accent,1.5f,x+3,y,1092,y);
            Box(x-2,y-2,4,4,Busy?Dim:Accent,2);
        }
        Label("Инструменты",1100,24+down,124,16,color,true);
        int delta=(int)Math.Round(2-4*Transition("toolsArrow",OpenChoice=="tools"));
        Line(color,1.6f,1229,24-delta,1233,24+delta,1237,24-delta);
        ButtonPulse("tools",left,top,width,height);
    }

    private void ButtonPulse(string id,float x,float y,float width,float height)
    {
        if(id!=pressId || FastPaint)return;
        float u=Phase(pressedAt,0,245);
        if(u>=1){pressId=null;return;}
        float arm=(width/2-9)*(1-(1-u)*(1-u));
        using(var line=new Pen(Color.FromArgb((int)(220*(1-u)),Ink(Accent)),2))
        {
            line.StartCap=line.EndCap=LineCap.Round;
            g.DrawLine(line,x+width/2-arm,y+height-2,x+width/2+arm,y+height-2);
        }
    }

    // Stretch the leading edge and let the trailing edge catch up.
    private void TabSlide(float x,float y,float w,float h,float travel,float grow,float u,bool forward,int color)
    {
        float mid=4*u*(1-u);
        float lead=travel*.145f*mid;
        float x0=x+travel*u-(forward?0:lead);
        float width=w+grow*u+lead;
        int edge=Blend(color,Accent,.4f*mid);
        Box(x0,y,width,h,color,8,edge);
        if(mid>.01f)Sweep(x0,y,width,h,forward?u:1-u,42);
    }

    private void PanelIn(Action draw,int delay)
    {
        if(FastPaint || Editing!=null || HeldObject!=null){draw();return;}
        float t=Phase(entered,delay,220);
        if(t>=1){draw();return;}
        // Preserve the actual hit areas and release the control immediately.
        var save=g.Save();
        g.TranslateTransform(0,9*(1-t)*(1-t)*(1-t));
        draw();
        g.Restore(save);
    }

    // Cache one viewport at screen resolution, never the source file. In
    // particular, moving over a button must not repaint 10,000 roll objects.
    private Bitmap proof;
    private bool proofDirty=true,proofHem;
    private string proofSelection;
    private PointF proofPan;
    private float proofScale,proofZoom;
    private void DrawProof(Action draw)
    {
        TickZoom();
        Rectangle area=Viewport;
        int w=(int)Math.Ceiling(area.Width*Scale),h=(int)Math.Ceiling(area.Height*Scale);
        if(FastPaint || Zoom!=DesiredZoom || HeldObject!=null || PreviewMessage!=null ||
           w<=0 || h<=0 || (long)w*h>4000000)
        {
            proofDirty=true;
            var saved=g.Save();
            g.SetClip(area,CombineMode.Intersect);
            draw();
            g.Restore(saved);
            return;
        }

        bool wide=State.Wide;
        int bg=wide?Low:Panel;
        if(proof==null || proof.Width!=w || proof.Height!=h)
        {
            if(proof!=null)proof.Dispose();
            proof=new Bitmap(w,h,PixelFormat.Format32bppPArgb);
            proofDirty=true;
        }
        if(proofDirty || proofHem!=HideHem || proofScale!=Scale || proofZoom!=Zoom ||
           proofPan!=Pan || proofSelection!=SelectedObject)
        {
            var display=g;
            using(var target=Graphics.FromImage(proof))
            {
                target.Clear(Ink(bg));
                target.SmoothingMode=SmoothingMode.AntiAlias;
                target.InterpolationMode=InterpolationMode.HighQualityBilinear;
                target.ScaleTransform(Scale,Scale);
                target.TranslateTransform(-area.Left,-area.Top);
                try {g=target;draw();}
                finally {g=display;}
            }
            proofDirty=false;
            proofHem=HideHem;
            proofScale=Scale;
            proofZoom=Zoom;
            proofPan=Pan;
            proofSelection=SelectedObject;
        }

        // Copy 1:1, including at a fractional window scale. Preview animation
        // changes only the presentation, never the roll coordinates.
        var state=g.Save();
        g.SetClip(area,CombineMode.Intersect);
        float t=previewIncoming && Zoom<=1.35f ? Phase(previewTime,0,185) : 1;
        float remainder=(1-t)*(1-t);
        var origin=new[]{new PointF(area.Left,area.Top+(wide?0:8*remainder))};
        using(var transform=g.Transform)transform.TransformPoints(origin);
        g.ResetTransform();
        g.DrawImageUnscaled(proof,(int)Math.Round(origin[0].X),(int)Math.Round(origin[0].Y));
        if(t<1)
            using(var wash=new SolidBrush(Color.FromArgb((int)(184*remainder),Ink(bg))))
                g.FillRectangle(wash,origin[0].X,origin[0].Y,w,h);
        else previewIncoming=false;
        g.Restore(state);
    }

    private void SectionLight(int x,int y,int w,int h,int delay)
    {
        float t=Phase(entered,delay,190);
        if(t>=1 || FastPaint || HeldObject!=null || Editing!=null)return;
        float remainder=(1-t)*(1-t);
        using(var shade=new SolidBrush(Color.FromArgb((int)(158*remainder),Ink(Canvas))))
            g.FillRectangle(shade,x-1,y-1,w+2,h+2);
        // Brief reflected edge on each section as it comes into focus.
        using(var pen=new Pen(Color.FromArgb((int)(132*Math.Sin(t*Math.PI)),Ink(Accent)),1.6f))
        {
            pen.StartCap=pen.EndCap=LineCap.Round;
            float radius=(w/2f-17)*(1-remainder);
            g.DrawLine(pen,x+w/2f-radius,y+1,x+w/2f+radius,y+1);
        }
    }

    private void Sweep(float x,float y,float width,float height,float phase,int strength)
    {
        if(phase<=0 || phase>=1 || FastPaint)return;
        float span=width*.32f;
        float offset=x-span+(width+span*2)*phase;
        var bounds=new RectangleF(offset-span,y-height,2*span,3*height);
        // Restrict the moving band to the inside of the button or top card.
        var saved=g.Save();
        g.SetClip(new RectangleF(x+4,y+3,width-8,height-6),CombineMode.Intersect);
        using(var light=new LinearGradientBrush(bounds,Color.Transparent,Color.Transparent,height>width?4f:19f))
        {
            light.InterpolationColors=new ColorBlend(5) {
                Colors=new[]{Color.FromArgb(0,Color.White),Color.FromArgb(0,Color.White),Color.FromArgb(strength,Color.White),Color.FromArgb(0,Color.White),Color.FromArgb(0,Color.White)},
                Positions=new[]{0f,.22f,.5f,.78f,1f}
            };
            g.FillRectangle(light,bounds);
        }
        g.Restore(saved);
    }

    private void ButtonShine(string id,float x,float y,float width,float height)
    {
        if(Hover==id && Held!=id) Sweep(x,y,width,height,Phase(hoverAt,0,320),48);
    }

    private float DragImpulse()
    {
        if(!Dragging)return 0;
        float t=Phase(dragStart,0,455);
        return (float)Math.Sin(t*Math.PI*2)*(1-t);
    }

    private void RollTabs()
    {
        // A single carrier slides under both labels. Their input areas never move.
        float t=Transition("rollTab",State.Roll,165);
        Area("art",337,132,132,44);
        Area("roll",478,132,125,44);
        float a=Light("art"),b=Light("roll");
        Box(337,132,266,44,Low,9,Edge);
        if(!State.Roll && b>0)Box(478,133,124,42,Blend(Low,Raised,b),8);
        if(State.Roll && a>0)Box(338,133,131,42,Blend(Low,Raised,a),8);
        TabSlide(337,132,132,44,141,-7,t,State.Roll,Primary);
        Label("Макет",337,154,132,17,Blend(White,Blend(Quiet,White,a),t),!State.Roll,true);
        Label("Рулон",478,154,125,17,Blend(Blend(Quiet,White,b),White,t),State.Roll,true);
    }

    private void RollHighlight(RectangleF r,bool moving)
    {
        if(r.Width<9 || r.Height<9)return;
        float t=moving?1:Phase(selectionAt,0,240);
        if(!moving && t>=1)return;
        float pad=4.5f*(1-t)*(1-t);
        r.Inflate(pad,pad);
        float n=Math.Min(13,Math.Min(r.Width,r.Height)*.28f);
        using(var pen=new Pen(Color.FromArgb(moving?235:(int)(225*(1-t)),Color.White),2.5f))
        {
            pen.StartCap=pen.EndCap=LineCap.Round;
            for(int i=0;i<4;i++)
            {
                float dx=i%2==0?1:-1,dy=i<2?1:-1;
                float px=dx==1?r.Left:r.Right,py=dy==1?r.Top:r.Bottom;
                g.DrawLines(pen,new[]{new PointF(px+n*dx,py),new PointF(px,py),new PointF(px,py+n*dy)});
            }
        }
    }

    private void MoveReadout()
    {
        if(HeldObject==null || PixelsPerMM<=0 || Math.Abs(Shift.X)+Math.Abs(Shift.Y)<=3)return;
        float x=Math.Max(0,HeldObject.BaseX+Shift.X/PixelsPerMM);
        float y=Math.Max(0,HeldObject.BaseY+Shift.Y/PixelsPerMM);
        string msg=string.Format("X   {0:0.##} мм     ·     Y   {1:0.##} мм",x,y);
        int sx=Board.Left+(Board.Width-306)/2;
        int sy=HeldObject.Bounds.Bottom>Board.Bottom-48 ? Board.Top+9:Board.Bottom-43;
        Box(sx,sy,306,34,Low,8,Accent);
        Label(msg,sx,sy+17,306,15,Text,true,true);
    }

    private void SavedCheck(int x,int y,int width)
    {
        if(Busy || string.IsNullOrEmpty(Status) || !(Status.StartsWith("Сохранено",StringComparison.Ordinal)
                || Status.StartsWith("Готово",StringComparison.Ordinal)))return;
        float t=Phase(statusTime,0,930);
        if(t>=1)return;
        float alpha=Math.Min(1,Math.Min(t*10,(1-t)*5));
        float a=Math.Min(1,t*8),b=Math.Max(0,Math.Min(1,(t-.125f)*7));
        float cx=x+width/2f,cy=y+22;
        // The confirmation is visual only, the button can be clicked again.
        using(var fill=new SolidBrush(Color.FromArgb((int)(255*alpha),Ink(Primary))))
            g.FillRectangle(fill,x+6,y+5,width-12,34);
        using(var pen=new Pen(Color.FromArgb((int)(255*alpha),Color.White),2.6f))
        {
            pen.StartCap=pen.EndCap=LineCap.Round;
            g.DrawLine(pen,cx-10,cy,cx-10+7*a,cy+7*a);
            if(b>0)g.DrawLine(pen,cx-3,cy+7,cx-3+14*b,cy+7-14*b);
        }
    }
}
