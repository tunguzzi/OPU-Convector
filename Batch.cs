using System;
using System.IO;
using System.Linq;
using System.Drawing;
using System.Collections.Generic;
using System.Windows.Forms;

internal sealed partial class MainWindow
{
    // One import and one export per workspace. Nothing persists across sessions.
    private readonly BatchRun[,] reports=new BatchRun[2,2];
    private readonly int[] latestReport=new int[2];
    private sealed class BatchRun
    {
        internal readonly List<string> Success=new List<string>();
        internal readonly List<string> Failed=new List<string>();
        internal readonly List<string> RetryPaths=new List<string>();
        internal readonly List<string[]> RetryMembers=new List<string[]>();
        internal string[] RetryRequest;
        internal string Destination;
        internal readonly bool Import;
        internal bool CanRetry {get{return RetryPaths.Count>0 || RetryRequest!=null;}}
        internal BatchRun(bool import,BatchRun previous=null)
        {
            Import=import;
            if(previous!=null)Success.AddRange(previous.Success);
        }
        internal static BatchRun Export(string[] result,string destination,string[] request,BatchRun previous=null)
        {
            var run=new BatchRun(false,previous){Destination=destination};
            run.Success.AddRange(result[2].Split(new[]{'\n'},StringSplitOptions.RemoveEmptyEntries));
            run.Failed.AddRange(result[1].Split(new[]{'\n'},StringSplitOptions.RemoveEmptyEntries));
            if(!string.IsNullOrEmpty(result[3]))
            {
                run.RetryRequest=(string[])request.Clone();
                run.RetryRequest[4]="folder-report:"+result[3];
            }
            return run;
        }
    }

    private void ShowBatchReport()
    {
        if(ui.Busy || closing)return;
        int section=State.Wide?1:0;
        var load=reports[section,0];
        var save=reports[section,1];
        if(load==null && save==null)
        {
            MessageBox.Show(this,"Здесь появятся результаты загрузки и сохранения в этом разделе.","Отчёт обработки",MessageBoxButtons.OK,MessageBoxIcon.Information);
            return;
        }
        using(var dialog=new BatchDialog(load,save,latestReport[section],ui.Primary))
        {
            if(dialog.ShowDialog(this)!=DialogResult.OK || !dialog.Current.CanRetry)return;
            var run=dialog.Current;
            if(run.Import)AddFiles(run.RetryPaths.ToArray(),run);
            else RetryFolder(run);
        }
    }
    private async void RetryFolder(BatchRun previous)
    {
        if(ui.Busy || previous.RetryRequest==null)return;
        ui.Busy=true;
        ui.Status="Повторяю неудачные задания…";
        Invalidate();
        try
        {
            var result=await ProcessJob(previous.RetryRequest,"Повторяю неудачные задания");
            var run=BatchRun.Export(result,previous.Destination,previous.RetryRequest,previous);
            ui.Status="Сохранено дополнительно  ·  "+result[0];
            ShowIssues(run);
        }
        catch(OperationCanceledException){ui.Status="Повтор отменён";}
        catch(Exception ex)
        {
            ui.Status="Не удалось повторить сохранение";
            MessageBox.Show(this,ex.Message,Text,MessageBoxButtons.OK,MessageBoxIcon.Information);
        }
        finally {ui.Busy=false;Invalidate();}
    }

    private sealed class BatchDialog:PrintDialog
    {
        internal BatchRun Current;
        readonly Label summary,heading,location;
        readonly TextBox details;
        readonly Button retry;
        internal BatchDialog(BatchRun load,BatchRun save,int recent,int color):base("Отчёт обработки",762,540,color)
        {
            var area=Screen.FromPoint(Cursor.Position).WorkingArea;
            AutoScroll=true;AutoScrollMinSize=ClientSize;
            ClientSize=new Size(Math.Min(762,area.Width-20),Math.Min(540,area.Height-58));
            Caption(Text,22,12,370,true);
            var choose=new ComboBox {Left=448,Top=15,Width=292,DropDownStyle=ComboBoxStyle.DropDownList,
                FlatStyle=FlatStyle.Flat,BackColor=WorkspaceView.Ink(WorkspaceView.Raised),ForeColor=Color.White};
            if(load!=null)choose.Items.Add("Последняя загрузка");
            if(save!=null)choose.Items.Add("Последнее сохранение");
            Controls.Add(choose);
            summary=Caption("",22,55,717,true);
            location=Caption("",22,91,717);
            details=new TextBox {Left=22,Top=128,Width=718,Height=293,Multiline=true,ReadOnly=true,
                ScrollBars=ScrollBars.Vertical,BackColor=WorkspaceView.Ink(WorkspaceView.Low),
                ForeColor=Color.White,BorderStyle=BorderStyle.FixedSingle};
            Controls.Add(details);
            heading=Caption("",22,433,718);
            CancelButton=ActionButton("Закрыть",22,478,170,DialogResult.Cancel);
            retry=ActionButton("Повторить только неудачные",441,478,299,DialogResult.OK);
            choose.SelectedIndexChanged+=(s,e)=>Display(choose.SelectedIndex==0 && load!=null?load:save);
            choose.SelectedIndex=choose.Items.Count>1?recent:0;
        }
        void Display(BatchRun run)
        {
            Current=run;
            summary.Text=(run.Import?"Загружено  ·  ":"Сохранено  ·  ")+run.Success.Count+"       Ошибок  ·  "+run.Failed.Count;
            location.Text=run.Import?"Файлы и число загруженных страниц":run.Destination;
            var lines=new List<string>();
            if(run.Failed.Count!=0){lines.Add("Ошибки");lines.AddRange(run.Failed);lines.Add("");}
            if(run.Success.Count!=0){lines.Add(run.Import?"Загружено":"Сохранено");lines.AddRange(run.Success);}
            details.Lines=lines.ToArray();
            details.SelectionStart=0;
            details.SelectionLength=0;
            details.ScrollToCaret();
            retry.Visible=run.CanRetry;
            heading.Text=run.CanRetry?(run.Import?"Повтор пропустит уже загруженные макеты.":"Повтор использует прежние параметры и папку. Готовые файлы сохранятся."):"Отчёт доступен до конца работы или следующей операции того же вида.";
        }
    }
}
