using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.Windows.Forms;

internal sealed partial class WorkspaceView
{
    internal bool Advanced,HideEye,HideHem,HideCut,FastPaint;
    internal string Editing;
    internal decimal DraftOther;
    private readonly Dictionary<string,SizeF> measured=new Dictionary<string,SizeF>();
    internal string MeasurementKey { get {
        return State.Current==null?"":"d"+State.Current.Id+"_"+State.Current.Pages[State.Page];
    }}
    internal void RememberSize(Target t)
    {
        measured[t.Key]=new SizeF(t.W,t.H);
    }
    internal SizeF Original
    {
        get
        {
            SizeF value;
            if(!measured.TryGetValue(MeasurementKey,out value)) return SizeF.Empty;
            return State.Angle%180==0?value:new SizeF(value.Height,value.Width);
        }
    }
    internal decimal ValueFor(string field)
    {
        bool width=field=="width";
        if(State.Paper!=0)return width?State.Width:State.Height;
        var source=Original;
        if(!source.IsEmpty)return (decimal)(width?source.Width:source.Height);
        return State.Current==null ? (width?State.CustomWidth:State.CustomHeight) : 0;
    }
    private void DimensionField(string id,int x,int y,int w,int h)
    {
        Area(id,x,y,w,h);
        bool edit=Editing==id;
        Box(x,y,w,h,Low,7,edit?Accent:Blend(Edge,Accent,Light(id)));
        decimal v=!edit && Editing!=null && DraftOther>0 ? DraftOther : ValueFor(id);
        if(!edit)Label(v==0?"—":v.ToString("0.##"),x+2,y+h/2,w-4,15,v>0?Text:Dim,false,true);
    }
    private void SizeIcon(string id,int x,int y,int w,int h)
    {
        bool locked=id=="lock" && State.Setup.On("ratioLock");
        Area(id,x,y,w,h);
        Box(x,y,w,h,locked?Primary:Raised,7,Blend(locked?Border:Edge,Accent,Light(id)));
        int cx=x+w/2,cy=y+h/2;
        using(var pen=new Pen(Ink(locked?White:Quiet),1.6f))
        {
            if(id=="lock")
            {
                g.DrawRectangle(pen,cx-7,cy-1,14,10);
                g.DrawArc(pen,cx-5,cy-10,10,10,180,180);
                Line(White,1.5f,cx-5,cy-5,cx-5,cy-1);
                if(locked)Line(White,1.5f,cx+5,cy-5,cx+5,cy-1);
                Line(Quiet,1.6f,cx,cy+3,cx,cy+5);
            }
            else if(id=="original")
            {
                g.DrawArc(pen,cx-8,cy-8,16,16,211,291);
                Line(Quiet,1.7f,cx-8,cy-10,cx-8,cy-3,cx-1,cy-3);
            }
            else
            {
                Line(Quiet,1.6f,cx-8,cy-4,cx+8,cy-4,cx+4,cy-8);
                Line(Quiet,1.6f,cx+8,cy+4,cx-8,cy+4,cx-4,cy+8);
            }
        }
    }
    private void DimensionRow(int x,int y,int w,int h)
    {
        int button=State.Wide?36:32, gap=5;
        int field=(w-button*3-gap*4)/2;
        Label("Ширина, мм",x,y-16,field+10,14,Quiet);
        Label("Высота, мм",x+field+button+2*gap,y-16,field+10,14,Quiet);
        DimensionField("width",x,y,field,h);
        x+=field+gap;
        SizeIcon("lock",x,y,button,h);
        x+=button+gap;
        DimensionField("height",x,y,field,h);
        SizeIcon("swap",x+field+gap,y,button,h);
        SizeIcon("original",x+field+button+2*gap,y,button,h);
    }
    private void LayerRow(string key,string name,string value,int y,bool hidden)
    {
        string id="view"+key;
        Area(id,1088,y-18,35,36);
        int color=Blend(hidden?Dim:Accent,Text,Light(id));
        using(var pen=new Pen(Ink(color),1.6f))
        {
            g.DrawBezier(pen,1094,y,1100,y-10,1110,y-10,1116,y);
            g.DrawBezier(pen,1094,y,1100,y+10,1110,y+10,1116,y);
            g.DrawEllipse(pen,1102,y-3,6,6);
        }
        if(hidden)Line(color,2,1095,y-10,1115,y+10);
        Label(name,1127,y,98,15,Quiet);
        Area(key,1221,y-18,187,36);
        Box(1221,y-18,187,36,Low,7,Blend(Edge,Accent,Light(key)));
        Label(value,1229,y,155,15,Text);
        Line(Quiet,1.5f,1387,y-5,1392,y,1387,y+5);
    }
    private void SizeSidebar()
    {
        string format=State.OutputFormat;
        var c=State.Setup;
        var hem=c["hemL"]+c["hemT"]+c["hemR"]+c["hemB"];
        SideChoice("format","Формат",format,196,!State.PdfOnly);
        DimensionRow(1091,248,317,37);
        SideChoice("fit","Размещение",Job.Placement[State.Fit],314);
        Line(Edge,1,1091,347,1406,347);
        Label("Разметка",1091,371,145,18,Text,true);
        Label("Видимость в окне",1230,371,180,13,Dim,false,true);
        int style=(int)c["cutStyle"];
        LayerRow("cutset","Рез",State.Cut?(style==2?"По контуру":style==1?"Сплошная":"Пунктирная"):
            c.On("marks")?"Угловые метки":"Нет",413,HideCut);
        bool equal=c["hemL"]==c["hemR"] && c["hemL"]==c["hemT"] && c["hemL"]==c["hemB"];
        LayerRow("hem","Подгиб",hem==0?"Нет":equal?"По "+c["hemL"].ToString("0.##")+" мм":"По сторонам",458,HideHem);
        LayerRow("eye","Люверсы",c.On("eyes")?"Ø 6 мм":"Нет",503,HideEye);
        SideChoice("tiles","На части",State.Parts?"Нахлёст "+c["overlap"]+" мм":"Нет",548,!State.Roll);
        Line(Edge,1,1091,579,1406,579);
        Area("advanced",1089,582,322,37);
        Label("Дополнительно",1091,601,205,16,Blend(Quiet,Accent,Light("advanced")),true);
        int delta=Advanced?-3:3;
        Line(Quiet,1.7f,1383,601-delta,1389,601+delta,1395,601-delta);
        if(Advanced)
        {
            SideChoice("color","Цвет",format=="PNG"?"RGB":Job.Colors[State.Color],639,format!="PNG");
            SideChoice("quality","Сжатие",format=="JPEG" && State.Quality==0?"Минимальное":Job.Compression[format=="PNG"?0:State.Quality],681,format!="PNG");
        }
        else
        {
            string model=format=="PNG"?"RGB":Job.Colors[State.Color];
            string q=format=="JPEG" && State.Quality==0?"Минимальное":Job.Compression[format=="PNG"?0:State.Quality];
            Label(model+"   ·   "+q,1091,633,317,14,Dim);
            if(HideCut||HideHem||HideEye)Label("Часть разметки скрыта в окне",1091,675,319,14,Accent);
            else if(State.Roll) Label("Деление доступно во вкладке «Макет»",1091,675,318,13,Dim);
            else if(c.On("eyes"))Label("Метки можно перетаскивать мышью",1091,675,318,14,Dim);
        }
    }
}
internal sealed partial class MainWindow
{
    private TextBox edit;
    private decimal editW,editH;
    private void BeginSize(string id)
    {
        Rectangle r;
        if(!ui.Areas.TryGetValue(id,out r))return;
        editW=ui.ValueFor("width");editH=ui.ValueFor("height");
        ui.Editing=id;
        var box=new TextBox{BorderStyle=BorderStyle.None,MaxLength=12,BackColor=WorkspaceView.Ink(WorkspaceView.Low),
            ForeColor=Color.White,Font=new Font(SystemFonts.MessageBoxFont.FontFamily,Math.Max(11,15*ui.Scale),FontStyle.Regular,GraphicsUnit.Pixel),
            TextAlign=HorizontalAlignment.Center,ShortcutsEnabled=true};
        decimal v=id=="width"?editW:editH;
        box.Text=v>0?v.ToString("0.##"):"";
        edit=box;
        var point=ui.Physical(r.Location);
        box.SetBounds(point.X+3,point.Y+((int)(r.Height*ui.Scale)-box.PreferredHeight)/2,
            Math.Max(12,(int)(r.Width*ui.Scale)-6),box.PreferredHeight);
        Controls.Add(box);
        box.TextChanged+=(s,e)=>{decimal a,b;ui.DraftOther=ReadSize(out a,out b)?(id=="width"?b:a):0;Invalidate();};
        box.LostFocus+=(s,e)=>{if(edit==box) FinishSize(true);};
        box.BringToFront();box.Focus();box.SelectAll();Invalidate();
    }
    private bool ReadSize(out decimal a,out decimal b)
    {
        a=editW;b=editH;
        decimal n;
        if(!decimal.TryParse(edit.Text.Trim().Replace(',','.'),NumberStyles.AllowDecimalPoint,CultureInfo.InvariantCulture,out n) || n<1 || n>100000)return false;
        bool linked=State.Setup.On("ratioLock") && editW>0 && editH>0;
        if(ui.Editing=="width")
        {
            a=n;
            if(linked)b=editH*n/editW;
            else if(b==0)b=State.CustomHeight;
        }
        else
        {
            b=n;
            if(linked)a=editW*n/editH;
            else if(a==0)a=State.CustomWidth;
        }
        a=Math.Round(a,5);b=Math.Round(b,5);
        return Math.Min(a,b)>=1 && Math.Max(a,b)<=100000;
    }
    private void FinishSize(bool accept)
    {
        if(edit==null)return;
        var box=edit;
        decimal a,b;
        bool valid=ReadSize(out a,out b);
        decimal old=ui.Editing=="width"?editW:editH;
        bool changed=box.Modified || (old>0 && box.Text!=old.ToString("0.##"));
        edit=null;ui.Editing=null;ui.DraftOther=0;
        var font=box.Font;
        Controls.Remove(box);box.Dispose();font.Dispose();
        if(accept && changed)
        {
            if(valid) SetSize(a,b);
            else ui.Status="Укажите размер от 1 до 100 000 мм";
        }
        Invalidate();
    }
    private void SetSize(decimal a,decimal b)
    {
        Remember();
        State.Paper=-1;State.CustomWidth=a;State.CustomHeight=b;
        State.Commit("size");
        RefreshPreview();
    }
    protected override bool ProcessCmdKey(ref Message msg,Keys keys)
    {
        if(edit!=null)
        {
            if(keys==Keys.Escape || keys==Keys.Enter || keys==Keys.Tab || keys==(Keys.Shift|Keys.Tab))
            {
                string next=ui.Editing=="width"?"height":"width";
                FinishSize(keys!=Keys.Escape);
                if((keys&Keys.KeyCode)==Keys.Tab)BeginSize(next);
                return true;
            }
            if(keys==Keys.F11 || keys==(Keys.Control|Keys.S) || keys==(Keys.Control|Keys.O))FinishSize(true);
        }
        return base.ProcessCmdKey(ref msg,keys);
    }
}
