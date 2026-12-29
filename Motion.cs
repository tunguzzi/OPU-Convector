using System;
using System.Drawing;
using System.Drawing.Drawing2D;

internal sealed partial class WorkspaceView
{
    // One paint clock. No queued transitions, timers, screen captures or
    // extra copies of the artwork. An idle window requests no more frames.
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
        float left=337+141*t;
        Box(left,132,132-7*t,44,Primary,9,Blend(Border,Accent,(float)Math.Sin(t*Math.PI)*.44f));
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
