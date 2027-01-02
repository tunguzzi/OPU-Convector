using System;
using System.IO;
using System.Drawing;
using System.Linq;
using System.Windows.Forms;
using System.Threading.Tasks;
using System.Globalization;
using System.Collections.Generic;

internal sealed partial class MainWindow
{
    private async Task Inspect(string tool)
    {
        var job=State.Copy();
        bool scan=tool=="scan";
        string[] issues=null;
        Input result=null;
        string path=null;
        if(!scan)
        {
            using(var pick=new OpenFileDialog{Title="Выберите результат для сравнения",
                Filter="PDF и изображения|*.pdf;*.tif;*.tiff;*.jpg;*.jpeg;*.png;*.bmp;*.webp|Все файлы|*.*",RestoreDirectory=true})
            {
                if(pick.ShowDialog(this)!=DialogResult.OK)return;
                path=pick.FileName;
            }
        }
        ui.Busy=true;
        try
        {
            if(scan)
            {
                issues=await ProcessJob(new[]{"studio","scan"}.Concat(job.Sources()).ToArray(),"Проверяю выбранные страницы");

            }
            else
            {
                var errors=new List<string>();
                Input[] files;
                using(var progress=new WorkProgress(this,ui,processor,"Открываю результат",false))
                    files=await Task.Run(()=>Input.Load(processor,path,errors).ToArray());
                if(files.Length!=1 || errors.Count>0)
                {
                    processor.DiscardImports(files);
                    throw new InvalidDataException(errors.FirstOrDefault()??"Выберите один PDF или изображение.");
                }
                result=files[0];
            }
        }
        finally{ui.Busy=false;Invalidate();}
        using(var form=new InspectionDialog(job,processor,ui.Primary,issues,result))
        {
            var choice=form.ShowDialog(this);
            if(scan && choice==DialogResult.Retry)
            {
                Remember();
                State.Setup[State.Wide?"dpiWide":"dpiDigital"]=form.Threshold;
                RefreshPreview();
                await Inspect("scan");
            }
            else if(choice==DialogResult.OK && scan)Navigate(form.FileIndex,form.PageIndex);
        }
    }
}

// One outstanding preview per dialog. A change during decoding skips the stale
// result and schedules only the most recent request after the controls settle.
internal abstract class StudioDialog : PrintDialog
{
    protected readonly Processor Worker;
    protected readonly Label Status;
    readonly Timer delay=new Timer{Interval=140};
    int revision;
    bool running,closed;
    protected StudioDialog(string title,int color,Processor worker):base(title,1000,632,color)
    {
        Worker=worker;
        var screen=Screen.FromPoint(Cursor.Position).WorkingArea;
        AutoScroll=true;
        AutoScrollMinSize=ClientSize;
        ClientSize=new Size(Math.Min(ClientSize.Width,screen.Width-24),Math.Min(ClientSize.Height,screen.Height-60));
        Status=Caption("",22,552,683);
        Status.Height=63;
        delay.Tick+=(s,e)=>{delay.Stop();ShowPreview();};
        FormClosed+=(s,e)=>{closed=true;delay.Dispose();};
    }
    protected NumericUpDown Number(int x,int y,int w,decimal min,decimal max,decimal value,int decimals=0)
    {
        var field=new LiveNumber{Left=x,Top=y,Width=w,Minimum=min,Maximum=max,Value=value,
            DecimalPlaces=decimals,BackColor=WorkspaceView.Ink(WorkspaceView.Raised),ForeColor=Color.White};
        Controls.Add(field);
        field.Enter+=(s,e)=>field.Select(0,field.Text.Length);
        return field;
    }
    protected void Schedule()
    {
        if(closed)return;
        revision++;
        Status.Text="Обновляю просмотр…";
        Status.ForeColor=WorkspaceView.Ink(WorkspaceView.Quiet);
        delay.Stop();
        if(!running)delay.Start();
    }
    protected void Error(Exception ex)
    {
        Status.ForeColor=Color.FromArgb(255,172,174);
        Status.Text=ex.Message;
    }
    protected abstract Task<Action> Prepare();
    async void ShowPreview()
    {
        if(closed || running)return;
        int token=revision;
        running=true;
        try
        {
            var apply=await Prepare();
            if(!closed && token==revision)apply();
        }
        catch(Exception ex){if(!closed && token==revision)Error(ex);}
        finally
        {
            running=false;
            if(!closed && token!=revision)delay.Start();
        }
    }
    protected static SizeF Measure(Processor worker,string source,int rotation,string options)
    {
        var data=worker.Request("measure",options,source);
        var w=float.Parse(data[0],CultureInfo.InvariantCulture);
        var h=float.Parse(data[1],CultureInfo.InvariantCulture);
        return rotation%180==0?new SizeF(w,h):new SizeF(h,w);
    }
}

// Page coordinates are normalized, even when only a high-resolution crop is visible.
internal sealed class StudioPage : Control
{
    Bitmap bitmap;
    RectangleF highlight,bounds;
    internal Action<PointF,int> PointAt;
    internal StudioPage(Control parent,int x,int y,int width,int height)
    {
        SetBounds(x,y,width,height);
        BackColor=WorkspaceView.Ink(WorkspaceView.Low);
        DoubleBuffered=true;
        Cursor=Cursors.Cross;
        parent.Controls.Add(this);
        MouseEnter+=(s,e)=>{if(PointAt!=null && CanFocus)Focus();};
        MouseWheel+=(s,e)=>Hit(e,Math.Sign(e.Delta));
        MouseClick+=(s,e)=>{if(e.Button==MouseButtons.Left)Hit(e,0);};
    }
    void Hit(MouseEventArgs e,int delta)
    {
        if(PointAt==null || bitmap==null || !bounds.Contains(e.Location))return;
        PointAt(new PointF((e.X-bounds.X)/bounds.Width,(e.Y-bounds.Y)/bounds.Height),delta);
    }
    internal void Picture(string data,SizeF physical,SizeF maxSize,RectangleF box)
    {
        using(var stream=new MemoryStream(Convert.FromBase64String(data)))
        using(var image=Image.FromStream(stream))
        {
            if(bitmap!=null)bitmap.Dispose();
            bitmap=new Bitmap(image);
        }
        if(physical.IsEmpty)physical=maxSize=bitmap.Size;
        float scale=Math.Min((Width-12)/maxSize.Width,(Height-12)/maxSize.Height);
        float w=physical.Width*scale,h=physical.Height*scale;
        bounds=new RectangleF((Width-w)/2,(Height-h)/2,w,h);
        highlight=box;
        Invalidate();
    }
    internal void Clear()
    {
        if(bitmap!=null){bitmap.Dispose();bitmap=null;}
        Invalidate();
    }
    protected override void Dispose(bool disposing)
    {
        if(disposing && bitmap!=null)bitmap.Dispose();
        base.Dispose(disposing);
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        if(bitmap==null)return;
        var g=e.Graphics;
        g.DrawImage(bitmap,bounds);
        if(highlight.IsEmpty)return;
        var r=new RectangleF(bounds.X+highlight.X*bounds.Width,bounds.Y+highlight.Y*bounds.Height,
            Math.Max(3,highlight.Width*bounds.Width),Math.Max(3,highlight.Height*bounds.Height));
        using(var outer=new Pen(Color.White,4))
        using(var edge=new Pen(Color.FromArgb(221,28,64),2))
        {
            g.DrawRectangle(outer,r.X,r.Y,r.Width,r.Height);
            g.DrawRectangle(edge,r.X,r.Y,r.Width,r.Height);
        }
    }
}

internal sealed class InspectionDialog : StudioDialog
{
    readonly Job job;
    readonly Input result;
    readonly string[] issues;
    readonly StudioPage left,right;
    readonly Label first,second,zoom;
    readonly NumericUpDown originalPage,resultPage;
    readonly ListBox list;
    readonly Dictionary<string,SizeF> sizes=new Dictionary<string,SizeF>();
    RectangleF mark;
    float x,y,span=1;
    internal int FileIndex,PageIndex;
    internal decimal Threshold;

    internal InspectionDialog(Job data,Processor worker,int color,string[] rows,Input output)
        :base(output==null?"Проверка макетов":"Сравнение с результатом",color,worker)
    {
        job=data;issues=rows;result=output;
        FileIndex=job.Selected;PageIndex=job.Page;
        first=Caption("",22,12,466,true);
        left=new StudioPage(this,22,82,470,397);
        left.PointAt=ZoomAt;
        second=Caption("",508,12,469,true);
        if(output==null)
        {
            second.Text="Замечания   ·   "+issues.Length/4;
            Caption("Порог DPI",508,43,113);
            var limit=Number(620,43,105,20,1200,job.Setup[job.Wide?"dpiWide":"dpiDigital"]);
            ActionButton("Проверить заново",745,34,233,DialogResult.Retry).Click+=(s,e)=>Threshold=limit.Value;
            list=new ListBox{Left=508,Top=82,Width=470,Height=397,IntegralHeight=false,BorderStyle=BorderStyle.None,
                BackColor=left.BackColor,ForeColor=Color.White,DrawMode=DrawMode.OwnerDrawFixed,ItemHeight=58};
            list.DrawItem+=PaintIssue;
            Controls.Add(list);
            for(int i=0;i<issues.Length;i+=4)list.Items.Add(issues[i+2]);
            list.SelectedIndexChanged+=(s,e)=>SelectIssue();
            list.DoubleClick+=(s,e)=>DialogResult=DialogResult.OK;
            AcceptButton=ActionButton("К странице",824,563,154,DialogResult.OK);
            Caption("Исходник с учётом поворота",22,43,465);
            if(issues.Length==0)
            {
                list.Items.Add("Замечаний нет");
                list.Enabled=false;
                Shown+=(s,e)=>{first.Text=job.Current.Name;Schedule();};
            }
            else Shown+=(s,e)=>list.SelectedIndex=0;
        }
        else
        {
            first.Text="Исходник   ·   "+job.Current.Name;
            second.Text="Результат   ·   "+output.Name;
            Caption("Страница из "+job.Current.TotalPages,22,45,230);
            Caption("Страница из "+output.TotalPages,508,45,230);
            int chosen=job.Current.Pages[job.Page]+1;
            // Exports may have omitted pages or joined several files in list order.
            int match=output.TotalPages==job.PageCount
                ? job.Files.Take(job.Selected).Sum(f=>f.Pages.Length)+job.Page+1
                : output.TotalPages==job.Current.Pages.Length?job.Page+1:Math.Min(chosen,output.TotalPages);
            originalPage=Number(288,45,119,1,job.Current.TotalPages,chosen);
            resultPage=Number(774,45,119,1,output.TotalPages,match);
            right=new StudioPage(this,508,82,470,397);
            right.PointAt=ZoomAt;
            EventHandler change=(s,e)=>{left.Clear();right.Clear();Schedule();};
            originalPage.ValueChanged+=change;resultPage.ValueChanged+=change;
            Shown+=(s,e)=>Schedule();
        }
        var center=new PointF(.5f,.5f);
        ActionButton("−",22,493,58,DialogResult.None).Click+=(s,e)=>ZoomAt(center,-1);
        zoom=Caption("1×",83,500,81,true);
        zoom.TextAlign=ContentAlignment.MiddleCenter;
        ActionButton("+",166,493,58,DialogResult.None).Click+=(s,e)=>ZoomAt(center,1);
        ActionButton("Целиком",236,493,147,DialogResult.None).Click+=(s,e)=>{span=1;ZoomAt(center,0);};
        Caption("Колесо меняет масштаб, щелчок задаёт центр.",413,500,560);
        CancelButton=ActionButton("Закрыть",output==null?695:820,563,output==null?120:158,DialogResult.Cancel);
        if(output==null)Status.Width=660;
    }
    void PaintIssue(object sender,DrawItemEventArgs e)
    {
        if(e.Index<0)return;
        if(issues.Length==0)
        {
            TextRenderer.DrawText(e.Graphics,"Проверено страниц "+job.PageCount+" · Замечаний нет",Font,e.Bounds,Color.LightGreen);
            return;
        }
        int i=e.Index*4;
        var r=e.Bounds;
        using(var brush=new SolidBrush((e.State&DrawItemState.Selected)!=0?WorkspaceView.Ink(Primary):list.BackColor))
            e.Graphics.FillRectangle(brush,r);
        string file=job.Files[int.Parse(issues[i])].Name;
        var style=TextFormatFlags.NoPrefix|TextFormatFlags.EndEllipsis|TextFormatFlags.SingleLine;
        TextRenderer.DrawText(e.Graphics,"Стр. "+(int.Parse(issues[i+1])+1)+"    ·    "+file,Font,
            new Rectangle(r.X+8,r.Y+6,r.Width-16,23),Color.Gainsboro,style);
        TextRenderer.DrawText(e.Graphics,issues[i+2],Font,new Rectangle(r.X+8,r.Y+30,r.Width-16,23),Color.White,style);
    }
    void SelectIssue()
    {
        if(list.SelectedIndex<0)return;
        int i=list.SelectedIndex*4;
        FileIndex=int.Parse(issues[i]);
        var file=job.Files[FileIndex];
        int n=int.Parse(issues[i+1]);
        PageIndex=Array.IndexOf(file.Pages,n);
        first.Text="Стр. "+(n+1)+"   ·   "+file.Name;
        var b=issues[i+3].Split(',').Select(v=>float.Parse(v,CultureInfo.InvariantCulture)).ToArray();
        mark=RectangleF.FromLTRB(b[0],b[1],b[2],b[3]);
        left.Clear();
        span=Math.Min(1,Math.Max(.125f,Math.Max(mark.Width,mark.Height)*1.6f));
        x=Math.Max(0,Math.Min(1-span,mark.Left+(mark.Width-span)/2));
        y=Math.Max(0,Math.Min(1-span,mark.Top+(mark.Height-span)/2));
        zoom.Text=(1/span).ToString("0.#")+"×";
        Schedule();
    }
    void ZoomAt(PointF at,int direction)
    {
        float old=span;
        span=Math.Min(1,Math.Max(1f/32,span*(direction==0?1:direction>0?.5f:2)));
        x=Math.Max(0,Math.Min(1-span,x+at.X*old-(direction==0?.5f:at.X)*span));
        y=Math.Max(0,Math.Min(1-span,y+at.Y*old-(direction==0?.5f:at.Y)*span));
        zoom.Text=(1/span).ToString("0.#")+"×";
        Schedule();
    }
    SizeF Physical(string source,int angle)
    {
        SizeF size;
        if(!sizes.TryGetValue(source,out size))sizes[source]=size=Measure(Worker,source,angle,job.Options);
        return size;
    }
    protected override async Task<Action> Prepare()
    {
        var f=job.Files[FileIndex];
        int n=result==null?f.Pages[PageIndex]:(int)originalPage.Value-1;
        var a=f.WithPages(new[]{n}).Serialize();
        var b=result==null?null:result.Serialize((int)resultPage.Value-1);
        var crop=string.Format(CultureInfo.InvariantCulture,"{0},{1},{2},{3}",x,y,x+span,y+span);
        var region=RectangleF.Intersect(new RectangleF(x,y,span,span),mark);
        if(!region.IsEmpty)region=new RectangleF((region.X-x)/span,(region.Y-y)/span,region.Width/span,region.Height/span);
        var issue=result==null && list.SelectedIndex>=0?issues[list.SelectedIndex*4+2]:"";
        return await Task.Run<Action>(()=>
        {
            var one=Worker.Request("studio","compare",a,crop);
            if(b==null)return ()=>{left.Picture(one[0],SizeF.Empty,SizeF.Empty,region);Status.Text=one[1]+"   ·   "+issue;};
            var two=Worker.Request("studio","compare",b,crop);
            var u=Physical(a,f.Rotation(n));
            var v=Physical(b,0);
            var max=new SizeF(Math.Max(u.Width,v.Width),Math.Max(u.Height,v.Height));
            return ()=>{
                left.Picture(one[0],u,max,RectangleF.Empty);
                right.Picture(two[0],v,max,RectangleF.Empty);
                Status.Text="Исходник   "+one[1]+"      /      Результат   "+two[1]+"\nОбщий масштаб. Участки выбраны относительно краёв каждой страницы.";
            };
        });
    }
}

internal sealed class ArtworkDialog : StudioDialog
{
    internal string[] Output;
    readonly string source,options,table;
    readonly int angle;
    readonly StudioPage page;
    readonly Button save;
    readonly Label caption;
    NumericUpDown margin,row,x,y,points;
    ComboBox style;
    CheckBox bold,white,center;
    CheckedListBox columns;
    Field[] fields;
    SizeF size;
    bool binding;
    sealed class Field
    {
        internal decimal X,Y,Pt=14;
        internal bool Bold,White,Center=true;
        internal string Code(int i)
        {
            return string.Format(CultureInfo.InvariantCulture,"{0},{1},{2},{3},{4},{5},{6}",
                i,X,Y,Pt,Bold?1:0,White?1:0,Center?1:0);
        }
    }

    internal ArtworkDialog(Job job,Processor worker,int color,string spreadsheet,string[] headers)
        :base(spreadsheet==null?"Вылеты":"Персонализация",color,worker)
    {
        source=job.Current.Serialize(job.Page);
        angle=job.Angle;
        options=job.Options;
        table=spreadsheet==null?null:Processor.Encode(spreadsheet);
        size=new SizeF((float)job.Width,(float)job.Height);
        Caption(Text,22,12,394,true);
        Caption("Стр. "+(job.Current.Pages[job.Page]+1)+"   ·   "+job.Current.Name,446,12,530,true);
        page=new StudioPage(this,446,53,532,427);
        caption=Caption("",446,489,532,true);
        Caption("Отдельный PDF без раскладки и печатных меток",446,517,530);
        CancelButton=ActionButton("Отмена",707,563,114,DialogResult.Cancel);
        save=ActionButton("В PDF…",832,563,146,DialogResult.OK);
        save.Enabled=false;
        AcceptButton=save;
        FormClosing+=(s,e)=>{if(DialogResult==DialogResult.OK && (!save.Enabled || Output==null))e.Cancel=true;};
        if(table==null)
        {
            Caption("Способ продолжения макета",22,59,400);
            style=new ComboBox{Left=22,Top=92,Width=395,DropDownStyle=ComboBoxStyle.DropDownList,
                FlatStyle=FlatStyle.Flat,BackColor=WorkspaceView.Ink(WorkspaceView.Raised),ForeColor=Color.White};
            style.Items.AddRange(new[]{"Отражение по краям","По контуру фигуры"});
            Controls.Add(style);
            style.SelectedIndex=job.Wide?1:0;
            Caption("Вылет со всех сторон, мм",22,145,388);
            margin=Number(22,181,160,.1m,100,3,2);
            margin.Increment=.5m;
            Caption("Как это работает",22,245,394,true);
            var hint=Caption("",22,284,395);
            hint.TextAlign=ContentAlignment.TopLeft;
            hint.AutoEllipsis=false;
            hint.Height=234;
            Action explain=()=>{
                hint.Text=(style.SelectedIndex==0?
                    "Края прямоугольной страницы отражаются наружу. Фиолетовая рамка показывает границу готового изделия.":
                    "Для фигур на прозрачном или однородном светлом фоне. Полоса за контуром заполняется ближайшими цветами макета и сохраняется как растр RGB. Проверьте форму на пробе.")+
                    "\n\nЛиния предпросмотра в PDF не печатается. Сохранится только текущая страница.";
                Changed();
            };
            margin.ValueChanged+=(s,e)=>Changed();
            style.SelectedIndexChanged+=(s,e)=>explain();
            Shown+=(s,e)=>explain();
        }
        else
        {
            Caption("Лист   ·   "+headers[0]+"     /     Записей   "+headers[1],22,51,394);
            Caption("Отметьте столбцы для печати",22,85,395,true);
            columns=new CheckedListBox{Left=22,Top=121,Width=395,Height=118,IntegralHeight=false,
                BackColor=page.BackColor,ForeColor=Color.White,BorderStyle=BorderStyle.None,HorizontalScrollbar=true};
            columns.Items.AddRange(headers.Skip(2).ToArray());
            Controls.Add(columns);
            fields=new Field[columns.Items.Count];
            Caption("X, мм",22,255,124);Caption("Y, мм",158,255,124);Caption("Кегль, пт",294,255,124);
            x=Number(22,284,124,0,5080,0,2);
            y=Number(158,284,124,0,5080,0,2);
            points=Number(294,284,123,1,1000,14,1);
            bold=Check("Жирный",22,331,122);
            white=Check("Белый",158,331,120);
            center=Check("По центру",286,331,145);
            Caption("Щёлкните по макету для размещения текста.\nX и Y отсчитываются от левого верхнего угла до линии текста.",22,368,395).Height=76;
            Caption("Запись для пробы",22,458,211);
            row=Number(249,458,168,1,int.Parse(headers[1]),1);
            Caption("В PDF каждая запись займёт одну страницу.",22,504,406).Height=43;
            foreach(var field in new[]{x,y,points})field.ValueChanged+=(s,e)=>Edit();
            row.ValueChanged+=(s,e)=>Changed();
            columns.SelectedIndexChanged+=(s,e)=>SelectField();
            columns.ItemCheck+=(s,e)=>Changed();
            page.PointAt=(location,direction)=>{
                if(direction!=0 || columns.SelectedIndex<0)return;
                x.Value=Math.Min(x.Maximum,Math.Round((decimal)(size.Width*location.X),2));
                y.Value=Math.Min(y.Maximum,Math.Round((decimal)(size.Height*location.Y),2));
                columns.SetItemChecked(columns.SelectedIndex,true);
            };
            Shown+=(s,e)=>InitializeFields();
        }
    }
    CheckBox Check(string text,int left,int top,int width)
    {
        var box=new CheckBox{Left=left,Top=top,Width=width,Height=30,Text=text,FlatStyle=FlatStyle.Flat};
        Controls.Add(box);
        box.CheckedChanged+=(s,e)=>Edit();
        return box;
    }
    async void InitializeFields()
    {
        Status.Text="Определяю размер макета…";
        columns.Enabled=false;
        try
        {
            if(size.IsEmpty)size=await Task.Run(()=>Measure(Worker,source,angle,options));
            if(IsDisposed || !Visible)return;
            if(Math.Max(size.Width,size.Height)>5080)throw new InvalidDataException("Для персонализации уменьшите размер изделия до 5080 мм.");
            columns.Enabled=true;
            columns.SelectedIndex=0;
            columns.SetItemChecked(0,true);
        }
        catch(Exception ex){if(!IsDisposed && Visible)Error(ex);}
    }
    void SelectField()
    {
        int i=columns.SelectedIndex;
        if(i<0)return;
        if(fields[i]==null)
        {
            decimal midY=(decimal)size.Height/2;
            fields[i]=new Field{X=Math.Round((decimal)size.Width/2,2),Y=Math.Round(midY+Math.Min(midY/2,columns.CheckedItems.Count*7),2)};
        }
        binding=true;
        var f=fields[i];
        x.Value=f.X;y.Value=f.Y;points.Value=f.Pt;
        bold.Checked=f.Bold;white.Checked=f.White;center.Checked=f.Center;
        binding=false;
    }
    void Edit()
    {
        int i=columns.SelectedIndex;
        if(binding || i<0)return;
        var f=fields[i];
        f.X=x.Value;f.Y=y.Value;f.Pt=points.Value;
        f.Bold=bold.Checked;f.White=white.Checked;f.Center=center.Checked;
        if(!columns.GetItemChecked(i))columns.SetItemChecked(i,true);
        Changed();
    }
    void Changed()
    {
        Output=null;
        save.Enabled=false;
        caption.Text="";
        Schedule();
    }
    protected override async Task<Action> Prepare()
    {
        string[] request;
        if(table==null)
            request=new[]{"studio","bleedProof",source,options,margin.Value.ToString(CultureInfo.InvariantCulture),
                style.SelectedIndex==0?"mirror":"shape","-"};
        else
        {
            string code=string.Join(";",columns.CheckedIndices.Cast<int>().Select(i=>fields[i].Code(i)));
            if(code.Length==0)throw new InvalidDataException("Отметьте хотя бы один столбец для печати.");
            request=new[]{"studio","sample",source,options,table,code,((int)row.Value-1).ToString(),"-"};
        }
        var proof=await Task.Run(()=>Worker.Request(request));
        return ()=>{
            page.Picture(proof[0],SizeF.Empty,SizeF.Empty,RectangleF.Empty);
            caption.Text=proof[1];
            Status.Text=table==null?"Проверьте края макета перед сохранением.":"Проверена одна запись. При сохранении будут проверены все строки таблицы.";
            request[1]=table==null?"bleed":"vdp";
            Output=request;
            save.Enabled=true;
        };
    }
}
