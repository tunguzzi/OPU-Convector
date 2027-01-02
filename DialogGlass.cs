using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Runtime.InteropServices;
using System.Windows.Forms;

// Dark caption where the compositor supports it. Older Windows versions ignore
// these attributes. Artwork, text and child controls always remain opaque.
internal static class DialogGlass
{
    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr window,int attribute,ref int value,int bytes);

    internal static void SetFrame(Form form)
    {
        if(Environment.OSVersion.Platform!=PlatformID.Win32NT || SystemInformation.HighContrast)return;
        try
        {
            int dark=1,round=2;
            if(DwmSetWindowAttribute(form.Handle,20,ref dark,4)!=0)
                DwmSetWindowAttribute(form.Handle,19,ref dark,4);
            DwmSetWindowAttribute(form.Handle,33,ref round,4);
        }
        catch(DllNotFoundException){}
        catch(EntryPointNotFoundException){}
    }
    internal static Color Tint(Color from,Color to,float t)
    {
        t=Math.Max(0,Math.Min(1,t));
        return Color.FromArgb((int)(from.R+(to.R-from.R)*t),
            (int)(from.G+(to.G-from.G)*t),(int)(from.B+(to.B-from.B)*t));
    }
    internal static void Surface(Graphics g,Rectangle bounds,Color fill,Color edge,int radius)
    {
        if(bounds.Width<3 || bounds.Height<3)return;
        int d=Math.Min(Math.Min(bounds.Width-1,bounds.Height-1),radius*2);
        var smoothing=g.SmoothingMode;
        g.SmoothingMode=SmoothingMode.AntiAlias;
        using(var path=new GraphicsPath())
        using(var pen=new Pen(edge))
        using(var brush=new LinearGradientBrush(bounds,Tint(fill,Color.White,.075f),Tint(fill,Color.Black,.09f),90f))
        {
            path.AddArc(bounds.Left,bounds.Top,d,d,180,90);
            path.AddArc(bounds.Right-1-d,bounds.Top,d,d,270,90);
            path.AddArc(bounds.Right-1-d,bounds.Bottom-1-d,d,d,0,90);
            path.AddArc(bounds.Left,bounds.Bottom-1-d,d,d,90,90);
            path.CloseFigure();
            g.FillPath(brush,path);
            g.DrawPath(pen,path);
        }
        g.SmoothingMode=smoothing;
    }
}

// Keep native checkbox behavior and keyboard access. A small filled check
// stays readable on dark surfaces, including temporarily disabled options.
internal sealed class DialogCheck : CheckBox
{
    readonly Color tint;
    bool hover;
    internal DialogCheck(int primary)
    {
        tint=WorkspaceView.Ink(primary);
        SetStyle(ControlStyles.UserPaint|ControlStyles.OptimizedDoubleBuffer|ControlStyles.AllPaintingInWmPaint,true);
    }
    protected override void OnMouseEnter(EventArgs e){base.OnMouseEnter(e);hover=true;Invalidate();}
    protected override void OnMouseLeave(EventArgs e){base.OnMouseLeave(e);hover=false;Invalidate();}
    protected override void OnPaint(PaintEventArgs e)
    {
        var g=e.Graphics;
        g.Clear(BackColor);
        var r=new Rectangle(1,(Height-18)/2,18,18);
        var fg=Enabled?ForeColor:WorkspaceView.Ink(WorkspaceView.Dim);
        var fill=Checked && Enabled?tint:WorkspaceView.Ink(WorkspaceView.Raised);
        float light=Focused && ShowFocusCues?.85f:hover && Enabled?.65f:.34f;
        DialogGlass.Surface(g,r,fill,DialogGlass.Tint(fill,Color.White,light),5);
        if(Checked)
        {
            g.SmoothingMode=SmoothingMode.AntiAlias;
            using(var line=new Pen(fg,1.9f))
                g.DrawLines(line,new[]{new Point(5,r.Top+9),new Point(9,r.Top+13),new Point(15,r.Top+5)});
        }
        TextRenderer.DrawText(g,Text,Font,new Rectangle(24,0,Width-24,Height),fg,
            TextFormatFlags.VerticalCenter|TextFormatFlags.SingleLine|TextFormatFlags.NoPrefix|TextFormatFlags.EndEllipsis);
    }
}

internal sealed class DialogAction : Button
{
    readonly Timer hover=new Timer{Interval=16};
    int started;
    float level,from,goal;
    bool down;
    internal DialogAction()
    {
        SetStyle(ControlStyles.UserPaint|ControlStyles.OptimizedDoubleBuffer|ControlStyles.AllPaintingInWmPaint,true);
        hover.Tick+=(s,e)=>{
            float t=Math.Min(1,unchecked(Environment.TickCount-started)/115f);
            level=goal+(from-goal)*(1-t)*(1-t);
            if(t>=1)hover.Stop();
            Invalidate();
        };
    }
    void Light(float target)
    {
        if(hover==null || IsDisposed)return;
        goal=target;
        from=level;
        started=Environment.TickCount;
        hover.Stop();
        if(from!=goal && WorkspaceView.MotionAllowed())hover.Start();
        else {level=goal;Invalidate();}
    }
    protected override void OnMouseEnter(EventArgs e){base.OnMouseEnter(e);Light(1);}
    protected override void OnMouseLeave(EventArgs e){base.OnMouseLeave(e);Light(0);}
    protected override void OnMouseDown(MouseEventArgs e)
    {
        base.OnMouseDown(e);
        if(e.Button==MouseButtons.Left){down=true;Invalidate();}
    }
    protected override void OnMouseCaptureChanged(EventArgs e)
    {
        base.OnMouseCaptureChanged(e);
        if(!Capture){down=false;Invalidate();}
    }
    protected override void OnMouseUp(MouseEventArgs e){down=false;Invalidate();base.OnMouseUp(e);}
    protected override void OnEnabledChanged(EventArgs e)
    {
        base.OnEnabledChanged(e);
        if(!Enabled){down=false;Light(0);}
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        var g=e.Graphics;
        g.Clear(Parent==null?WorkspaceView.Ink(WorkspaceView.Canvas):Parent.BackColor);
        var r=ClientRectangle;
        if(down)r.Inflate(-1,-1);
        Color fill=Enabled?DialogGlass.Tint(BackColor,down?Color.Black:Color.White,down?.15f:level*.11f)
                          :WorkspaceView.Ink(WorkspaceView.Panel);
        var edge=DialogGlass.Tint(fill,Color.White,Focused && ShowFocusCues?.78f:.14f+.19f*level);
        DialogGlass.Surface(g,r,fill,edge,11);
        TextRenderer.DrawText(g,Text,Font,r,Enabled?ForeColor:WorkspaceView.Ink(WorkspaceView.Dim),
            TextFormatFlags.HorizontalCenter|TextFormatFlags.VerticalCenter|TextFormatFlags.SingleLine|
            TextFormatFlags.NoPrefix|TextFormatFlags.EndEllipsis);
    }
    protected override void Dispose(bool disposing)
    {
        if(disposing)hover.Dispose();
        base.Dispose(disposing);
    }
}
