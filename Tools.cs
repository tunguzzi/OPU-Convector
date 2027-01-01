using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;
using System.Threading.Tasks;
using System.Collections.Generic;
using System.Globalization;

internal sealed partial class MainWindow
{
    private async void OpenTools()
    {
        if(ui.Busy)return;
        string tool;
        ui.OpenChoice="tools";
        Invalidate();
        try
        {
          using(var panel=new ToolShelf(State,ui.Primary,ui.Accent))
          {
            if(panel.ShowDialog(this)!=DialogResult.OK)return;
            tool=panel.Result;
          }
        }
        finally{ui.OpenChoice="";Invalidate();}
        try
        {
            if(tool=="restore"){RestoreOrder();return;}
            if(tool=="report"){ShowBatchReport();return;}
            if(State.Current==null){PickFiles();return;}
            if(tool=="ink"){OpenInk();return;}
            if(tool=="job"){SaveOrder();return;}
            if(tool=="mixed"){OpenMixed();return;}
            if(tool=="duplex"){OpenPress(false);return;}
            if(tool=="scan" || tool=="compare"){await Inspect(tool);return;}
            Job job=State.Copy();
            var item=job.Current;
            string[] request;
            string name=Path.GetFileNameWithoutExtension(item.Name);
            string extra=null;
            string label;
            if(tool=="card" || tool=="map")
            {
                bool map=tool=="map";
                if(map && !job.Parts)
                {
                    if(job.Roll){MessageBox.Show(this,"Перейдите в «Макет» и задайте деление в «На части».",Text);return;}
                    Setup("tiles");
                    if(!State.Parts)return;
                    job=State.Copy();
                }
                string material="";
                int qty=1;
                if(!map)
                {
                    using(var details=new CardDialog(ui.Primary,(int)job.Setup["copies"]))
                    {
                        if(details.ShowDialog(this)!=DialogResult.OK)return;
                        material=details.Material.Text;
                        qty=(int)details.Run.Value;
                    }
                }
                label=map?"Карта сборки":"Карточка заказа";
                var args=new List<string>{"studio",tool,"",Processor.Encode(material),qty.ToString(),job.Options};
                if(map){args.Add(item.Serialize());args.Add(Processor.Encode(item.Name));}
                else
                {
                    var lines=job.Sources();
                    for(int i=0;i<lines.Length;i++){args.Add(lines[i]);args.Add(Processor.Encode(job.Files[i].Name));}
                }
                request=args.ToArray();
            }
            else
            {
                string[] titles=null;
                if(tool=="vdp")
                {
                    using(var pick=new OpenFileDialog{Title="Данные для персонализации",Filter="Таблицы|*.xlsx;*.xls;*.xlsm;*.xlx;*.csv;*.tsv"})
                    {
                        if(pick.ShowDialog(this)!=DialogResult.OK)return;
                        extra=pick.FileName;
                    }
                    ui.Busy=true;
                    try{titles=await ProcessJob(new[]{"studio","headers",Processor.Encode(extra)},"Читаю таблицу");}
                    finally{ui.Busy=false;Invalidate();}
                }
                using(var dialog=new ArtworkDialog(job,processor,ui.Primary,extra,titles))
                {
                    if(dialog.ShowDialog(this)!=DialogResult.OK || dialog.Output==null)return;
                    request=dialog.Output;
                }
                label=tool=="vdp"?"Персонализация":"Вылеты";
            }
            string destination;
            using(var save=new SaveFileDialog {Title=label,Filter="PDF|*.pdf",DefaultExt="pdf",FileName=name+"_"+label.ToLower().Replace(" ","_")+".pdf"})
            {
                if(save.ShowDialog(this)!=DialogResult.OK)return;
                destination=save.FileName;
            }
            if(State.Files.Concat(otherJob.Files).SelectMany(f=>new[]{f.FilePath,f.Origin}).Concat(new[]{extra})
                .Any(path=>string.Equals(destination,path,StringComparison.OrdinalIgnoreCase)))
                throw new IOException("Выберите другое имя, чтобы сохранить исходный файл.");
            request[tool=="map"||tool=="card"?2:request.Length-1]=Processor.Encode(destination);
            ui.Busy=true;
            try
            {
                var response=await ProcessJob(request,label);
                ui.Status=(tool=="vdp"?"Страниц · "+response[0]+"    ":"Сохранено  ·  ")+Path.GetFileName(destination);
            }
            finally{ui.Busy=false;Invalidate();}
        }
        catch(OperationCanceledException){ui.Status="Операция отменена";Invalidate();}
        catch(Exception ex){MessageBox.Show(this,ex.Message,"Инструменты",MessageBoxButtons.OK,MessageBoxIcon.Information);}
    }
}

internal class ToolShelf:PrintDialog
{
    internal string Result;
    int count,accent;
    bool available;
    internal ToolShelf(Job state,int primary,int tint):base("Инструменты",848,570,primary)
    {
        accent=tint;
        available=state.Current!=null;
        var title=Caption(state.Wide?"Широкоформатная печать":"Цифровая печать",25,21,518,true);
        title.Font=new Font(Font.FontFamily,22,FontStyle.Bold,GraphicsUnit.Pixel);
        var mode=Caption(state.Wide?"Макет  /  Рулон":"Konica Minolta AccurioPrint C4065",507,23,313);
        mode.TextAlign=ContentAlignment.MiddleRight;
        mode.ForeColor=WorkspaceView.Ink(tint);
        Tile("ink","Тонер и каналы","Карта покрытия CMYK и коррекция");
        Tile("scan","Проверить макеты","Найти проблему на странице");
        if(state.Wide)
        {
            Tile("map","Карта сборки","Схема стыков и размеры частей");
            Tile("bleed","Вылет по контуру","Продлить край фигурного макета");
        }
        else
        {
            Tile("mixed","Разные макеты на листе","Свой размер и тираж для каждого");
            Tile("duplex","Лицо и оборот","Совмещение и поправка смещения");
            Tile("vdp","Персонализация","Имена и данные из таблицы");
            Tile("bleed","Восстановить вылеты","Зеркальное продолжение краёв");
        }
        Tile("compare","Сравнить с результатом","Две страницы в одном масштабе");
        Tile("card","Карточка заказа","Материал, тираж и параметры в PDF");
        Tile("job","Сохранить заказ","Настройки без исходных файлов");
        Tile("restore","Открыть заказ","Восстановить раскладку из файла");
        int bottom=74+(count/2)*80;
        var report=ActionButton("Отчёт обработки",24,bottom+4,209,DialogResult.OK);
        report.Click+=(s,e)=>Result="report";
        Caption(available?"":"Добавьте макеты, чтобы начать",255,bottom+10,383);
        CancelButton=ActionButton("Закрыть",670,bottom+4,154,DialogResult.Cancel);
        ClientSize=new Size(848,bottom+68);
        AutoScroll=true;AutoScrollMinSize=ClientSize;
        var bounds=Screen.FromPoint(Cursor.Position).WorkingArea;
        ClientSize=new Size(Math.Min(848,bounds.Width-22),Math.Min(ClientSize.Height,bounds.Height-60));
    }
    void Tile(string id,string label,string desc)
    {
        int i=count++;
        var tile=new ToolTile(id,label,desc,accent){Left=24+i%2*405,Top=68+i/2*80,
            Width=395,Height=70,Enabled=available||id=="restore",TabIndex=i};
        tile.Click+=(s,e)=>{Result=id;DialogResult=DialogResult.OK;};
        Controls.Add(tile);
    }
}

internal sealed class ToolTile:Button
{
    readonly string id,label,desc;
    readonly Color tint;
    readonly Font bold,small;
    readonly Timer fade=new Timer{Interval=16};
    bool over,down;
    float level;
    internal ToolTile(string key,string title,string hint,int accent)
    {
        id=key;label=title;desc=hint;tint=WorkspaceView.Ink(accent);
        AccessibleName=title;AccessibleDescription=hint;
        bold=new Font(SystemFonts.MessageBoxFont.FontFamily,17,FontStyle.Bold,GraphicsUnit.Pixel);
        small=new Font(bold.FontFamily,14,FontStyle.Regular,GraphicsUnit.Pixel);
        SetStyle(ControlStyles.UserPaint|ControlStyles.OptimizedDoubleBuffer|ControlStyles.AllPaintingInWmPaint,true);
        Cursor=Cursors.Hand;
        fade.Tick+=(s,e)=>{
            float goal=over||Focused?1:0;
            level+=(goal-level)*.39f;
            if(Math.Abs(level-goal)<.025){level=goal;fade.Stop();}
            Invalidate();
        };
        bool animate=WorkspaceView.MotionAllowed();
        Action highlight=()=>{
            float target=over||Focused?1:0;
            if(animate && target!=level)fade.Start();
            else {level=target;Invalidate();}
        };
        MouseEnter+=(s,e)=>{over=true;highlight();};
        MouseLeave+=(s,e)=>{down=over=false;highlight();};
        GotFocus+=(s,e)=>highlight();LostFocus+=(s,e)=>highlight();
        MouseDown+=(s,e)=>{down=true;Invalidate();};MouseUp+=(s,e)=>{down=false;Invalidate();};
    }
    protected override void Dispose(bool disposing)
    {
        if(disposing){fade.Dispose();bold.Dispose();small.Dispose();}
        base.Dispose(disposing);
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        var g=e.Graphics;g.SmoothingMode=SmoothingMode.AntiAlias;
        g.Clear(Parent.BackColor);
        if(down)g.TranslateTransform(0,1);
        using(var path=new GraphicsPath())
        using(var baseFill=new SolidBrush(WorkspaceView.Ink(0x383739)))
        using(var glow=new SolidBrush(Color.FromArgb((int)(level*29),tint)))
        using(var edge=new Pen(Color.FromArgb(42+(int)(level*155),tint)))
        {
            int w=Width-18,h=Height-19;
            path.AddArc(1,1,16,16,180,90);path.AddArc(w,1,16,16,270,90);
            path.AddArc(w,h,16,16,0,90);path.AddArc(1,h,16,16,90,90);path.CloseFigure();
            g.FillPath(baseFill,path);g.FillPath(glow,path);g.DrawPath(edge,path);
        }
        var color=Enabled?tint:Color.Gray;
        using(var pen=new Pen(color,1.8f))
        {
            pen.LineJoin=LineJoin.Round;
            g.TranslateTransform(20,22);
            switch(id)
            {
                case "ink":g.DrawEllipse(pen,0,9,16,16);g.DrawEllipse(pen,10,9,16,16);g.DrawEllipse(pen,5,0,16,16);break;
                case "scan":g.DrawEllipse(pen,1,0,19,19);g.DrawLine(pen,17,17,25,25);g.DrawLines(pen,new[]{new Point(5,9),new Point(9,13),new Point(15,6)});break;
                case "map":case "mixed":g.DrawRectangle(pen,0,2,25,21);g.DrawLine(pen,10,2,10,23);g.DrawLine(pen,10,14,25,14);break;
                case "duplex":case "compare":g.DrawRectangle(pen,0,0,18,19);g.DrawRectangle(pen,8,7,17,18);break;
                case "bleed":g.DrawEllipse(pen,5,5,16,16);pen.DashStyle=DashStyle.Dash;g.DrawEllipse(pen,0,0,26,26);pen.DashStyle=DashStyle.Solid;break;
                case "restore":g.DrawLines(pen,new[]{new Point(0,23),new Point(0,3),new Point(9,3),new Point(12,7),new Point(24,7),new Point(24,23),new Point(0,23)});break;
                case "vdp":g.DrawEllipse(pen,8,0,10,10);g.DrawArc(pen,2,13,22,20,180,180);break;
                default:g.DrawRectangle(pen,3,0,20,25);for(int y=7;y<=19;y+=6)g.DrawLine(pen,7,y,19,y);break;
            }
            g.ResetTransform();
            int a=Width-27+(int)(4*level);
            g.DrawLines(pen,new[]{new Point(a,30),new Point(a+5,35),new Point(a,40)});
        }
        TextRenderer.DrawText(g,label,bold,new Point(60,12),Enabled?Color.White:Color.Gray);
        TextRenderer.DrawText(g,desc,small,new Point(60,38),Enabled?WorkspaceView.Ink(0xc9c5cb):Color.Gray);
    }
}

internal sealed class CardDialog:PrintDialog
{
    internal TextBox Material;
    internal NumericUpDown Run;
    internal CardDialog(int primary,int run):base("Карточка заказа",550,253,primary)
    {
        Caption("Материал",22,20,310,true);Caption("Тираж по заявке",351,20,175,true);
        Material=new TextBox{Left=22,Top=54,Width=305,MaxLength=120,BackColor=WorkspaceView.Ink(WorkspaceView.Raised),ForeColor=Color.White};
        Run=new NumericUpDown{Left=353,Top=54,Width=175,Minimum=1,Maximum=100000000,Value=Math.Max(1,run),BackColor=Material.BackColor,ForeColor=Color.White};
        Controls.AddRange(new Control[]{Material,Run});
        Caption("Количество в карточке не меняет тираж в программе.\nБудут включены все файлы текущего раздела.",22,94,506).Height=62;
        CancelButton=ActionButton("Отмена",22,186,142,DialogResult.Cancel);
        AcceptButton=ActionButton("Сохранить PDF",313,186,215,DialogResult.OK);
    }
}

