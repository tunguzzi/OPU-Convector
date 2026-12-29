using System;
using System.IO;
using System.Drawing;
using System.Linq;
using System.Windows.Forms;
using System.Globalization;
using System.Collections.Generic;
using System.Threading.Tasks;

internal sealed partial class MainWindow
{
    private readonly Dictionary<string,decimal> mixedMemory = new Dictionary<string,decimal>();
    private void OpenMixed()
    {
        if(State.Wide || State.Current==null || ui.Busy) return;
        using(var form=new MixedDialog(State,previewProcessor,ui.Primary,mixedMemory))
            if(form.ShowDialog(this)==DialogResult.OK && form.Output!=null)
                Save(null,false,form.Output);
    }
}

internal sealed class MixedDialog:PrintDialog
{
    internal Job Output;
    readonly Job job;
    readonly Processor worker;
    readonly Dictionary<string,decimal> memory;
    readonly Timer timer=new Timer { Interval=110 };
    readonly int[] runs;
    readonly decimal[] widths,heights;
    readonly int[] fits,colors;
    readonly ListBox list;
    readonly ComboBox paper,orientation,fit,color;
    readonly NumericUpDown width,height,amount,margin,gap,bleed;
    readonly CheckBox marks,original;
    readonly PictureBox proof;
    readonly Label caption,summary,issue;
    readonly Button prev,next,save;
    bool ready,loading;
    int side,revision,total;

    decimal Read(string key,decimal fallback)
    {
        decimal value;
        return memory.TryGetValue(key,out value)?value:fallback;
    }
    NumericUpDown Number(string title,int x,int y,int w,decimal initial,decimal min,decimal max,int places=1)
    {
        Caption(title,x,y,w);
        var field=new LiveNumber{Left=x,Top=y+27,Width=w,Minimum=min,Maximum=max,DecimalPlaces=places,
            BackColor=WorkspaceView.Ink(WorkspaceView.Raised),ForeColor=Color.White,
            Value=Math.Max(min,Math.Min(max,initial))};
        field.Enter+=(s,e)=>field.Select(0,field.Text.Length);
        field.ValueChanged+=(s,e)=>UpdateProof();
        Controls.Add(field);
        return field;
    }
    ComboBox Choice(string title,int x,int y,int w,string[] choices,int initial)
    {
        Caption(title,x,y,w);
        var field=new ComboBox{Left=x,Top=y+27,Width=w,DropDownStyle=ComboBoxStyle.DropDownList,
           BackColor=WorkspaceView.Ink(WorkspaceView.Raised),ForeColor=Color.White,FlatStyle=FlatStyle.Flat};
        field.Items.AddRange(choices);
        field.SelectedIndex=initial;
        field.SelectedIndexChanged+=(s,e)=>UpdateProof();
        Controls.Add(field);
        return field;
    }
    CheckBox Check(string title,int x,int y,int w,bool initial)
    {
        var box=new CheckBox{Left=x,Top=y,Width=w,Height=30,Checked=initial,Text=title,FlatStyle=FlatStyle.Flat};
        box.CheckedChanged+=(s,e)=>UpdateProof();
        Controls.Add(box);
        return box;
    }
    internal MixedDialog(Job state,Processor processor,int primary,Dictionary<string,decimal> last)
        :base("Разные макеты на листе",1024,628,primary)
    {
        job=state.Copy();
        worker=processor;
        memory=last;
        var area=Screen.FromPoint(Cursor.Position).WorkingArea;
        AutoScroll=true;
        AutoScrollMinSize=ClientSize;
        ClientSize=new Size(Math.Min(1024,area.Width-20),Math.Min(628,area.Height-58));
        Caption(Text,22,12,460,true);
        summary=Caption("",520,12,480,true);
        paper=Choice("Бумага",22,51,228,new[]{"SRA3   ·   320 × 450","SRA4   ·   225 × 320","A3   ·   297 × 420","A4   ·   210 × 297"},(int)Read("sheet",job.Setup["sheet"]));
        orientation=Choice("Ориентация листа",262,51,228,new[]{"Книжная","Альбомная"},(int)Read("orient",job.Setup["horizontal"]));
        margin=Number("Поля, мм",22,112,102,Read("margin",3),0,100);
        gap=Number("Зазор, мм",135,112,102,Read("gap",job.Setup["gap"]),0,200);
        bleed=Number("Вылет, мм",248,112,102,Read("bleed",job.Setup["bleed"]),0,30);
        marks=Check("Метки реза",365,137,136,Read("marks",job.Setup["crop"])!=0);
        Caption("Настройки каждого файла",22,184,464,true);
        int n=job.Files.Count;
        runs=new int[n];widths=new decimal[n];heights=new decimal[n];fits=new int[n];colors=new int[n];
        list=new ListBox {Left=22,Top=218,Width=468,Height=136,IntegralHeight=false,BorderStyle=BorderStyle.None,
            BackColor=WorkspaceView.Ink(WorkspaceView.Low),ForeColor=Color.White,DrawMode=DrawMode.OwnerDrawFixed,ItemHeight=27};
        list.DrawItem+=PaintItem;
        var current=state.Copy();
        for(int i=0;i<n;i++)
        {
            current.Select(i);
            var f=job.Files[i];
            string id=f.Id+":";
            runs[i]=(int)Read(id+"qty",1);
            widths[i]=Read(id+"w",current.Width);
            heights[i]=Read(id+"h",current.Height);
            fits[i]=(int)Read(id+"fit",current.Fit);
            colors[i]=(int)Read(id+"color",current.Color);
            list.Items.Add(f.Name);
        }
        Controls.Add(list);
        amount=Number("Тираж, шт.",22,368,118,1,1,10000,0);
        width=Number("Ширина, мм",152,368,160,90,1,100000,2);
        height=Number("Высота, мм",324,368,166,50,1,100000,2);
        original=Check("Размер по файлу",22,433,192,true);
        Caption("Тираж для каждой страницы",224,434,267);
        fit=Choice("Размещение",22,480,228,Job.Placement,0);
        color=Choice("Цвет",262,480,228,Job.Colors,0);
        CancelButton=ActionButton("Закрыть",22,565,160,DialogResult.Cancel);
        var all=ActionButton("Применить размер ко всем",193,565,297,DialogResult.None);
        all.Click+=(s,e)=>{
            int i=list.SelectedIndex;
            for(int j=0;j<n;j++){widths[j]=widths[i];heights[j]=heights[i];}
            UpdateProof();
        };
        proof=new PictureBox{Left=520,Top=53,Width=481,Height=375,SizeMode=PictureBoxSizeMode.Zoom,BackColor=WorkspaceView.Ink(WorkspaceView.Low)};
        Controls.Add(proof);
        caption=Caption("",520,438,481,true);
        issue=Caption("",520,473,481);
        issue.Height=76;
        issue.TextAlign=ContentAlignment.TopLeft;
        issue.AutoEllipsis=false;
        prev=ActionButton("‹ Назад",520,565,125,DialogResult.None);
        next=ActionButton("Вперёд ›",655,565,128,DialogResult.None);
        prev.Click+=(s,e)=>{if(side>0){side--;UpdateProof(false);}};
        next.Click+=(s,e)=>{if(side+1<total){side++;UpdateProof(false);}};
        save=ActionButton("К проверке",794,565,207,DialogResult.OK);
        AcceptButton=save;
        timer.Tick+=(s,e)=>{timer.Stop();ShowProof();};
        FormClosing+=(s,e)=>{
            if(DialogResult!=DialogResult.OK)return;
            if(!save.Enabled || Output==null){e.Cancel=true;return;}
            memory.Clear();
            memory["sheet"]=paper.SelectedIndex;memory["orient"]=orientation.SelectedIndex;
            memory["gap"]=gap.Value;memory["bleed"]=bleed.Value;memory["margin"]=margin.Value;
            memory["marks"]=marks.Checked?1:0;
            for(int i=0;i<n;i++)
            {
                string key=job.Files[i].Id+":";
                memory[key+"qty"]=runs[i];memory[key+"w"]=widths[i];memory[key+"h"]=heights[i];
                memory[key+"fit"]=fits[i];memory[key+"color"]=colors[i];
            }
        };
        FormClosed+=(s,e)=>{ready=false;timer.Dispose();if(proof.Image!=null)proof.Image.Dispose();};
        list.SelectedIndexChanged+=(s,e)=>Pick();
        list.SelectedIndex=job.Selected;
        UpdateProof();
    }
    void PaintItem(object sender,DrawItemEventArgs e)
    {
        int i=e.Index;
        if(i<0)return;
        var rect=e.Bounds;
        using(var b=new SolidBrush((e.State&DrawItemState.Selected)!=0?WorkspaceView.Ink(Primary):list.BackColor))
            e.Graphics.FillRectangle(b,rect);
        string info=(widths[i]==0?"По файлу":widths[i].ToString("0.##")+" × "+heights[i].ToString("0.##"))+"   ·   × "+runs[i];
        var style=TextFormatFlags.NoPrefix|TextFormatFlags.VerticalCenter|TextFormatFlags.EndEllipsis|TextFormatFlags.SingleLine;
        TextRenderer.DrawText(e.Graphics,(i+1)+"   "+job.Files[i].Name,Font,new Rectangle(rect.X+6,rect.Y,rect.Width-208,rect.Height),Color.White,style);
        TextRenderer.DrawText(e.Graphics,info,Font,new Rectangle(rect.Right-198,rect.Y,191,rect.Height),Color.White,style|TextFormatFlags.Right);
    }
    void Pick()
    {
        int i=list.SelectedIndex;
        if(i<0)return;
        ready=false;
        amount.Value=runs[i];
        original.Checked=widths[i]==0;
        width.Enabled=height.Enabled=fit.Enabled=!original.Checked;
        width.Value=original.Checked?90:widths[i];height.Value=original.Checked?50:heights[i];
        fit.SelectedIndex=fits[i];color.SelectedIndex=colors[i];
        ready=true;
    }
    void UpdateProof(bool reset=true)
    {
        if(!ready)return;
        int i=list.SelectedIndex;
        if(i<0)return;
        width.Enabled=height.Enabled=fit.Enabled=!original.Checked;
        runs[i]=(int)amount.Value;
        widths[i]=original.Checked?0:width.Value;heights[i]=original.Checked?0:height.Value;
        fits[i]=fit.SelectedIndex;colors[i]=color.SelectedIndex;
        list.Invalidate();
        if(reset)side=0;
        save.Enabled=prev.Enabled=next.Enabled=false;
        Output=null;issue.Text="";caption.Text="Собираю листы…";
        revision++;timer.Stop();if(!loading)timer.Start();
    }
    Job Prepare()
    {
        var result=job.Copy();
        result.Format="PDF";result.Merge=true;
        int ix=paper.SelectedIndex;
        int w=new[]{320,225,297,210}[ix],h=new[]{450,320,420,297}[ix];
        bool swap=orientation.SelectedIndex==1;
        string config=string.Format(CultureInfo.InvariantCulture,
            "PDF,auto,0,0,fit,0,0,0,0;mode=grid;press=mixed;sheetW={0};sheetH={1};gap={2};bleed={3};marks={4};margin={5};threshold={6}",
            swap?h:w,swap?w:h,gap.Value,bleed.Value,marks.Checked?1:0,margin.Value,job.Setup["dpiDigital"]);
        var settings=Enumerable.Range(0,runs.Length).Select(i=>string.Format(CultureInfo.InvariantCulture,
            "item{0}={1}:{2}:{3}:{4}:{5}",i,runs[i],widths[i],heights[i],
            new[]{"fit","fill","actual","stretch"}[fits[i]],colors[i]==0?"auto":Job.Colors[colors[i]]));
        result.PressOptions=config+";"+string.Join(";",settings);
        return result;
    }
    async void ShowProof()
    {
        if(!ready || loading)return;
        int token=revision;loading=true;
        try
        {
            var output=Prepare();
            var args=new[]{"preview",output.Options+";proofSide="+side}.Concat(output.Sources()).ToArray();
            var data=await Task.Run(()=>worker.Request(args));
            if(!ready || token!=revision)return;
            var old=proof.Image;
            using(var stream=new MemoryStream(Convert.FromBase64String(data[0])))
            using(var img=Image.FromStream(stream))proof.Image=new Bitmap(img);
            if(old!=null)old.Dispose();
            total=int.Parse(data[1]);
            summary.Text=data[2];caption.Text=data[3];
            issue.ForeColor=WorkspaceView.Ink(WorkspaceView.Quiet);
            issue.Text="Без лишних копий. Заполнение учитывает площадь изделий без припусков. Печать в масштабе 100%.";
            prev.Enabled=side>0;next.Enabled=side+1<total;
            Output=output;save.Enabled=true;
        }
        catch(Exception ex)
        {
            if(!ready || token!=revision)return;
            if(proof.Image!=null)proof.Image.Dispose();
            proof.Image=null;caption.Text="Проверьте параметры";summary.Text="";
            issue.ForeColor=Color.FromArgb(255,185,164);issue.Text=ex.Message;
        }
        finally{loading=false;if(ready && token!=revision)timer.Start();}
    }
}
