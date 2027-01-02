using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Windows.Forms;

internal sealed partial class WorkspaceView
{
    // One paint clock for the whole workspace. All motions settle and stop.
    [DllImport("user32.dll", EntryPoint="SystemParametersInfoW")]
    private static extern bool ReadAnimationFlag(uint action, uint param, out int enabled, uint flags);
    internal static int MotionLevel=1;
    internal static bool MotionAllowed()
    {
        if(MotionLevel==2)return false;
        if(Environment.OSVersion.Platform!=PlatformID.Win32NT)return true;
        const uint SPI_GETCLIENTAREAANIMATION=0x1042;
        int enabled;
        return !SystemInformation.HighContrast &&
            (!ReadAnimationFlag(SPI_GETCLIENTAREAANIMATION,0,out enabled,0) || enabled!=0);
    }
    internal bool MotionEnabled=MotionAllowed();
    private bool Still {get{return !MotionEnabled || FastPaint;}}
    private int frameTime;

    // Only the panels with live effects request another paint. External
    // invalidations (data, layout, resize) still rebuild the entire hit map.
    internal Rectangle FrameBounds {get; private set;}
    internal int FrameInterval {get; private set;}
    internal bool Animating {get{return !FrameBounds.IsEmpty;}}
    private Rectangle panelBounds,frameClip,screen;
    private readonly List<string> staleAreas=new List<string>();
    private void Wake(int interval=16)
    {
        if(Still)return;
        FrameInterval=Math.Min(FrameInterval,interval);
        FrameBounds=FrameBounds.IsEmpty?panelBounds:Rectangle.Union(FrameBounds,panelBounds);
    }
    private void BeginFrame(Rectangle clip,int width,int height)
    {
        screen=new Rectangle(0,0,width,height);
        frameClip=clip==FrameBounds && !clip.IsEmpty?clip:screen;
        FrameBounds=Rectangle.Empty;
        FrameInterval=1000;
        if(frameClip==screen)Areas.Clear();
    }
    private bool PanelVisible(int x,int y,int width,int height)
    {
        bool header=y==0;
        var logical=new Rectangle(x,y,width,height);
        panelBounds=Rectangle.FromLTRB(header?0:(int)((x+Side)*Scale)-2,
            header?0:(int)((y+Gap)*Scale)-2,
            header?screen.Width:(int)Math.Ceiling((x+width+Side)*Scale)+2,
            (int)Math.Ceiling((y+height+Gap)*Scale)+2);
        // Entry effects translate panels slightly past their normal bounds.
        if(!Still && unchecked((uint)(clock-entered))<300)panelBounds=screen;
        if(frameClip==screen)return true;
        if(!panelBounds.IntersectsWith(frameClip))return false;
        staleAreas.Clear();
        foreach(var pair in Areas)
            if(logical.Contains(pair.Value.Location))staleAreas.Add(pair.Key);
        foreach(var id in staleAreas)Areas.Remove(id);
        return true;
    }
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
    private Bitmap previous;
    private int lastAngle,turnAngle;
    private float oldRatio,newRatio;
    private bool priorRoll,priorMode;
    private void ForgetPrevious()
    {
        if(previous!=null)previous.Dispose();
        previous=null;
    }
    private void PrepareTransition()
    {
        ForgetPrevious();
        if(waitingForLayout && State.Roll && arrangeFrom!=null)arrangeTime=Environment.TickCount;
        else arrangeFrom=null;
        waitingForLayout=false;
        oldRatio=newRatio;
        newRatio=Preview.Width/(float)Preview.Height;
        turnAngle=previewIncoming || State.Roll ? 0 : State.Angle-lastAngle;
        if(Math.Abs(turnAngle)>180)turnAngle-=Math.Sign(turnAngle)*360;
        lastAngle=State.Angle;
        bool sameMode=priorMode==State.Wide && priorRoll==State.Roll;
        priorMode=State.Wide;priorRoll=State.Roll;
        if(!Still && sameMode && previewIncoming && proof!=null && Zoom<=1.35f)
        {
            previous=proof;
            proof=null;
        }
        previewIncoming=previewIncoming || turnAngle!=0;
        if(!sameMode)turnAngle=0;
    }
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
        if(Preview==null && (PreviewMessage!="Подготовка…" || priorMode!=State.Wide || priorRoll!=State.Roll))
        {
            if(proof!=null)proof.Dispose();
            proof=null;
            ForgetPrevious();
            lastPreviewKey=null;
            arrangeFrom=null;
        }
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
        if(Still || age<0 || age>=delay+length)return 1;
        Wake();
        return age<=delay?0:(age-delay)/(float)length;
    }

    // A slim moving marker ties the newest selection to its preview. The
    // selection fill and the input bounds always stay on the actual rows.
    private float railY, railStartY, railLastY;
    private int railTime;
    private bool railReady,railWide;
    private void SelectionRail()
    {
        int row=State.Selected-State.First;
        bool wide=State.Wide;
        if(row<0 || row>=shown.Count || MovingRow>=0 || State.Selection.Count!=1)
        {
            railReady=false;
            return;
        }
        float y=shown[row].Y;
        if(!railReady || railWide!=wide)
        {
            railWide=wide;
            railReady=true;
            railY=railLastY=railStartY=y;
        }
        if(railLastY!=y)
        {
            railStartY=railY;
            railLastY=y;
            railTime=clock;
        }
        float t=railStartY==y?1:Phase(railTime,0,158);
        float q=t*t*(3-2*t);
        railY=railStartY+(y-railStartY)*q;
        float half=(wide?14:11)+4*t*(1-t)*Math.Min(12,Math.Abs(y-railStartY)*.18f);
        using(var brush=new Pen(Ink(Accent),3))
        {
            brush.StartCap=brush.EndCap=LineCap.Round;
            int x=1063;
            g.DrawLine(brush,x,railY-half,x,railY+half);
        }
    }

    private void ToggleThumb(float x,float y,float size,float distance,float amount,bool enabled=true)
    {
        // The leading edge moves ahead of the back of the switch.
        float stretch=amount*(1-amount)*12;
        float left=x+distance*amount-stretch*.5f;
        Box(left,y,size+stretch,size,enabled?White:Dim,size*.5f);
        if(amount<=.35f || !enabled)return;
        float t=(amount-.35f)/.65f;
        float midX=left+(size+stretch)*.5f,midY=y+size*.5f;
        float a=Math.Min(1,t*3),b=Math.Max(0,(t-.333f)*1.5f);
        using(var pen=new Pen(Ink(Blend(White,Primary,t)),1.8f))
        {
            pen.StartCap=pen.EndCap=LineCap.Round;
            g.DrawLine(pen,midX-4,midY,midX-4+3*a,midY+3*a);
            if(b>0)g.DrawLine(pen,midX-1,midY+3,midX-1+5*b,midY+3-6*b);
        }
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
        Box(x0,y,width,h,color,Math.Min(18,h/2),Blend(edge,Accent,.4f));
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
        arrangePhase=ArrangePhase();
        Rectangle area=Viewport;
        int w=(int)Math.Ceiling(area.Width*Scale),h=(int)Math.Ceiling(area.Height*Scale);
        if(arrangePhase<1 || FastPaint || DrawerMoving || Zoom!=DesiredZoom || HeldObject!=null || PreviewMessage!=null ||
           w<=0 || h<=0 || (long)w*h>4000000)
        {
            proofDirty=true;
            var saved=g.Save();
            g.SetClip(area,CombineMode.Intersect);
            draw();
            g.Restore(saved);
            return;
        }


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
                target.Clear(Color.Transparent);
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
        var origin=new[]{new PointF(area.Left,area.Top)};
        using(var transform=g.Transform)transform.TransformPoints(origin);
        g.ResetTransform();
        int ox=(int)Math.Round(origin[0].X),oy=(int)Math.Round(origin[0].Y);
        float t=previewIncoming && Zoom<=1.35f ? Phase(previewTime,0,turnAngle==0?165:250) : 1;
        if(t>=1)
        {
            g.DrawImageUnscaled(proof,ox,oy);
            previewIncoming=false;
            ForgetPrevious();
        }
        else
        {
            float rest=(1-t)*(1-t);
            if(previous!=null && turnAngle==0)
                using(var fade=new ImageAttributes())
                {
                    fade.SetColorMatrix(new ColorMatrix {Matrix33=rest});
                    g.DrawImage(previous,new Rectangle(ox,oy,previous.Width,previous.Height),0,0,
                        previous.Width,previous.Height,GraphicsUnit.Pixel,fade);
                }
            g.TranslateTransform(ox+w/2f,oy+h/2f);
            float scale=State.Roll?1:1-.017f*rest;
            if(turnAngle!=0)
            {
                g.RotateTransform(-turnAngle*rest);
                float from=oldRatio>0?Math.Min(w/oldRatio,h):h;
                float to=newRatio>0?Math.Min(w/newRatio,h):h;
                scale=1+rest*(from/(turnAngle%180==0?to:to*newRatio)-1);
            }
            int sw=Math.Max(1,(int)Math.Round(w*scale)),sh=Math.Max(1,(int)Math.Round(h*scale));
            g.InterpolationMode=InterpolationMode.Bilinear;
            using(var attr=new ImageAttributes())
            {
                attr.SetColorMatrix(new ColorMatrix {Matrix33=turnAngle==0?1-rest:1});
                g.DrawImage(proof,new Rectangle(-sw/2,-sh/2,sw,sh),0,0,w,h,GraphicsUnit.Pixel,attr);
            }
        }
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
        int age=unchecked(clock-statusTime);
        if(Still || age<0 || age>=930)return;
        // Hold the completed tick without repainting a static button.
        Wake(age>=255 && age<728?744-age:16);
        float t=age/930f;
        float alpha=Math.Min(1,Math.Min(t*10,(1-t)*5));
        float a=Math.Min(1,t*8),b=Math.Max(0,Math.Min(1,(t-.125f)*7));
        float cx=x+width/2f-69,cy=y+22;
        // The confirmation is visual only, the button can be clicked again.
        using(var fill=new SolidBrush(Color.FromArgb((int)(255*alpha),Ink(Primary))))
            g.FillRectangle(fill,x+6,y+5,width-12,34);
        if(alpha>.45f)Label("Сохранено",x+37,y+22,width-37,16,White,true,true);
        using(var pen=new Pen(Color.FromArgb((int)(255*alpha),Color.White),2.6f))
        {
            pen.StartCap=pen.EndCap=LineCap.Round;
            g.DrawLine(pen,cx-10,cy,cx-10+7*a,cy+7*a);
            if(b>0)g.DrawLine(pen,cx-3,cy+7,cx-3+14*b,cy+7-14*b);
        }
    }
}
