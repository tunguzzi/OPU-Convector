using System;
using System.IO;
using System.Drawing;
using System.Drawing.Imaging;
using System.Linq;
using System.Windows.Forms;

internal class Screen95
{
    static void Check(bool ok,string label){if(!ok)throw new Exception(label);}
    static void Shot(WorkspaceView ui,string name)
    {
        using(var image=new Bitmap(1440,810,PixelFormat.Format32bppPArgb))
        {
            using(var g=Graphics.FromImage(image))ui.Draw(g,1440,810);
            image.Save(name+".png",ImageFormat.Png);
        }
        foreach(var id in new[]{"undo","add","quantity","dpi","compare","card","job","restore"})Check(!ui.Areas.ContainsKey(id),id);
        foreach(var id in new[]{"drawer","ink","rotate","preset","scan","save","clear","file0"})Check(ui.Areas.ContainsKey(id),id);
        Check(ui.Areas["file0"].Left>ui.Viewport.Right,"list");
        foreach(var pair in ui.Areas){
            var r=pair.Value;
            Check(ui.Hit(new Point(r.Left+r.Width/2,r.Top+r.Height/2))==pair.Key,"overlap "+pair.Key);
        }
        Check(!ui.Animating,"minimal motion");
    }
    [STAThread] public static void Main()
    {
        Application.EnableVisualStyles();
        foreach(bool wide in new[]{false,true})
        {
            var ui=new WorkspaceView{MotionEnabled=false};
            ui.State.Wide=wide;
            int n=wide?1:3;
            for(int i=0;i<n;i++)
            {
                string name=wide?"banner.tif":"poster"+(i+1)+".tif";
                var f=new Input{FilePath=name,Origin=name,Type="TIFF",TotalPages=1,Pages=new[]{0},Size=(new FileInfo(name).Length/1048576d).ToString("0.##")+" МБ",Color="RGB",Detail=wide?"1500 × 1000 px":"680 × 960 px"};
                ui.State.Files.Add(f);
                ui.State.Select(i);
                using(var bitmap=new Bitmap(name))
                {
                    ui.Preview=bitmap;ui.SourceKey=name;ui.NewPreview();ui.Preview=null;
                }
            }
            ui.State.Select(0);
            if(wide)
            {
                ui.State.Setup["tiles"]=1;
                ui.State.Setup["overlap"]=50;
                ui.State.Paper=-1;ui.State.CustomWidth=3000;ui.State.CustomHeight=2000;
                ui.RememberSize(new Target(ui.MeasurementKey+",0,0,3000,2000"));
                ui.Targets.Add(new Target("t,0,0,1550,2000,50,0"));
                ui.Targets.Add(new Target("t,1500,0,1500,2000,0,0"));
            }
            else ui.State.Paper=9;
            ui.PaperWidth=wide?3000:210;ui.PaperHeight=wide?2000:297;
            ui.Dimensions=ui.PaperWidth+" × "+ui.PaperHeight+" мм";
            ui.Density=wide?"13 DPI":"82 DPI";ui.Warning="Проверьте разрешение";
            ui.Preview=new Bitmap(ui.State.Current.Name);ui.SourceKey=ui.State.Current.Name;ui.NewPreview();
            ui.Enter();
            Shot(ui,wide?"Wide95":"Digital95");
            Check(ui.Areas.ContainsKey("drop")!=wide,"drop target");
            ui.Folded=true;
            Shot(ui,wide?"WideFold95":"DigitalFold95");
            Check(!ui.Areas.ContainsKey("width") && ui.Viewport.Height>500,"drawer");
            using(var shelf=new ToolShelf(ui.State,ui.Primary,ui.Accent))
            {
                foreach(Control tile in shelf.Controls)
                    Check(!new[]{"Карточка заказа","Открыть заказ","Сохранить заказ","Сравнить с результатом","Проверить макеты"}.Contains(tile.AccessibleName),"hidden");
            }
            ui.Preview.Dispose();ui.ReleaseResources();
        }
        Console.WriteLine("OK viewport, drawer, click targets and tool shelf");
    }
}
