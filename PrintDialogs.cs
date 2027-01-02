using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System;
using System.Windows.Forms;
using System.Drawing;
using System.Collections.Generic;

internal class PrintDialog : Form
{
    protected readonly int Primary;
    internal PrintDialog(string title,int width,int height,int primary)
    {
        Text=title;
        Primary=primary;
        StartPosition=FormStartPosition.CenterParent;
        FormBorderStyle=FormBorderStyle.FixedDialog;
        MaximizeBox=MinimizeBox=ShowInTaskbar=false;
        BackColor=WorkspaceView.Ink(WorkspaceView.Canvas);
        ForeColor=Color.White;
        Font=new Font(SystemFonts.MessageBoxFont.FontFamily,16,FontStyle.Regular,GraphicsUnit.Pixel);
        AutoScaleMode=AutoScaleMode.None;
        ClientSize=new Size(width,height);
        HandleCreated+=(s,e)=>DialogGlass.SetFrame(this);
        Shown+=(s,e)=>{
            if(!WorkspaceView.MotionAllowed())return;
            int initial=Top,start=Environment.TickCount,last=initial+6;
            var animation=new Timer{Interval=16};
            Top=last;
            animation.Tick+=(sender,args)=>{
                if(IsDisposed || !Visible || Top!=last) {animation.Dispose();return;}
                double t=Math.Min(1,unchecked(Environment.TickCount-start)/145d);
                Top=last=initial+(int)Math.Round(6*Math.Pow(1-t,3));
                if(t>=1) animation.Dispose();
            };
            animation.Start();
        };
    }
    protected override void OnLoad(EventArgs e)
    {
        // Retain every action on small work areas, including a taskbar on top.
        var area=Screen.FromPoint(Cursor.Position).WorkingArea;
        int w=Math.Max(1,area.Width-24),h=Math.Max(1,area.Height-58);
        if(ClientSize.Width>w || ClientSize.Height>h)
        {
            AutoScroll=true;
            AutoScrollMinSize=new Size(Math.Max(AutoScrollMinSize.Width,ClientSize.Width),Math.Max(AutoScrollMinSize.Height,ClientSize.Height));
            ClientSize=new Size(Math.Min(ClientSize.Width,w),Math.Min(ClientSize.Height,h));
            Left=Math.Max(area.Left,Math.Min(Left,area.Right-Width));
            Top=Math.Max(area.Top,Math.Min(Top,area.Bottom-Height));
        }
        base.OnLoad(e);
    }
    protected Label Caption(string value,int x,int y,int width,bool bold=false)
    {
        var label=new Label {Text=value,Left=x,Top=y,Width=width,Height=27,UseMnemonic=false,
            ForeColor=WorkspaceView.Ink(bold?WorkspaceView.Text:WorkspaceView.Quiet),
            TextAlign=ContentAlignment.MiddleLeft,AutoEllipsis=true};
        if (bold) label.Font=new Font(Font,FontStyle.Bold);
        Controls.Add(label);
        return label;
    }
    protected Button ActionButton(string title,int x,int y,int width,DialogResult result)
    {
        var button=new DialogAction { Left=x,Top=y,Width=width,Height=41,FlatStyle=FlatStyle.Flat,
            BackColor=WorkspaceView.Ink(result==DialogResult.OK?Primary:WorkspaceView.Raised),
            Text=title,ForeColor=Color.White,DialogResult=result,Cursor=Cursors.Hand };
        button.FlatAppearance.BorderSize=0;
        Controls.Add(button);
        return button;
    }
}

internal sealed class ReviewDialog : PrintDialog
{
    internal ReviewDialog(string title,string summary,string warnings,int color,bool details,bool valid)
        :base(title,650,details?395:483,color)
    {
        bool issues=!string.IsNullOrWhiteSpace(warnings);
        bool showResult=!details || issues;
        int heightLimit=Math.Max(320,Screen.FromPoint(Cursor.Position).WorkingArea.Height-64);
        int bodyLimit=heightLimit-131-(showResult?40:0);
        int content=TextHeight(summary)+18;
        int alerts=issues ? Math.Min(Math.Max(82,(int)(bodyLimit*.48)),
            Math.Max(86,TextHeight(warnings)+18)) : 0;
        int body=Math.Max(66,Math.Min(bodyLimit-alerts,content));
        int row=53;
        Caption(title,22,14,610,true);
        ReportArea(summary,row,body,WorkspaceView.Text);
        row+=body+8;
        if(showResult)
        {
            Caption(issues?(details?"Файлы и причины ошибок":"Проверьте перед печатью"):"Проверка пройдена",22,row,606,true);
            row+=36;
            if(issues)
            {
                ReportArea(warnings,row,alerts,0xffc7c7);
                row+=alerts;
            }
        }
        ClientSize=new Size(650,row+74);
        int y=ClientSize.Height-62;
        CancelButton=ActionButton(details?"Закрыть":"Назад",24,y,175,DialogResult.Cancel);
        if (!details && valid) AcceptButton=ActionButton("К сохранению",418,y,208,DialogResult.OK);
        Shown+=(s,e)=>((Button)(AcceptButton??CancelButton)).Focus();
    }

    private int TextHeight(string text)
    {
        return TextRenderer.MeasureText(text,Font,new Size(566,int.MaxValue),
            TextFormatFlags.WordBreak | TextFormatFlags.TextBoxControl | TextFormatFlags.NoPrefix).Height;
    }

    private void ReportArea(string text,int top,int height,int ink)
    {
        var box=new TextBox {Left=24,Top=top,Width=602,Height=height,
            Text=text.Replace("\r\n","\n").Replace("\n",Environment.NewLine),
            ReadOnly=true,Multiline=true,WordWrap=true,ScrollBars=TextHeight(text)+6>height?ScrollBars.Vertical:ScrollBars.None,
            BorderStyle=BorderStyle.None,ForeColor=WorkspaceView.Ink(ink),
            BackColor=WorkspaceView.Ink(WorkspaceView.Panel),TabStop=true};
        Controls.Add(box);
        box.Select(0,0);
    }
}

// Keep the typed string and caret intact while publishing a value for live preview.
// NumericUpDown normally reformats a partial number (2 -> 2.0) on each Value read.
internal sealed class LiveNumber : NumericUpDown
{
    private bool typing;
    protected override void OnKeyPress(KeyPressEventArgs e)
    {
        if(DecimalPlaces>0 && (e.KeyChar=='.' || e.KeyChar==','))
            e.KeyChar=System.Globalization.CultureInfo.CurrentCulture.NumberFormat.NumberDecimalSeparator[0];
        base.OnKeyPress(e);
    }
    protected override void UpdateEditText()
    {
        if(!typing) base.UpdateEditText();
    }
    protected override void OnKeyDown(KeyEventArgs e)
    {
        if(e.Control && e.KeyCode==Keys.A){Select(0,Text.Length);e.SuppressKeyPress=true;return;}
        base.OnKeyDown(e);
    }
    protected override void OnKeyUp(KeyEventArgs e)
    {
        base.OnKeyUp(e);
        if(!UserEdit) return;
        decimal n;
        if(!decimal.TryParse(Text,out n) || n<Minimum || n>Maximum)return;
        typing=true;
        try {UserEdit=false;Value=Math.Round(n,DecimalPlaces);}
        finally {typing=false;}
    }
    protected override void OnLeave(EventArgs e)
    {
        base.OnLeave(e);
        if(!UserEdit) UpdateEditText();
    }
}

internal sealed partial class SetupDialog : PrintDialog
{
    internal readonly PrintSetup Result;
    private readonly Dictionary<string,Func<decimal>> read=new Dictionary<string,Func<decimal>>();
    private int top=22;
    private const int SecondColumn=309;
    private readonly Dictionary<string,NumericUpDown> numbers=new Dictionary<string,NumericUpDown>();
    private readonly Dictionary<string,Control[]> fields=new Dictionary<string,Control[]>();
    private readonly Dictionary<string,CheckBox> checks=new Dictionary<string,CheckBox>();
    private readonly Dictionary<string,ComboBox> lists=new Dictionary<string,ComboBox>();
    private readonly Timer timer=new Timer{Interval=55};
    private readonly Timer revealTimer=new Timer{Interval=16};
    private int revealStart;
    private float reveal=1;
    private bool revealed;
    private readonly Job sample;
    private readonly Processor processor;
    private readonly string section;
    private PictureBox proof;
    private Label rollWidthLabel;
    private Button fillSheet;
    private Label sheetHint;
    private decimal productWidth,productHeight;
    private Label size,cutHint,cutHint2,cutDetail,hemWidth,hemHeight,hemHint;
    private Label fileSize,requestedSize,divisionSize,axisHint;
    private TextBox partsList;
    private string exactW,exactH;
    private int revision;
    private bool ready,busy,linking;
    internal SetupDialog(string key,Job job,int color,Processor worker):base("Параметры печати",590,500,color)
    {
        section=key;
        processor=worker;
        sample=job.Copy();
        sample.Roll=key=="rollcfg";
        Result=sample.Setup;
        Result["line"]=sample.Cut?1:0;
        switch(key)
        {
            case "grid":
                Title("Раскладка на листе");
                Check("grid","Разместить копии на листе",22);
                Check("horizontal","Альбомный лист",SecondColumn);
                top+=45;
                List("sheet","Бумага",new[]{"SRA3   ·   320 × 450 мм","SRA4   ·   225 × 320 мм","A3   ·   297 × 420 мм","A4   ·   210 × 297 мм"},22);
                Check("crop","Метки реза",SecondColumn,28);
                top+=77;
                Field("cols","Копий по ширине",22,1,50,0);
                Field("rows","Копий по высоте",SecondColumn,1,50,0);
                top+=78;
                Field("gap","Между вылетами, мм",22,0,200);
                Field("bleed","Вылет с каждой стороны, мм",SecondColumn,0,30);
                top+=77;
                fillSheet=ActionButton("Заполнить лист",22,top+3,192,DialogResult.None);
                fillSheet.BackColor=WorkspaceView.Ink(Primary);
                sheetHint=Caption("",226,top,343);
                sheetHint.Height=48;
                productWidth=sample.Width;
                productHeight=sample.Height;
                if(sample.Paper==0 && sample.Current!=null) Shown+=(s,e)=>MeasureProduct();
                fillSheet.Click+=(s,e)=>FitSheet();
                top+=54;
                Note("Для зеркальных вылетов выберите SRA3 или SRA4.");
                break;
            case "cutset":
                Title("Линия реза и метки");
                Result["ink"]=0;
                Check("line","Печатать линию реза",22);
                Check("marks","Метки по углам",SecondColumn);
                top+=41;
                List("cutStyle","Тип линии",new[]{"Пунктирная","Сплошная по рамке","По контуру макета"},22);
                Field("stroke","Толщина, мм",SecondColumn,.05m,20,2);
                top+=78;
                Field("inset","Отступ от края, мм",22,0,1000);
                Caption("Слой PDF",SecondColumn,top,260);
                Caption("Линия реза",SecondColumn,top+31,260,true);
                cutHint=Caption("",22,top,263);
                cutHint2=Caption("",22,top+31,263,true);
                top+=78;
                Field("dash","Длина штриха, мм",22,.1m,500);
                Field("interval","Интервал, мм",SecondColumn,.1m,500);
                cutDetail=Caption("",22,top,547);
                cutDetail.Height=58;
                top+=75;
                Note("Линия на отдельном слое PDF. Метки добавят по 5 мм.");
                break;
            case "hem":
                Title("Подгиб");
                Check("linked","Связать все стороны",22);
                var clear=ActionButton("Убрать подгиб",SecondColumn,top-5,260,DialogResult.None);
                clear.Click+=(s,e)=>{
                    linking=true;
                    foreach(var field in numbers.Values) field.Value=0;
                    linking=false;
                    Changed("");
                };
                top+=42;
                Field("hemL","Слева, мм",22,0,1000);
                Field("hemR","Справа, мм",SecondColumn,0,1000);
                hemWidth=Caption("",SecondColumn,top,260);
                hemHeight=Caption("",SecondColumn,top+31,260);
                top+=78;
                Field("hemT","Сверху, мм",22,0,1000);
                Field("hemB","Снизу, мм",SecondColumn,0,1000);
                hemHint=Caption("Снимите флажок для отдельных значений.",22,top+14,547);
                top+=76;
                Note("Подгиб растягивает макет. Чтобы убрать его, укажите 0 мм.");
                break;
            case "eye":
                Title("Люверсы");
                Result["diameter"]=6;
                Check("eyes","Расставить люверсы",22);
                Caption("Внутренний диаметр  ·  6 мм",SecondColumn,top+2,270);
                top+=45;
                Check("eyeT","Сверху",22); Check("eyeB","Снизу",SecondColumn);
                top+=39;
                Check("eyeL","Слева",22); Check("eyeR","Справа",SecondColumn);
                top+=46;
                Field("stepX","Шаг по ширине, мм",22,6.6m,5000);
                Field("stepY","Шаг по высоте, мм",SecondColumn,6.6m,5000);
                top+=78;
                Field("offset","От края до центра, мм",22,3.3m,500);
                top+=76;
                Note("Шаг задаёт максимальное расстояние между центрами.");
                break;
            case "tiles":
                Title("Деление на части");
                Check("tiles","Разделить макет в PDF",22);
                Check("separate","Каждую часть в свой PDF",SecondColumn);
                top+=40;
                List("axis","Направление деления",new[]{"По ширине и высоте","Только по ширине","Только по высоте"},22);
                List("byCount","Способ деления",new[]{"По размеру части","По количеству частей"},SecondColumn);
                top+=78;
                Field("tileW","Ширина части, мм",22,10,5000);
                Field("tileH","Высота части, мм",SecondColumn,10,5000);
                Field("tileCols","Частей по ширине",22,1,2000,0);
                Field("tileRows","Частей по высоте",SecondColumn,1,2000,0);
                axisHint=Caption("",SecondColumn,top+23,258);
                top+=78;
                Field("overlap","Нахлёст на стыке, мм",22,0,500);
                Caption("Жёлтая полоса — нахлёст",SecondColumn,top,266,true).ForeColor=Color.FromArgb(255,200,86);
                Caption("Тяните стык на макете",SecondColumn,top+31,260);
                top+=76;
                if(job.Current!=null) AddSeamControls();
                Caption("Исходный размер",22,top,260);
                Caption("Заданный размер",SecondColumn,top,260);
                fileSize=Caption("—",22,top+26,266,true);
                requestedSize=Caption("—",SecondColumn,top+26,266,true);
                top+=61;
                divisionSize=Caption("Размеры указаны без нахлёста.",22,top,550);
                top+=31;
                break;
            case "rollcfg":
                Title("Материал рулона");
                Field("rollW","Ширина рулона, мм",22,50,10000);
                Field("space","Промежуток, мм",SecondColumn,0,500);
                top+=78;
                Field("rollL","Поле слева, мм",22,0,5000);
                Field("rollR","Поле справа, мм",SecondColumn,0,5000);
                top+=78;
                rollWidthLabel=Caption("",22,top,550,true);
                top+=34;
                Note("Края не печатаются. Изменение полей обновит раскладку.");
                break;
            case "dpi":
                Title("Проверка разрешения");
                Field(job.Wide?"dpiWide":"dpiDigital",job.Wide?"Широкоформатная, DPI":"Цифровая печать, DPI",22,20,1200,0);
                top+=78;
                Note("Предупреждение появится при DPI ниже заданного.");
                Note("Для PDF значение оценивается по растровым объектам.");
                break;
        }
        top+=15;
        bool show=key!="dpi" && job.Current!=null && Screen.FromPoint(Cursor.Position).WorkingArea.Width>=880;
        bool dividing=key=="tiles" && job.Current!=null;
        if(dividing)show=true;
        if(show) top=Math.Max(330,top);
        ClientSize=new Size(dividing?DivisionWidth():show?862:590,top+63);
        if(dividing)
        {
            var area=Screen.FromPoint(Cursor.Position).WorkingArea;
            AutoScroll=true;
            AutoScrollMinSize=ClientSize;
            ClientSize=new Size(Math.Min(ClientSize.Width,area.Width-16),Math.Min(top+63,area.Height-58));
        }
        if(show)
        {
            Caption("Предпросмотр",590,21,dividing?134:250,true);
            proof=new PictureBox{Left=592,Top=62,Width=248,Height=top-128,BackColor=WorkspaceView.Ink(WorkspaceView.Low),
                SizeMode=PictureBoxSizeMode.Zoom};
            proof.Paint+=DrawMarks;
            size=new Label{Left=592,Top=top-60,Height=108,Width=250,ForeColor=WorkspaceView.Ink(0xe4e1e4),Text="Подготовка…",
                TextAlign=ContentAlignment.TopLeft,AutoEllipsis=true,UseMnemonic=false};
            if(dividing)
            {
                AddSeamPreview();
            }
            Controls.Add(proof);Controls.Add(size);
            timer.Tick+=(s,e)=>{timer.Stop();Preview();};
        }

        revealTimer.Tick+=(s,e)=>{
            float t=Math.Min(1,unchecked(Environment.TickCount-revealStart)/165f);
            reveal=1-(1-t)*(1-t);
            if(t>=1 || !Visible)EndReveal();
            if(ready)proof.Invalidate();
        };
        FormClosed+=(s,e)=>{ready=false;timer.Dispose();revealTimer.Dispose();if(proof!=null && proof.Image!=null)proof.Image.Dispose();};
        CancelButton=ActionButton("Отмена",22,top,160,DialogResult.Cancel);
        AcceptButton=ActionButton("Применить",380,top,188,DialogResult.OK);
        ready=true;
        Changed("");
        FormClosing+=(s,e)=>{
            if (DialogResult!=DialogResult.OK) return;
            ReadFields();
            if(partsList!=null && Result.On("tiles") && !((Button)AcceptButton).Enabled)
            {
                e.Cancel=true;return;
            }
            if(key=="eye" && Result.On("eyes") && !new[]{"eyeT","eyeB","eyeL","eyeR"}.Any(Result.On))
            {
                MessageBox.Show(this,"Выберите хотя бы одну сторону для люверсов.",Text);
                e.Cancel=true;
            }
            if(key=="cutset" && Result.On("line") && Result["cutStyle"]!=2 && paperW>0 && 2*Result["inset"]+Result["stroke"]>=(decimal)Math.Min(paperW,paperH)-(Result.On("marks")?10:0))
            {
                MessageBox.Show(this,"Уменьшите отступ линии реза.",Text);e.Cancel=true;
            }
            if(key=="grid" && Result.On("grid") && Result["bleed"]>0 && Result["sheet"]>1)
            {
                MessageBox.Show(this,"Для вылетов выберите SRA3 или SRA4.",Text);
                e.Cancel=true;
            }
        };
    }
    private void Title(string text)
    {
        Text=text;
        Caption(text,20,top,548,true).Font=new Font(Font.FontFamily,20,FontStyle.Bold,GraphicsUnit.Pixel);
        top+=44;
    }
    private void Note(string text) { Caption(text,20,top,556); top+=25; }
    private void Field(string key,string name,int x,decimal minimum,decimal maximum,int places=1)
    {
        var title=Caption(name,x,top,263);
        // A slider is useful when the operator can judge the change visually.
        // Leave exact dimensions, counts and spacing as single editable fields.
        bool rail=key=="stroke" || key=="inset" || key=="hemL" || key=="overlap";
        var input=new LiveNumber { Left=x+(rail?149:0),Top=top+31,Width=rail?110:259,Minimum=minimum,Maximum=maximum,
            DecimalPlaces=places,Increment=places==2?.05m:1,Value=Math.Max(minimum,Math.Min(maximum,Result[key])),
            BackColor=WorkspaceView.Ink(WorkspaceView.Raised),ForeColor=Color.White,BorderStyle=BorderStyle.FixedSingle};
        Controls.Add(input);
        read[key]=()=>input.Value;
        numbers[key]=input;
        input.Enter+=(s,e)=>input.Select(0,input.Text.Length);
        fields[key]=new Control[]{title,input};
        if(rail)
        {
            var slider=new ValueRail(input,maximum,Primary){Left=x,Top=top+30,Width=139,Height=29};
            Controls.Add(slider);
            fields[key]=new Control[]{title,input,slider};
        }
        input.ValueChanged+=(s,e)=>Changed(key);

    }
    private void Check(string key,string name,int x,int shift=0)
    {
        var check=new DialogCheck(Primary) { Text=name,Left=x,Top=top+shift,Width=264,Height=32,Checked=Result.On(key),
            ForeColor=Color.White,FlatStyle=FlatStyle.Flat,Cursor=Cursors.Hand };
        Controls.Add(check);
        read[key]=()=>check.Checked?1:0;
        checks[key]=check;
        check.CheckedChanged+=(s,e)=>Changed(key);
    }
    private void List(string key,string name,string[] choices,int x)
    {
        Caption(name,x,top,259);
        var list=new ComboBox { Left=x,Top=top+31,Width=260,DropDownStyle=ComboBoxStyle.DropDownList,
            FlatStyle=FlatStyle.Flat,BackColor=WorkspaceView.Ink(WorkspaceView.Raised),ForeColor=Color.White};
        list.Items.AddRange(choices);
        list.SelectedIndex=Math.Max(0,Math.Min(choices.Length-1,(int)Result[key]));
        Controls.Add(list);
        read[key]=()=>list.SelectedIndex;
        lists[key]=list;
        list.SelectedIndexChanged+=(s,e)=>Changed(key);
    }

    private void ShowField(string key,bool visible)
    {
        foreach(var control in fields[key]) control.Visible=visible;
    }

    private void ReadFields()
    {
        foreach(var pair in read) Result[pair.Key]=pair.Value();
        if(section=="cutset" && Result["cutStyle"]==2) Result["inset"]=0;
    }

    private async void MeasureProduct()
    {
        var args=new[]{"measure",sample.Options,sample.Current.Serialize(sample.Page)};
        try
        {
            var pair=await Task.Run(()=>processor.Request(args));
            if(!ready)return;
            int turn=sample.Angle%180==0?0:1;
            productWidth=decimal.Parse(pair[turn],System.Globalization.NumberStyles.Float,System.Globalization.CultureInfo.InvariantCulture);
            productHeight=decimal.Parse(pair[1-turn],System.Globalization.NumberStyles.Float,System.Globalization.CultureInfo.InvariantCulture);
            SheetHint();
        }
        catch(Exception ex)
        {
            if(ready)sheetHint.Text="Не удалось узнать размер. "+ex.Message;
        }
    }

    private bool SuggestGrid(out int columns,out int rows,out bool swap)
    {
        int i=(int)Result["sheet"];
        int[] widths={320,225,297,210},heights={450,320,420,297};
        bool landscape=Result.On("horizontal");
        return SheetFit.Best(landscape?heights[i]:widths[i],landscape?widths[i]:heights[i],
            productWidth,productHeight,Result["gap"],Result["bleed"],Result.On("crop"),
            out columns,out rows,out swap);
    }

    private void SheetHint()
    {
        int columns,rows;
        bool swap;
        fillSheet.Enabled=SuggestGrid(out columns,out rows,out swap);
        if(productWidth<=0 || productHeight<=0)
            sheetHint.Text=sample.Current==null?"Загрузите файл или задайте размер изделия.":"Определяю размер изделия…";
        else if(Result["bleed"]>0 && Result["sheet"]>1)
            sheetHint.Text="Для вылетов нужна бумага SRA3 или SRA4.";
        else if(Result["bleed"]>Math.Min(productWidth,productHeight))
            sheetHint.Text="Вылет больше стороны изделия.";
        else if(!fillSheet.Enabled)
            sheetHint.Text="Изделие не помещается. Увеличьте лист или уменьшите размер.";
        else if(Result.On("crop") && Result["gap"]<4)
            sheetHint.Text="1 изделие. Для нескольких с метками нужен промежуток от 4 мм.";
        else
            sheetHint.Text=string.Format("{0:0.##} × {1:0.##} мм   ·   до {2} шт.\n{3} × {4}   ·   {5} лист",
                productWidth,productHeight,columns*rows,columns,rows,
                Result.On("horizontal")!=swap?"альбомный":"книжный");
    }

    private void FitSheet()
    {
        ReadFields();
        int columns,rows;
        bool swap;
        if(!SuggestGrid(out columns,out rows,out swap))return;
        linking=true;
        try
        {
            checks["grid"].Checked=true;
            if(swap)checks["horizontal"].Checked=!checks["horizontal"].Checked;
            numbers["cols"].Value=columns;
            numbers["rows"].Value=rows;
        }
        finally{linking=false;}
        Changed("fillSheet");
    }

    private void Changed(string key)
    {
        if(!ready || linking) return;
        if(revealTimer.Enabled)EndReveal();
        if(section=="tiles" && UpdateSeamOverlay(key))return;
        linking=true;
        if(section=="hem")
        {
            bool linked=checks["linked"].Checked;
            decimal value=numbers["hemL"].Value;
            if(linked) foreach(var input in numbers.Values) input.Value=value;
            if(key=="" || key=="linked")
            {
                fields["hemL"][2].Visible=linked;
                numbers["hemL"].SetBounds(linked?171:22,numbers["hemL"].Top,linked?110:259,numbers["hemL"].Height);
                fields["hemL"][0].Text=linked?"С каждой стороны, мм":"Слева, мм";
                foreach(string side in new[]{"hemR","hemT","hemB"}) ShowField(side,!linked);
                hemWidth.Visible=hemHeight.Visible=hemHint.Visible=linked;
            }
            if(linked)
            {
                hemWidth.Text="По ширине   +"+(2*value).ToString("0.#")+" мм";
                hemHeight.Text="По высоте    +"+(2*value).ToString("0.#")+" мм";
            }
        }
        if(section=="cutset")
        {
            if(key!="" && key!="marks" && key!="line") checks["line"].Checked=true;
            if(key=="" || key=="cutStyle")
            {
                int style=lists["cutStyle"].SelectedIndex;
                ShowField("inset",style!=2);
                ShowField("dash",style==0);
                ShowField("interval",style==0);
                cutHint.Visible=cutHint2.Visible=style==2;
                cutHint.Text="Отступ от контура";
                cutHint2.Text="0 мм";
                cutDetail.Visible=style!=0;
                cutDetail.Text=style==2?
                    "Сплошная линия повторяет силуэт макета. Перед печатью проверьте границы в предпросмотре.":
                    "Сплошная линия проходит по прямоугольной рамке макета с учётом подгиба и отступа.";
            }
        }
        if(section=="eye")
        {
            if(key!="" && key!="eyes") checks["eyes"].Checked=true;
            numbers["stepX"].Enabled=checks["eyeT"].Checked || checks["eyeB"].Checked;
            numbers["stepY"].Enabled=checks["eyeL"].Checked || checks["eyeR"].Checked;
        }
        if(section=="tiles")
        {
            PrepareSeams(key);
            checks["separate"].Enabled=checks["tiles"].Checked;
            bool count=lists["byCount"].SelectedIndex==1;
            int axis=lists["axis"].SelectedIndex;
            ShowField("tileW",!count && axis!=2); ShowField("tileH",!count && axis!=1);
            ShowField("tileCols",count && axis!=2); ShowField("tileRows",count && axis!=1);
            axisHint.Visible=axis!=0;
            axisHint.Left=axis==1?SecondColumn:22;
            axisHint.Text=axis==1?"Высота без изменений":"Ширина без изменений";
            if(partsList!=null)
            {
                ((Button)AcceptButton).Enabled=!checks["tiles"].Checked;
                size.Text="Расчёт…";partsList.Clear();partsList.ForeColor=Color.White;
            }
        }
        ReadFields();
        if(section=="grid")SheetHint();
        sample.Cut=Result.On("line");
        if(section=="eye" && key!="" && key!="eyes" && sample.Current!=null)
            sample.Setup.Forget("g"+sample.Current.Id+"_");
        if(section=="rollcfg")
        {
            sample.Setup.Forget("p");
            rollWidthLabel.Text=sample.Usable<1?"Оставьте хотя бы 1 мм для печати.":"Рабочая ширина    "+sample.Usable.ToString("0.#")+" мм";
            rollWidthLabel.ForeColor=sample.Usable<1?Color.LightSalmon:Color.White;
            ((Button)AcceptButton).Enabled=sample.Usable>=1;
        }
        linking=false;
        if(proof==null) return;
        proof.Invalidate();
        if(section=="cutset" && Result["cutStyle"]!=2 && proof.Image!=null &&
            (key=="dash" || key=="interval" || key=="inset" || key=="stroke"))
        {
            // These controls affect only the overlay, never the source pixels.
            if(tiles.Count==0) size.Text=string.Format("{0:0.##} × {1:0.##} мм\nЛиния реза  ·  {2} мм",paperW,paperH,Result["stroke"]);
            return;
        }
        revision++;
        if(!busy && !timer.Enabled) timer.Start();
    }
    private List<Target> tiles=new List<Target>();
    private List<Target> eyes=new List<Target>();
    private Target hem;
    private float paperW,paperH;
    private async Task DivisionPreview(int n)
    {
        // Only the geometry changes in this dialog. Decode the artwork once.
        if(proof.Image==null)
        {
            var display=sample.Copy();
            display.Format="PDF";
            display.Setup["tiles"]=0;
            var data=await Task.Run(()=>processor.Request("preview",display.Options,display.Current.Serialize(display.Page)));
            if(!ready)return;
            exactW=data[1];exactH=data[2];
            paperW=float.Parse(exactW,System.Globalization.CultureInfo.InvariantCulture);
            paperH=float.Parse(exactH,System.Globalization.CultureInfo.InvariantCulture);
            var original=new Target(data.Skip(6).First(a=>a.StartsWith("d")));
            bool swap=sample.Angle%180!=0;
            float w=swap?original.H:original.W,h=swap?original.W:original.H;
            fileSize.Text=string.Format("{0:0.##} × {1:0.##} мм",w,h);
            requestedSize.Text=sample.Paper==0?fileSize.Text:string.Format("{0:0.##} × {1:0.##} мм",sample.Width,sample.Height);
            divisionSize.Text=string.Format("К делению с учётом разметки    {0:0.##} × {1:0.##} мм",paperW,paperH);
            using(var bytes=new MemoryStream(Convert.FromBase64String(data[0])))
            using(var img=Image.FromStream(bytes))proof.Image=new Bitmap(img);
        }
        if(n!=revision)return;
        if(!Result.On("tiles"))
        {
            size.Text="Деление выключено";
            partsList.Text="Включите «Разделить макет в PDF», чтобы увидеть размеры частей.";
            return;
        }
        // Keep the grid editable even if the last part is too narrow for
        // an overlap. The local overlay checks widths before allowing Apply.
        var nominal=sample.Copy();
        nominal.Setup["overlap"]=0;
        var options=nominal.Options;
        var rows=await Task.Run(()=>processor.Request("division",options,exactW,exactH));
        if(!ready || n!=revision)return;
        ShowSeams(rows);
    }

    private async void Preview()
    {
        if(!ready || busy) return;
        int n=revision; busy=true;
        try
        {
            if(section=="tiles"){await DivisionPreview(n);return;}
            var display=sample.Copy();
            // Rectangles are drawn locally for responsive sliders. Contours use
            // the exact artwork path computed by the PDF rendering engine.
            if(section=="cutset" && Result["cutStyle"]!=2) display.Cut=false;
            var args=new[]{"preview",display.Options}.Concat(sample.Roll?sample.Sources():new[]{sample.Current.Serialize(sample.Page)}).ToArray();
            var data=await Task.Run(()=>processor.Request(args));
            if(!ready || n!=revision) return;
            var old=proof.Image;
            using(var bytes=new MemoryStream(Convert.FromBase64String(data[0])))
            using(var img=Image.FromStream(bytes)) proof.Image=new Bitmap(img);
            if(old!=null)old.Dispose();
            paperW=float.Parse(data[1],System.Globalization.CultureInfo.InvariantCulture);
            paperH=float.Parse(data[2],System.Globalization.CultureInfo.InvariantCulture);
            tiles=data.Skip(6).Where(a=>a.StartsWith("t,")).Select(a=>new Target(a)).ToList();
            if(section=="eye") eyes=data.Skip(6).Where(a=>a.StartsWith("g")).Select(a=>new Target(a)).ToList();
            if(section=="hem") hem=data.Skip(6).Where(a=>a.StartsWith("h,")).Select(a=>new Target(a)).FirstOrDefault();
            size.Text=string.Format("{0:0.##} × {1:0.##} мм",paperW,paperH);
            if(section=="grid" && Result.On("grid"))
                size.Text+="\nНа листе   "+(Result["cols"]*Result["rows"])+" шт.";
            else if(section=="rollcfg")
                size.Text+="\nРабочая зона  "+sample.Usable.ToString("0.#")+" мм"+(string.IsNullOrEmpty(data[4])?"":"\n"+data[4]);
            else if(section=="cutset" && sample.Cut) size.Text+="\nЛиния реза  ·  "+Result["stroke"]+" мм";
            else if(section=="eye" && Result.On("eyes"))size.Text+="\nЛюверсов  "+eyes.Count;
            else if(section=="hem" && hem!=null) size.Text+=string.Format("\nБез подгиба\n{0:0.##} × {1:0.##} мм",hem.W,hem.H);
            else if(tiles.Count>0)
                size.Text+="\nЧастей  "+tiles.Count+"\n"+string.Join("\n",tiles.Select(t=>string.Format("{0:0.##} × {1:0.##} мм",t.W,t.H)).Distinct().Take(2));
            if(hem!=null || eyes.Count>0 || (section=="cutset" && sample.Cut && Result["cutStyle"]!=2))
                RevealMarks();
            proof.Invalidate();
        }
        catch(Exception ex)
        {
            if(ready && n==revision && partsList!=null)
            {
                size.Text="Проверьте параметры";
                partsList.ForeColor=Color.FromArgb(255,166,166);
                partsList.Text=ex.Message;
            }
            else if(ready && n==revision) {size.Text=ex.Message;if(proof.Image!=null)proof.Image.Dispose();proof.Image=null;}
        }
        finally{ busy=false;if(ready && n!=revision) timer.Start(); }
    }
    // A single short fade for the first overlay. Geometry and hit testing
    // are always exact. Adjustments skip the fade and never queue transitions.
    private void RevealMarks()
    {
        if(revealed || !Visible)return;
        revealed=true;
        if(!WorkspaceView.MotionAllowed() || eyes.Count+tiles.Count+XJoins+YJoins>128)return;
        reveal=0;
        revealStart=Environment.TickCount;
        revealTimer.Start();
    }
    private void EndReveal()
    {
        revealTimer.Stop();
        reveal=1;
        if(ready)proof.Invalidate();
    }
    private void DrawMarks(object sender,PaintEventArgs e)
    {
        if(proof.Image==null || paperW<=0) return;
        float scale=Math.Min(proof.Width/paperW,proof.Height/paperH);
        float x=(proof.Width-paperW*scale)/2,y=(proof.Height-paperH*scale)/2;
        if(section=="tiles")
        {
            DrawSeams(e.Graphics);
            return;
        }
        if(section=="rollcfg")WorkspaceView.DarkenMargins(e.Graphics,x,y,scale,paperH,Result);
        int opacity=(int)(64+191*reveal);
        if(hem!=null)
        {
            using(var line=new Pen(Color.FromArgb(opacity,Color.White),1.3f))
            {
                var frame=new RectangleF(x+hem.X*scale,y+hem.Y*scale,hem.W*scale,hem.H*scale);
                e.Graphics.DrawRectangle(Pens.Black,frame.X,frame.Y,frame.Width,frame.Height);
                line.DashStyle=System.Drawing.Drawing2D.DashStyle.Dash;
                e.Graphics.DrawRectangle(line,frame.X,frame.Y,frame.Width,frame.Height);
            }
        }
        if(eyes.Count>0)
        {
            // Keep the six-millimetre holes legible on a reduced proof.
            float radius=Math.Max(2,3*scale);
            using(var highlight=new Pen(Color.FromArgb(opacity,Color.White)))
            foreach(var ring in eyes)
            {
                float l=x+ring.X*scale-radius, t=y+ring.Y*scale-radius;
                e.Graphics.DrawEllipse(Pens.Black,l-1,t-1,2*radius+2,2*radius+2);
                e.Graphics.DrawEllipse(highlight,l,t,2*radius,2*radius);
            }
        }
        using(var line=new Pen(WorkspaceView.Ink(0xd54242),1.6f))
        {
            line.DashStyle=System.Drawing.Drawing2D.DashStyle.Dash;
            foreach(var t in tiles)t.ShadeOverlap(e.Graphics,x+t.X*scale,y+t.Y*scale,scale);
            foreach(var t in tiles)e.Graphics.DrawRectangle(line,x+t.X*scale,y+t.Y*scale,t.W*scale,t.H*scale);
        }
        if(section=="cutset" && sample.Cut && Result["cutStyle"]!=2)
        {
            float inset=scale*((float)Result["inset"]+(Result.On("marks")?5:0));
            if(inset*2>=Math.Min(paperW,paperH)*scale)return;
            using(var pen=new Pen(Color.FromArgb(opacity,Color.Black),Math.Max(1f,(float)Result["stroke"]*scale)))
            {
                if(Result["cutStyle"]==0)
                    pen.DashPattern=new[]{Math.Max(2.5f,(float)Result["dash"]*scale/pen.Width),Math.Max(1.6f,(float)Result["interval"]*scale/pen.Width)};
                e.Graphics.DrawRectangle(pen,x+inset,y+inset,paperW*scale-2*inset,paperH*scale-2*inset);
            }
        }
    }
}

internal sealed class ValueRail : Control
{
    private readonly NumericUpDown input;
    private readonly decimal limit;
    private readonly Color tint;
    internal ValueRail(NumericUpDown n,decimal max,int primary)
    {
        input=n;limit=max;
        tint=DialogGlass.Tint(WorkspaceView.Ink(primary),Color.White,.45f);
        DoubleBuffered=true;Cursor=Cursors.Hand;TabStop=false;
        n.ValueChanged+=(s,e)=>Invalidate();
        n.EnabledChanged+=(s,e)=>{Enabled=n.Enabled;Invalidate();};
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        var g=e.Graphics;
        g.SmoothingMode=System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
        int end=Width-9,mid=Height/2;
        float fraction=(float)((Math.Min(limit,input.Value)-input.Minimum)/(limit-input.Minimum));
        fraction=(float)Math.Pow(fraction,1.0/3);
        float x=8+(end-8)*fraction;
        using(var pen=new Pen(WorkspaceView.Ink(0x555458),4))
        {
            pen.StartCap=pen.EndCap=System.Drawing.Drawing2D.LineCap.Round;
            g.DrawLine(pen,8,mid,end,mid);
            pen.Color=Enabled?tint:Color.Gray;
            g.DrawLine(pen,8,mid,x,mid);
        }
        g.FillEllipse(Enabled?Brushes.White:Brushes.Gray,x-6,mid-6,12,12);
    }
    private void Set(int x)
    {
        var fraction=Math.Max(0,Math.Min(1,(x-8)/(decimal)(Width-17)));
        // Give fine adjustments more space at the low end of wide millimetre ranges.
        fraction=fraction*fraction*fraction;
        var v=input.Minimum+fraction*(limit-input.Minimum);
        input.Value=Math.Round(v,input.DecimalPlaces);
    }
    protected override void OnMouseDown(MouseEventArgs e){if(e.Button==MouseButtons.Left){Capture=true;Set(e.X);}}
    protected override void OnMouseMove(MouseEventArgs e){if(Capture&&e.Button==MouseButtons.Left)Set(e.X);}
    protected override void OnMouseUp(MouseEventArgs e){Capture=false;}
}
