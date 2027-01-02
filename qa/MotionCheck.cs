// Compile with the app sources and resources using -main:MotionCheck. No
// desktop or application worker is needed. All snapshots stay in memory.
using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Threading;

internal static class MotionCheck
{
    static WorkspaceView ui;
    static Bitmap shot;

    static void Draw(bool partial)
    {
        using(var g=Graphics.FromImage(shot))
            ui.Draw(g,shot.Width,shot.Height,partial?ui.FrameBounds:Rectangle.Empty);
    }

    static byte[] Snapshot()
    {
        using(var bytes=new MemoryStream())
        {
            shot.Save(bytes,ImageFormat.Png);
            return bytes.ToArray();
        }
    }

    static void Frames(string id)
    {
        Draw(false);
        var hits=ui.Areas.ToDictionary(k=>k.Key,k=>k.Value);
        int start=Environment.TickCount;
        int frames=0,partial=0;
        while(ui.Animating)
        {
            if(unchecked(Environment.TickCount-start)>5000)throw new Exception("Animation did not stop: "+id);
            if(ui.FrameBounds.Width<shot.Width || ui.FrameBounds.Height<shot.Height)partial++;
            Thread.Sleep(ui.FrameInterval);
            Draw(true);
            frames++;
        }
        if(hits.Count!=ui.Areas.Count || hits.Any(k=>!ui.Areas.ContainsKey(k.Key) || ui.Areas[k.Key]!=k.Value))
            throw new Exception("Hit map changed: "+id);
        var after=Snapshot();
        Draw(false);
        if(ui.Animating || !after.SequenceEqual(Snapshot()))throw new Exception("Partial redraw mismatch: "+id);
        if(id=="tools" && partial==0)throw new Exception("Header animation repainted the whole window");
        Console.WriteLine("{0}: {1} frames, {2} partial",id,frames,partial);
    }

    [STAThread]
    public static void Main()
    {
        foreach(bool wide in new bool[]{false,true})
        using(shot=new Bitmap(wide?1372:1412,wide?913:755))
        {
            ui=new WorkspaceView{MotionEnabled=true};
            ui.State.Wide=wide;
            ui.Enter();
            Frames(wide?"wide":"digital");
            ui.Hover=wide?"wide":"digital"; Frames("header");
            ui.Hover="drop"; Frames("hover");
            ui.Hover=""; Frames("leave");
            ui.Hover="merge";ui.State.Merge=false; Frames("off");
            ui.State.Merge=true; Frames("on");
            ui.Hover="";
            for(int i=0;i<6;i++)ui.State.Files.Add(new Input{FilePath="name"+i+".pdf",Origin="name"+i+".pdf",
                Type="PDF",Pages=new int[]{0,1},Color="CMYK",TotalPages=2,Size="1.5 MB"});
            ui.State.Select(0);
            using(ui.Preview=new Bitmap(400,200))
            {
                using(var g=Graphics.FromImage(ui.Preview))g.Clear(Color.White);
                ui.PaperWidth=400;ui.PaperHeight=200;
                ui.SourceKey="first";ui.NewPreview();Frames("file");
                ui.State.Page=1;ui.SourceKey="second";ui.NewPreview();Frames("page");
                ui.State.Files[0]=ui.State.Current.Rotated(ui.State.Page,90);
                ui.NewPreview();Frames("rotate");
                ui.State.Select(5); Frames("selection");
                if(wide)
                {
                    ui.State.Roll=true;ui.SourceKey="roll";
                    var key="p"+ui.State.Current.Id+"_0";
                    ui.Targets.Add(new Target(key+",200,0,200,200,170"));
                    ui.NewPreview();Frames("roll");
                    ui.BeginArrange();
                    ui.Targets=new System.Collections.Generic.List<Target>{new Target(key+",0,0,200,200,170")};
                    ui.NewPreview();Frames("auto");
                    if(ui.ActiveTarget.Dpi!=170 || ui.ActiveTarget.Bounds.Left>=ui.Board.Left+ui.Board.Width/2)
                        throw new Exception("Stale roll position");
                }
                ui.Hover="tools";Frames("tools");
                ui.Status="Сохранено  ·  7";Frames("success");
                ui.CanCancel=ui.Busy=true;
                ui.Fraction=0;Draw(false);Thread.Sleep(240);Draw(true);
                if(!ui.Animating || ui.FrameInterval!=40)throw new Exception("Busy timer "+ui.FrameInterval+" "+ui.FrameBounds);
                ui.MotionEnabled=false;ui.Hover="save";
                ui.FocusZoom(2f,PointF.Empty);Draw(false);
                if(ui.Animating || ui.Zoom!=2)throw new Exception("Reduced motion failed");
            }
            ui.ReleaseResources();
        }
    }
}
