using System;
using System.IO;
using System.Drawing;
using System.Linq;
using System.Collections.Generic;
using System.Globalization;
using System.Threading.Tasks;
using System.Windows.Forms;

internal sealed partial class MainWindow
{
    private async Task<string[]> ProcessJob(string[] request,string title)
    {
        using (var work=new WorkProgress(this,ui,processor,title,false))
            return await Task.Run(()=>processor.Request(request));
    }

    private void StopWork()
    {
        if(!ui.CanCancel || ui.Stopping) return;
        ui.Stopping=true;
        processor.Cancel();
        Invalidate();
    }

    private void Coordinates()
    {
        var t=ui.ActiveTarget;
        if(t==null || !State.Roll) return;
        using(var d=new PairDialog("Координаты макета","X от левого края, мм","Y от верхнего края, мм",
            (decimal)t.X,(decimal)t.Y,ui.Primary,false,State.Setup["rollW"]-State.Setup["rollR"]-(decimal)t.W,State.Setup["rollL"]))
        {
            if(d.ShowDialog(this)!=DialogResult.OK) return;
            Remember();
            foreach(var o in ui.Targets.Where(x=>x.Key.StartsWith("p"))) State.Setup.Positions[o.Key]=o.Coords(0,0);
            State.Setup.Positions[t.Key]=d.A.Value.ToString(CultureInfo.InvariantCulture)+":"+d.B.Value.ToString(CultureInfo.InvariantCulture);
            ui.SelectedObject=t.Key;
            RefreshPreview();
        }
    }
    private async void Estimate()
    {
        if(ui.Busy || State.Current==null) return;
        using(var d=new PairDialog("Расчёт тиража",State.Roll?"Повторов раскладки":"Экземпляров на страницу",
            "Запас, шт.",State.Setup["copies"],State.Setup["spare"],ui.Primary,true,1000000))
        {
            if(d.ShowDialog(this)!=DialogResult.OK) return;
            State.Setup["copies"]=d.A.Value;
            State.Setup["spare"]=d.B.Value;
        }
        var req=new[]{"estimate",State.Options}.Concat(State.Sources()).ToArray();
        ui.Busy=true;
        ui.Status="Рассчитываю тираж…";
        Invalidate();
        try
        {
            var r=await ProcessJob(req,"Расчёт тиража");
            using(var d=new ReviewDialog("Расход материала",r[1],"",ui.Primary,true,true))
                d.ShowDialog(this);
        }
        catch(OperationCanceledException){}
        catch(Exception ex){MessageBox.Show(this,ex.Message,"Расчёт тиража");}
        finally{ui.Busy=false;ui.Status="";Invalidate();}
    }
    private void Preset()
    {
        try
        {
            using(var d=new PresetDialog(State,ui.Primary))
            {
                if(d.ShowDialog(this)!=DialogResult.OK || d.Result==null) return;
                Remember();
                State.ApplyPreset(d.Result);
                ui.Status="Применён пресет   ·   "+d.Chosen;
                RefreshPreview();
            }
        }
        catch(Exception ex){MessageBox.Show(this,ex.Message,"Пресеты");}
    }
}
internal sealed class PresetDialog : PrintDialog
{
    internal string Result,Chosen;
    private ListBox names;
    private TextBox edit;
    private Presets presets;
    internal PresetDialog(Job job,int primary):base("Пресеты",540,410,primary)
    {
        presets=new Presets(job.Wide);
        Caption(job.Wide?"Широкоформатная печать":"Цифровая печать",20,15,480,true);
        names=new ListBox {Left=22,Top=55,Width=496,Height=157,IntegralHeight=false,
            BackColor=WorkspaceView.Ink(WorkspaceView.Low),ForeColor=Color.White,BorderStyle=BorderStyle.None};
        Controls.Add(names);
        Caption("Название пресета",20,221,490);
        edit=new TextBox {Left=22,Top=252,Width=496,MaxLength=70,BackColor=WorkspaceView.Ink(WorkspaceView.Raised),ForeColor=Color.White};
        Controls.Add(edit);
        names.SelectedIndexChanged+=(s,e)=>edit.Text=(string)names.SelectedItem??"";
        var save=ActionButton("Сохранить текущие настройки",22,294,335,DialogResult.None);
        var delete=ActionButton("Удалить",368,294,150,DialogResult.None);
        var apply=ActionButton("Применить",343,353,175,DialogResult.None);
        CancelButton=ActionButton("Закрыть",22,353,142,DialogResult.Cancel);
        apply.BackColor=WorkspaceView.Ink(primary);
        Action refresh=()=>{names.Items.Clear(); names.Items.AddRange(presets.Items.Keys.Cast<object>().ToArray());};
        refresh();
        save.Click+=(s,e)=>{
            string key=edit.Text.Trim().Replace("\t"," ");
            if(key.Length==0){edit.Focus();return;}
            if(presets.Items.ContainsKey(key) && MessageBox.Show(this,"Обновить пресет «"+key+"»?",Text,MessageBoxButtons.YesNo)!=DialogResult.Yes) return;
            try{
                presets.Items[key]=job.PresetData();presets.Write();refresh();names.SelectedItem=key;
            }catch(Exception err){MessageBox.Show(this,err.Message,Text);}
        };
        delete.Click+=(s,e)=>{
            if(names.SelectedItem==null) return;
            string key=(string)names.SelectedItem;
            if(MessageBox.Show(this,"Удалить пресет «"+key+"»?",Text,MessageBoxButtons.YesNo)!=DialogResult.Yes) return;
            try{presets.Items.Remove(key);presets.Write();refresh();edit.Clear();}
            catch(Exception err){MessageBox.Show(this,err.Message,Text);}
        };
        apply.Click+=(s,e)=>{
            if(names.SelectedItem==null)return;
            Chosen=(string)names.SelectedItem;
            Result=presets.Items[Chosen];DialogResult=DialogResult.OK;
        };
        names.DoubleClick+=(s,e)=>apply.PerformClick();
    }
}

internal sealed class PairDialog : PrintDialog
{
    internal NumericUpDown A,B;
    internal PairDialog(string title,string first,string second,decimal a,decimal b,int primary,bool count,decimal max,decimal left=0)
        :base(title,534,240,primary)
    {
        Caption(title,19,15,490,true);
        Caption(first,19,56,260);Caption(second,277,56,240);
        A=Number(22,a,count?1:left,Math.Max(left,max),count);
        B=Number(280,b,0,1000000,count);
        Caption(count?"Расчёт по текущей раскладке без изменения файлов.":"От края рулона   ·   X от "+left.ToString("0.##")+" до "+max.ToString("0.##")+" мм",19,133,503);
        CancelButton=ActionButton("Отмена",22,180,158,DialogResult.Cancel);
        AcceptButton=ActionButton(count?"Рассчитать":"Переместить",329,180,180,DialogResult.OK);
    }
    private NumericUpDown Number(int x,decimal value,decimal min,decimal max,bool count)
    {
        var n=new NumericUpDown{Left=x,Top=91,Width=229,Minimum=min,Maximum=max,Value=Math.Max(min,Math.Min(max,value)),
            DecimalPlaces=count?0:2,BackColor=WorkspaceView.Ink(WorkspaceView.Raised),ForeColor=Color.White};
        Controls.Add(n);
        n.Enter+=(s,e)=>n.Select(0,n.Text.Length);
        return n;
    }
}
// Copy progress out of the pipe reader at a bounded rate. Only the UI timer
// touches the window, so delayed messages never enter a subsequent job.
internal sealed class WorkProgress : IDisposable
{
    private readonly Processor processor;
    private readonly WorkspaceView ui;
    private readonly object gate=new object();
    private readonly Timer timer=new Timer{Interval=90};
    private string file="";
    private int done,total;
    private bool changed;

    internal WorkProgress(Form owner,WorkspaceView view,Processor worker,string title,bool files)
    {
        ui=view;
        processor=worker;
        processor.Cancelled=false;
        processor.Progress=Report;
        ui.CanCancel=true;
        ui.Stopping=false;
        ui.WorkTitle=title;
        ui.WorkDetail="";
        ui.Fraction=0;
        timer.Tick+=(s,e)=>{
            lock(gate)
            {
                if(!changed)return;
                changed=false;
                ui.Fraction=total>0 ? Math.Min(1,done/(float)total) : 0;
                ui.WorkDetail=(total>0?(files?"Файлов  ":"Страниц  ")+done+" из "+total+"    ·    ":"")+file;
            }
            owner.Invalidate();
        };
        timer.Start();
        owner.Invalidate();
    }

    internal void Report(string name,int current,int count)
    {
        lock(gate)
        {
            if(file==name && done==current && total==count)return;
            file=name;done=current;total=count;changed=true;
        }
    }

    public void Dispose()
    {
        timer.Dispose();
        processor.Progress=null;
        processor.Cancelled=false;
        ui.CanCancel=ui.Stopping=false;
        ui.WorkDetail=ui.WorkTitle="";
    }
}
