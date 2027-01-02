using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Windows.Forms;

// A normal WinForms double buffer drops the alpha channel on some drivers.
// Send explicitly premultiplied pixels to the extended DWM frame instead.
internal sealed partial class MainWindow
{
    [StructLayout(LayoutKind.Sequential)]
    struct Margins { public int Left,Right,Top,Bottom; }
    [StructLayout(LayoutKind.Sequential)]
    struct DibHeader
    {
        public int Size,Width,Height;
        public short Planes,Bits;
        public int Compression,Bytes,X,Y,Used,Important;
    }

    [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr hwnd,int attr,ref int value,int size);
    [DllImport("dwmapi.dll")] static extern int DwmExtendFrameIntoClientArea(IntPtr hwnd,ref Margins margins);
    [DllImport("gdi32.dll")] static extern int SetDIBitsToDevice(IntPtr dc,int x,int y,int width,int height,
        int sourceX,int sourceY,int start,int rows,IntPtr data,ref DibHeader header,int usage);

    Bitmap surface;
    void ConfigureBackdrop()
    {
        if(Environment.OSVersion.Platform!=PlatformID.Win32NT || SystemInformation.HighContrast)return;
        DialogGlass.SetFrame(this);
        try
        {
            // DWMSBT_TRANSIENTWINDOW, available on Windows 11 22H2+.
            int kind=3;
            var margins=new Margins{Left=-1,Right=-1,Top=-1,Bottom=-1};
            if(DwmSetWindowAttribute(Handle,38,ref kind,4)!=0)return;
            if(DwmExtendFrameIntoClientArea(Handle,ref margins)!=0)return;
            ui.Acrylic=true;
            DoubleBuffered=false;
            SetStyle(ControlStyles.AllPaintingInWmPaint|ControlStyles.UserPaint,true);
        }
        catch(DllNotFoundException){}
        catch(EntryPointNotFoundException){}
    }
    protected override void OnPaintBackground(PaintEventArgs e)
    {
        if(!ui.Acrylic)base.OnPaintBackground(e);
    }
    void PaintSurface(PaintEventArgs e)
    {
        if(!ui.Acrylic){ui.Draw(e.Graphics,ClientSize.Width,ClientSize.Height,e.ClipRectangle);return;}
        bool resized=surface==null || surface.Size!=ClientSize;
        if(resized)
        {
            if(surface!=null)surface.Dispose();
            surface=new Bitmap(ClientSize.Width,ClientSize.Height,PixelFormat.Format32bppPArgb);
        }
        var rect=Rectangle.Intersect(ClientRectangle,e.ClipRectangle);
        if(rect.Width<=0 || rect.Height<=0)return;
        using(var target=Graphics.FromImage(surface))
            ui.Draw(target,surface.Width,surface.Height,resized?Rectangle.Empty:rect);
        // Keep the full stride; Windows clips the final copy to the update region.
        var data=surface.LockBits(ClientRectangle,ImageLockMode.ReadOnly,PixelFormat.Format32bppPArgb);
        int lines=0;
        try
        {
            var header=new DibHeader{Size=40,Width=surface.Width,Height=-surface.Height,Planes=1,Bits=32};
            IntPtr dc=e.Graphics.GetHdc();
            try {lines=SetDIBitsToDevice(dc,0,0,surface.Width,surface.Height,0,0,0,surface.Height,data.Scan0,ref header,0);}
            finally{e.Graphics.ReleaseHdc(dc);}
        }
        finally{surface.UnlockBits(data);}
        if(lines<=0)
        {
            ui.Acrylic=false;
            DoubleBuffered=true;
            var reset=new Margins();
            DwmExtendFrameIntoClientArea(Handle,ref reset);
            surface.Dispose();surface=null;
            Invalidate();
        }
    }
}
