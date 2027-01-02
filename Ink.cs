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
    private readonly decimal[] inkCaps={300m,300m};

    private void OpenInk()
    {
        if(ui.Busy || State.Current==null)return;
        int mode=State.Wide?1:0;
        var protect=State.Files.Concat(otherJob.Files).SelectMany(f=>new[]{f.FilePath,f.Origin});
        using(var form=new InkDialog(State,processor,ui.Primary,inkCaps[mode],protect))
        {
            form.ShowDialog(this);
            inkCaps[mode]=form.Limit;
        }
    }
}

internal sealed class InkDialog : PrintDialog
{
    readonly Input source;
    readonly Processor worker;
    readonly HashSet<string> inputs;
    readonly PictureBox preview;
    readonly ComboBox plates;
    readonly Label title,stats,area,method,meta,alert,message,legend;
    readonly NumericUpDown cap,dpi;
    readonly Button prev,next,save,close,check;
    readonly Button separations,coverage,solo,showAll;
    readonly CheckedListBox channels;
    readonly Control[] adjustmentControls,channelControls;
    bool channelMode,filling;
    readonly CheckBox all;
    readonly Timer timer=new Timer {Interval=360};
    int page;
    bool running,closing;
    string[] info;
    internal decimal Limit {get{return cap.Value;}}

    NumericUpDown Number(int x,int y,int min,int max,decimal val)
    {
        var field=new LiveNumber{Left=x,Top=y,Width=155,Minimum=min,Maximum=max,Value=val,
            BackColor=WorkspaceView.Ink(WorkspaceView.Raised),ForeColor=Color.White};
        Controls.Add(field);
        field.Enter+=(s,e)=>field.Select(0,field.Text.Length);
        field.ValueChanged+=(s,e)=>Changed();
        return field;
    }

    internal InkDialog(Job job,Processor processor,int color,decimal limit,IEnumerable<string> paths)
        :base("Тонер и каналы",984,626,color)
    {
        source=job.Current;page=job.Page;worker=processor;
        inputs=new HashSet<string>(paths,StringComparer.OrdinalIgnoreCase);
        var screen=Screen.FromPoint(Cursor.Position).WorkingArea;
        AutoScroll=true;AutoScrollMinSize=ClientSize;
        ClientSize=new Size(Math.Min(ClientSize.Width,screen.Width-20),Math.Min(ClientSize.Height,screen.Height-58));

        Caption(Text,22,12,212,true);
        title=Caption("",237,12,source.Type=="PDF"?370:720);
        preview=new PictureBox{Left=22,Top=56,Width=515,Height=392,SizeMode=PictureBoxSizeMode.Zoom,
            BackColor=WorkspaceView.Ink(WorkspaceView.Low)};
        Controls.Add(preview);
        reveal.Tick+=(s,e)=>{
            if(unchecked(Environment.TickCount-shownAt)>=140)reveal.Stop();
            preview.Invalidate();
        };
        preview.Paint+=(s,e)=>{
            if(!reveal.Enabled)return;
            int age=unchecked(Environment.TickCount-shownAt);
            if(age<0 || age>=140)return;
            float t=1-age/140f;
            using(var tint=new SolidBrush(Color.FromArgb((int)(135*t*t),preview.BackColor)))
                e.Graphics.FillRectangle(tint,preview.ClientRectangle);
        };
        plates=new ComboBox{Left=22,Top=463,Width=277,DropDownStyle=ComboBoxStyle.DropDownList,
            FlatStyle=FlatStyle.Flat,BackColor=WorkspaceView.Ink(WorkspaceView.Raised),ForeColor=Color.White};
        Controls.Add(plates);
        plates.SelectedIndexChanged+=(s,e)=>ShowPlate();
        prev=ActionButton("‹ Назад",310,457,108,DialogResult.None);
        next=ActionButton("Вперёд ›",429,457,108,DialogResult.None);
        prev.Click+=(s,e)=>{page--;Changed();};
        next.Click+=(s,e)=>{page++;Changed();};
        legend=Caption("",22,507,516);
        message=Caption("",22,544,515);message.Height=65;message.AutoEllipsis=false;

        var common=new HashSet<Control>(Controls.Cast<Control>());
        Caption(job.Wide?"Широкоформатная печать":"Konica Minolta AccurioPrint C4065",560,50,403,true);
        Caption("Лимит CMYK, %",560,90,189);
        cap=Number(560,119,100,400,limit);
        if(source.Type=="PDF")
        {
            Caption("Растр PDF, DPI",767,90,180);
            dpi=Number(767,119,36,1200,300);
        }
        var hint=Caption("300% — пример. Задайте предел для материала и профиля печати.",560,154,400);
        hint.Height=51;hint.AutoEllipsis=false;
        method=Caption("",560,214,400,true);
        meta=Caption("",560,244,400);
        stats=Caption("",560,278,400,true);
        area=Caption("",560,309,400);
        alert=Caption("",560,339,400);
        alert.Height=85;alert.AutoEllipsis=false;alert.ForeColor=Color.FromArgb(255,201,178);
        var explain=Caption("Коррекция уменьшает только C, M и Y в зонах превышения. Чёрный канал сохраняется.",560,425,400);
        explain.Height=53;explain.AutoEllipsis=false;
        all=new CheckBox{Left=560,Top=484,Width=405,Height=31,FlatStyle=FlatStyle.Flat,
            Visible=source.Pages.Length>1,Text="Все выбранные страницы файла  ·  "+source.Pages.Length};
        Controls.Add(all);
        all.CheckedChanged+=(s,e)=>EnableActions();
        check=ActionButton("Проверить",560,519,147,DialogResult.None);
        check.Click+=(s,e)=>{timer.Stop();Run(null);};
        save=ActionButton("Исправить в TIFF…",717,519,245,DialogResult.None);
        save.BackColor=WorkspaceView.Ink(color);
        save.Click+=(s,e)=>SaveCopy();
        adjustmentControls=Controls.Cast<Control>().Where(c=>!common.Contains(c)).ToArray();
        if(source.Type=="PDF")
        {
            channelMode=true;
            separations=ActionButton("Каналы PDF",620,6,168,DialogResult.None);
            coverage=ActionButton("Покрытие",796,6,166,DialogResult.None);
            separations.Click+=(s,e)=>SwitchTab(true);
            coverage.Click+=(s,e)=>SwitchTab(false);
            var heading=Caption("Видимые краски",560,58,402,true);
            channels=new CheckedListBox{Left=560,Top=98,Width=402,Height=245,BorderStyle=BorderStyle.None,
                CheckOnClick=true,IntegralHeight=false,HorizontalScrollbar=true,
                BackColor=WorkspaceView.Ink(WorkspaceView.Low),ForeColor=Color.White};
            Controls.Add(channels);
            channels.ItemCheck+=(s,e)=>{if(!filling)QueueChannels();};
            solo=ActionButton("Только выбранный",560,356,223,DialogResult.None);
            showAll=ActionButton("Включить все",793,356,169,DialogResult.None);
            solo.Click+=(s,e)=>SelectChannels(channels.SelectedIndex);
            showAll.Click+=(s,e)=>SelectChannels(-1);
            var about=Caption("Плашки выделены красным. Один канал показан в оттенках серого. Чем темнее, тем больше краски.",560,402,402);
            about.Height=78;about.AutoEllipsis=false;
            var help=Caption("Для проверки лимита тонера и экспорта TIFF откройте «Покрытие».",560,490,402);
            help.Height=61;help.AutoEllipsis=false;
            var note=Caption("Только просмотр",22,464,268,true);
            channelControls=new Control[]{heading,channels,solo,showAll,about,help,note};
            ApplyTab();
        }
        close=ActionButton("Закрыть",560,571,147,DialogResult.None);
        close.Click+=(s,e)=>{if(running)Stop();else Close();};
        Caption("До раскладки и разметки",717,579,245);
        CancelButton=close;
        close.DialogResult=DialogResult.None;
        timer.Tick+=(s,e)=>{timer.Stop();Run(null);};
        FormClosing+=(s,e)=>{if(running){e.Cancel=true;closing=true;Stop();}};
        FormClosed+=(s,e)=>{timer.Dispose();ReplaceImage(null);reveal.Dispose();};
        Shown+=(s,e)=>{timer.Stop();Run(null);};
        Changed();
        timer.Stop();
    }

    void SwitchTab(bool showChannels)
    {
        if(running || channelMode==showChannels)return;
        channelMode=showChannels;
        ApplyTab();
        Changed();timer.Stop();Run(null);
    }

    void ApplyTab()
    {
        foreach(var c in adjustmentControls)c.Visible=!channelMode;
        all.Visible=source.Pages.Length>1 && !channelMode;
        foreach(var c in channelControls)c.Visible=channelMode;
        plates.Visible=!channelMode;
        separations.BackColor=WorkspaceView.Ink(channelMode?Primary:WorkspaceView.Raised);
        coverage.BackColor=WorkspaceView.Ink(channelMode?WorkspaceView.Raised:Primary);
    }

    void SelectChannels(int index)
    {
        filling=true;
        for(int i=0;i<channels.Items.Count;i++)channels.SetItemChecked(i,index<0 || index==i);
        filling=false;
        QueueChannels();
    }

    void QueueChannels()
    {
        timer.Stop();timer.Interval=65;timer.Start();
    }

    async Task ReadChannels()
    {
        string mask=string.Concat(Enumerable.Range(0,channels.Items.Count).Select(i=>channels.GetItemChecked(i)?"1":"0"));
        string item=source.Serialize(page);
        message.Text="Готовлю цветоделения PDF…";
        var data=await Task.Run(()=>worker.Request("ink","plates",item,"300","300",mask));
        if(mask.Length==0)
        {
            filling=true;
            try
            {
                foreach(string name in data.Skip(1))channels.Items.Add(name,true);
                channels.SelectedIndex=0;
            }
            finally{filling=false;}
        }
        using(var stream=new MemoryStream(Convert.FromBase64String(data[0])))
        using(var image=Image.FromStream(stream))ReplaceImage(new Bitmap(image));
        legend.Text="CMYK    ·    Плашки  "+(channels.Items.Count-4)+"    ·    Включено  "+channels.CheckedItems.Count+" из "+channels.Items.Count;
        legend.ForeColor=WorkspaceView.Ink(WorkspaceView.Quiet);
        message.Text="Цветоделение Ghostscript. Цвета RGB в PDF пересчитываются в CMYK. На печатной машине результат зависит от профиля.";
    }

    void Changed()
    {
        info=null;
        if(channels!=null)channels.Items.Clear();
        ReplaceImage(null);
        title.Text=source.Name+"    ·    Страница "+(source.Pages[page]+1)+" из "+source.TotalPages;
        meta.Text=stats.Text=area.Text=alert.Text=method.Text=legend.Text="";
        message.Text="Пересчёт…";
        EnableActions();
        timer.Stop();timer.Interval=channelMode?70:360;timer.Start();
    }

    void EnableActions()
    {
        prev.Enabled=!running && page>0;
        next.Enabled=!running && page<source.Pages.Length-1;
        save.Enabled=!running && info!=null && (info[6]!="0" || all.Checked);
        plates.Enabled=info!=null && !running;
        cap.Enabled=check.Enabled=all.Enabled=!running;
        if(channels!=null)
        {
            separations.Enabled=coverage.Enabled=!running;
            channels.Enabled=solo.Enabled=showAll.Enabled=!running && channels.Items.Count>0;
        }
        if(dpi!=null)dpi.Enabled=!running;
        close.Text=running?"Отменить":"Закрыть";
        close.Enabled=true;
    }

    readonly System.Windows.Forms.Timer reveal=new System.Windows.Forms.Timer{Interval=16};
    int shownAt;
    void ReplaceImage(Image image)
    {
        reveal.Stop();
        if(image!=null && WorkspaceView.MotionAllowed())
        {
            shownAt=Environment.TickCount;
            reveal.Start();
        }
        var old=preview.Image;
        preview.Image=image;
        if(old!=null)old.Dispose();
    }

    void ShowPlate()
    {
        int i=plates.SelectedIndex;
        if(info==null || i<0)return;
        using(var memory=new MemoryStream(Convert.FromBase64String(info[8+i])))
        using(var img=Image.FromStream(memory))ReplaceImage(new Bitmap(img));
        legend.Text=i==0?"Красным выделены участки выше лимита CMYK":
            i<3?"Экранная цветопроба по профилю CMYK":"Чем темнее участок, тем больше значение канала";
        legend.ForeColor=i==0?Color.FromArgb(255,126,150):WorkspaceView.Ink(WorkspaceView.Quiet);
    }

    void Stop()
    {
        close.Enabled=false;
        message.Text="Останавливаю…";
        worker.Cancel();
    }

    async void Run(string path)
    {
        if(running)return;
        bool saving=path!=null;
        running=true;
        worker.Cancelled=false;
        EnableActions();
        message.Text=saving?"Сохраняю копию…":"Проверяю покрытие всех пикселей страницы…";
        try
        {
            if(channelMode){await ReadChannels();return;}
            string item=source.Serialize(saving && all.Checked?-1:page);
            string threshold=Limit.ToString("0",CultureInfo.InvariantCulture);
            string density=dpi==null?"300":dpi.Value.ToString("0",CultureInfo.InvariantCulture);
            var request=new[]{"ink",saving?"save":"view",item,threshold,density,
                saving?Processor.Encode(path):"",saving?info[0]:""};
            var data=await Task.Run(()=>worker.Request(request));
            if(saving)
            {
                message.Text="Сохранено страниц в TIFF  ·  "+data[0]+"\n"+Path.GetFileName(path);
                return;
            }
            int selected=plates.SelectedIndex;
            info=data;
            method.Text=data[1];meta.Text=data[2];alert.Text=data[3];
            stats.Text=data[4];area.Text=data[5];
            plates.Items.Clear();
            plates.Items.AddRange(data[7].Split('|'));
            plates.SelectedIndex=selected>=0 && selected<plates.Items.Count?selected:0;
            message.Text=data[6]=="0"?"На этой странице превышений нет.":
                "Проверьте вид «После коррекции». Оттенок может измениться. Сохранится отдельная копия.";
        }
        catch(OperationCanceledException){message.Text="Операция отменена.";}
        catch(Exception ex)
        {
            if(!saving){info=null;ReplaceImage(null);}
            message.Text=ex.Message;
        }
        finally
        {
            worker.Cancelled=false;
            running=false;
            EnableActions();
            if(closing)Close();
        }
    }

    void SaveCopy()
    {
        if(info==null || running)return;
        string stem=Path.GetFileNameWithoutExtension(source.Name)+"_CMYK_"+(int)Limit;
        if(source.TotalPages>1 && !all.Checked)stem+="_стр_"+(source.Pages[page]+1);
        if(source.Type=="PDF" || all.Checked)
        {
            var text=source.Type=="PDF"
                ?"В отдельном TIFF страницы PDF станут растром "+(int)dpi.Value+" DPI через RGB и FOGRA39. Мелкие детали, плашечные краски, вектор и слои могут быть утрачены. Значения каналов исходного PDF могут отличаться.\n\n"
                :"Настройки применятся и к непросмотренным страницам. Слои редактора будут сведены.\n\n";
            if(all.Checked)text+="Страниц в TIFF — "+source.Pages.Length+". Для многостраничной копии используется BigTIFF.\n\n";
            if(MessageBox.Show(this,text+"Сохранить отдельный TIFF?",Text,MessageBoxButtons.OKCancel,MessageBoxIcon.Information)!=DialogResult.OK)return;
        }
        using(var dialog=new SaveFileDialog {Title="Копия с ограничением CMYK",FileName=stem+".tif",
            Filter="TIFF (*.tif, *.tiff)|*.tif;*.tiff",DefaultExt="tif",RestoreDirectory=true,
            AddExtension=true,OverwritePrompt=true})
        {
            if(dialog.ShowDialog(this)!=DialogResult.OK)return;
            if(inputs.Contains(dialog.FileName))
            {
                MessageBox.Show(this,"Выберите новое имя. Файл уже открыт в программе.",Text);
                return;
            }
            Run(dialog.FileName);
        }
    }
}

