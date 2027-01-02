using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Drawing;
using System.Windows.Forms;
using System.Globalization;
using System.Collections.Generic;
using System.Threading.Tasks;
using System.Runtime.InteropServices;

[assembly:System.Reflection.AssemblyTitle("ОПУ Конвектор")]
[assembly:System.Reflection.AssemblyProduct("ОПУ Конвектор")]
[assembly:System.Reflection.AssemblyVersion("0.95.0.0")]
[assembly:System.Reflection.AssemblyInformationalVersion("0.95")]
[assembly:System.Reflection.AssemblyFileVersion("0.95.0.0")]

internal sealed partial class MainWindow : Form
{
    private readonly WorkspaceView ui = new WorkspaceView();
    private readonly Processor processor = new Processor();
    private readonly Processor previewProcessor;
    private Job State { get { return ui.State; } }
    private List<Job> history = new List<Job>(), otherHistory=new List<Job>();
    private Job otherJob=new Job {Wide=true};
    private float otherZoom=1;
    private PointF otherPan;
    private bool cinema,otherFolded;
    private int otherMotion=1;
    private bool previousFull;
    private readonly Timer previewTimer = new Timer { Interval = 18 };
    private readonly Timer frameTimer = new Timer { Interval=16 };
    private readonly Timer expireTimer=new Timer();
    private int revision;
    private bool rendering, closing;
    private Rectangle restored, initial;
    private Point startMouse;
    private int edgeX, edgeY;
    private bool moving, resizing, scrolling;
    private string pressed;
    private Point downPoint;
    private PointF initialPan;
    private bool panning;
    private int rowStart=-1, scrollTime;
    private readonly ToolTip hint = new ToolTip { InitialDelay=500, ReshowDelay=150 };

    [DllImport("user32.dll")] private static extern bool SetProcessDPIAware();

    [STAThread]
    public static void Main(string[] args)
    {
        if (Environment.OSVersion.Platform==PlatformID.Win32NT) SetProcessDPIAware();
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        using (var app = new MainWindow())
        {
            app.Shown += (s,e) => { if (args.Length>0) app.AddFiles(args); };
            Application.Run(app);
        }
    }

    private MainWindow()
    {
        previewProcessor=new Processor(processor);
        Text = "ОПУ Конвектор 0.95";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        FormBorderStyle = FormBorderStyle.None;
        BackColor = WorkspaceView.Ink(WorkspaceView.Canvas);
        StartPosition = FormStartPosition.Manual;
        AllowDrop = true;
        DoubleBuffered = true;
        ResizeRedraw = true;
        KeyPreview = true;
        Rectangle area = Screen.FromPoint(Cursor.Position).WorkingArea;
        Bounds = Fit(area,.90);
        Shown+=(s,e)=>ConfigureBackdrop();
        ui.Enter();
        frameTimer.Tick += (s,e) => {
            if (!ui.Animating || closing || WindowState==FormWindowState.Minimized || !Visible || !Enabled) frameTimer.Stop();
            else Invalidate(ui.FrameBounds);
        };
        expireTimer.Tick+=(s,e)=>{expireTimer.Stop();Invalidate();};
        tileTimer.Tick += (s,e) => { tileTimer.Stop(); LoadTile(); };
        previewTimer.Tick += (s,e) => { previewTimer.Stop(); Render(); };
    }

    private static Rectangle Fit(Rectangle area, double fraction)
    {
        int unit=(int)(fraction*Math.Min(area.Width/16.0,area.Height/9.0));
        return new Rectangle(area.X+(area.Width-unit*16)/2,area.Y+(area.Height-unit*9)/2,unit*16,unit*9);
    }

    private void Cinema()
    {
        if(cinema)
        {
            ui.Full=previousFull;
            Bounds=ui.Full?Screen.FromControl(this).WorkingArea:restored;
        }
        else
        {
            previousFull=ui.Full;
            if(!ui.Full) restored=Bounds;
            ui.Full=true;
            Bounds=Screen.FromControl(this).Bounds;
            Activate();
        }
        cinema=!cinema;
        Invalidate();
    }

    private void Zoom()
    {
        if(cinema) {Cinema();return;}
        if (ui.Full) Bounds=restored;
        else
        {
            restored=Bounds;
            Bounds=Screen.FromControl(this).WorkingArea;
        }
        ui.Full=!ui.Full;
        Invalidate();
    }

    private void Remember()
    {
        if (history.Count>=100) history.RemoveAt(0);
        history.Add(State.Copy());
        ui.CanUndo=true;
        ui.Status="";
    }

    private void Undo()
    {
        if (history.Count==0) return;
        ui.State=history[history.Count-1];
        history.RemoveAt(history.Count-1);
        ui.CanUndo=history.Count>0;
        ui.Status="";
        RefreshPreview();
    }

    private string PreviewKey {get{
        return State.Current==null?"":State.Roll?"roll":(State.Wide?"w":"d")+State.Current.Id+"/"+State.Current.Pages[State.Page];
    }}
    private void RefreshPreview()
    {
        revision++;
        CancelTile();
        previewTimer.Stop();
        if (ui.Preview!=null && (State.Current==null || ui.SourceKey!=PreviewKey))
        {
            ui.Preview.Dispose();ui.Preview=null;
        }
        ui.Dimensions=null;
        ui.Targets.Clear();
        ui.HeldObject=null;
        ui.EyeCounts=ui.Warning=ui.Density=null;
        ui.PreviewMessage=State.Current==null ? null : "Подготовка…";
        if (State.Current!=null) previewTimer.Start();else ui.RestartCards();
        Invalidate();
    }

    private async void Render()
    {
        if (rendering || closing || State.Current==null) return;
        int version=revision;
        var sources=State.Roll ? State.Sources() : new[]{State.Current.Serialize(State.Page)};
        string visibility=State.Wide?(ui.HideCut?";hideCut=1":"")+(ui.HideEye?";hideEye=1":""):"";
        var request=new[]{"preview",State.Options+visibility}.Concat(sources).ToArray();
        var measure=new[]{"measure",State.Options,State.Current.Serialize(State.Page)};
        rendering=true;
        try
        {
            string[] result=null;
            List<Target> targets=null;
            var bitmap=await Task.Run(()=>{
                result=previewProcessor.Request(request);
                targets=result.Skip(6).Select(data=>new Target(data)).ToList();
                using (var data=new MemoryStream(Convert.FromBase64String(result[0])))
                using (var img=Image.FromStream(data))return new Bitmap(img);
            });
            if (version!=revision || closing) {bitmap.Dispose();return;}
            if (ui.Preview!=null) ui.Preview.Dispose();
            ui.Preview=bitmap;
            ui.SourceKey=PreviewKey;
            ui.NewPreview();
            ui.PreviewMessage=null;
            ui.Density=result[3];
            ui.Warning=result[4];
            ui.EyeCounts=result[5];
            foreach(var d in targets.Where(t=>t.Key.StartsWith("d"))) ui.RememberSize(d);
            ui.Targets=targets.Where(t=>!t.Key.StartsWith("d")).ToList();
            var width=double.Parse(result[1],CultureInfo.InvariantCulture);
            var height=double.Parse(result[2],CultureInfo.InvariantCulture);
            ui.PaperWidth=(float)width;
            ui.PaperHeight=(float)height;
            RequestTile();
            ui.Dimensions=string.Format("{0:0.##} × {1:0.##} мм",width,height);
        }
        catch (Exception ex)
        {
            if (version==revision && !closing)
            {
                if(ui.Preview!=null) ui.Preview.Dispose();
                ui.Preview=null;
                ui.PreviewMessage=ex.Message;
                string key=ui.MeasurementKey;
                if(ui.Original.IsEmpty)
                {
                    try {
                        var pair=await Task.Run(()=>previewProcessor.Request(measure));
                        if(closing || version!=revision)return;
                        ui.RememberSize(new Target(key+",0,0,"+pair[0]+","+pair[1]));
                    }catch(Exception){if(closing || version!=revision)return;}
                }
                ui.Status=ex.Message;
            }
        }
        finally
        {
            rendering=false;
            if (!closing)
            {
                if (version!=revision && State.Current!=null) previewTimer.Start();
                Invalidate();
            }
        }
    }

    private void PickFiles()
    {
        using (var dialog=new OpenFileDialog {
            Title="Добавить макеты, документы или архивы", Multiselect=true,
            Filter="Все файлы (*.*)|*.*|Вектор и PDF|*.pdf;*.ai;*.svg;*.svgz;*.eps;*.ps;*.cdr;*.cdt;*.wmf;*.emf"+
                   "|Изображения|*.tif;*.tiff;*.jpg;*.jpeg;*.jfif;*.png;*.gif;*.bmp;*.webp;*.avif;*.heic;*.heif;*.psd;*.jp2;*.j2k;*.tga;*.ico;*.ppm;*.pcx;*.qoi;*.dds;*.icns"+
                   "|Документы и презентации|*.docx;*.doc;*.docm;*.pptx;*.ppt;*.ppsx;*.pptm;*.odt;*.odp;*.odg;*.rtf;*.txt;*.md;*.dotx;*.pps;*.wps"+
                   "|Таблицы|*.xlsx;*.xls;*.xlx;*.xlsm;*.xlsb;*.csv;*.tsv;*.ods;*.fods;*.xltx"+
                   "|Архивы|*.rar;*.zip;*.7z|Заказ ОПУ|*.opu",
            CheckFileExists=true, RestoreDirectory=true, AddExtension=false
        }) if (dialog.ShowDialog(this)==DialogResult.OK) AddFiles(dialog.FileNames);
    }

    private async void AddFiles(string[] paths,BatchRun retry=null)
    {
        if (ui.Busy || paths==null || paths.Length==0) return;
        if(retry==null && paths.Any(path=>string.Equals(Path.GetExtension(path),".opu",StringComparison.OrdinalIgnoreCase)))
        {
            if(paths.Length==1)RestoreOrder(paths[0]);
            else MessageBox.Show(this,"Откройте один заказ .opu отдельно. Исходные макеты можно будет выбрать следующим шагом.",Text);
            return;
        }
        ui.Busy=true;
        ui.Status="Открываю файлы…";
        Invalidate();
        var added=new List<Input>();
        var report=new BatchRun(true,retry);
        var errors=report.Failed;
        Job defaults=State.Copy();
        bool cancelled;
        try
        {
            using(var work=new WorkProgress(this,ui,processor,"Открываю файлы",true))
            {
                await Task.Run(()=>{
                    for(int i=0;i<paths.Length && !processor.Cancelled;i++)
                    {
                        string path=paths[i];
                        work.Report(Path.GetFileName(path),i,paths.Length);
                        var members=new List<string>();
                        string[] selected=retry==null?null:retry.RetryMembers[i];
                        try
                        {
                            foreach(var entry in Input.Load(processor,Path.GetFullPath(path),errors,selected,members))
                            {
                                added.Add(entry);
                                string source=Path.GetFileName(path);
                                report.Success.Add((source==entry.Name?source:source+" / "+entry.Name)+"   ·   стр. "+entry.Pages.Length);
                            }
                            if(members.Count>0)
                            {
                                report.RetryPaths.Add(path);
                                report.RetryMembers.Add(members.ToArray());
                            }
                        }
                        catch(OperationCanceledException) {break;}
                        catch(Exception ex)
                        {
                            errors.Add(Path.GetFileName(path)+" — "+ImportMessage(ex));
                            report.RetryPaths.Add(path);
                            report.RetryMembers.Add(selected);
                        }
                    }
                });
                cancelled=processor.Cancelled;
                if(cancelled) await Task.Run(()=>processor.DiscardImports(added));
            }
        }
        catch(Exception ex)
        {
            ui.Status="Ошибка загрузки";
            MessageBox.Show(this,ex.Message,Text,MessageBoxButtons.OK,MessageBoxIcon.Error);
            return;
        }
        finally {ui.Busy=false;Invalidate();}
        if(cancelled){ui.Status="Загрузка отменена";return;}
        ui.Status="";
        if (added.Count>0)
        {
            Remember();
            int first=State.Files.Count;
            State.Register(added,defaults);
            State.Files.AddRange(added);
            State.Select(first);
            RefreshPreview();
        }
        ShowIssues(report);
    }

    private static string ImportMessage(Exception error)
    {
        var message=error.Message;
        if(error is UnauthorizedAccessException || message.Contains("Permission denied"))
            return "Нет доступа. Проверьте права на чтение и закройте файл в другом приложении.";
        if(error is FileNotFoundException || message.Contains("No such file"))
            return "Файл перемещён или удалён. Выберите его заново.";
        if(message.Contains("cannot identify image file") || message.Contains("UnidentifiedImageError"))
            return "Формат не распознан. Проверьте, что файл целиком загружен и содержит изображение, документ или архив.";
        if(message.Contains("truncated") || message.Contains("broken data stream"))
            return "Данные обрываются. Проверьте, полностью ли скачан файл.";
        if(message.Contains("password") || message.Contains("Password"))
            return "Защита паролем. Сохраните копию без пароля и откройте её.";
        return message;
    }

    private void ShowIssues(BatchRun report)
    {
        int section=State.Wide?1:0;
        int kind=report.Import?0:1;
        reports[section,kind]=report;
        latestReport[section]=kind;
        if(report.Failed.Count==0 || closing)return;
        // Defer until the current operation has cleared its Busy flag.
        BeginInvoke(new Action(()=>{if((State.Wide?1:0)==section)ShowBatchReport();}));
    }

    private void Pages()
    {
        if (State.Current==null || !State.Current.PageChoice || ui.Busy) return;
        var job=State.Copy();
        job.Format="PDF";
        string text=(job.Paper==0?"По файлу":job.PaperName)+"  ·  "+
            (job.Color==0?"Исходный цвет":Job.Colors[job.Color])+"  ·  "+Job.Compression[job.Quality];
        if (job.Wide && job.Cut) text+="  ·  Линия реза";
        if (job.Parts) text+="  ·  Части";
        using (var dialog=new PageDialog(State.Current,ui.Primary,text))
        {
            if (dialog.ShowDialog(this)!=DialogResult.OK) return;
            Input selection=State.Current.WithPages(dialog.Pages);
            if (!dialog.Archive)
            {
                if (State.Current.Pages.SequenceEqual(selection.Pages)) return;
                Remember();
                State.Files[State.Selected]=selection;
                State.Select(State.Selected);
                RefreshPreview();
                return;
            }
            Save(selection,dialog.Split);
        }
    }

    private async void Save(Input archiveFile=null,bool split=false,Job press=null)
    {
        if (State.Current==null || ui.Busy) return;
        bool archive=archiveFile!=null;
        var export=press??State.Copy();
        if (archive)
        {
            export.Roll=false;
            export.Files=new List<Input>{archiveFile};
            export.Select(0);
            export.Format="PDF";export.Setup["separate"]=0;
        }
        bool folder=!archive && (export.Separate || export.OutputCount>1);
        var check=new[]{folder?"check-folder":"check",export.Options}.Concat(export.Sources()).ToArray();
        ui.Busy=true;
        ui.Status="Проверяю макеты…";
        Invalidate();
        try
        {
            var review=await ProcessJob(check,"Проверяю макеты");
            var summary=review[1];
            var docs=export.Files.Where(f=>f.IsDocument).ToArray();
            if(docs.Length>0)
            {
                summary+="\nИмпорт    "+string.Join(", ",docs.Select(f=>f.DisplayType+" · "+f.ImportMethod).Distinct());
                var notices=docs.SelectMany(f=>(f.ImportWarning??"").Split('\n')).Where(t=>t.Length>0).Distinct().ToList();
                if(notices.Count>0)review[2]=(string.Join("\n",notices)+"\n"+review[2]).Trim();
            }
            if (archive) summary=summary.Replace("отдельный PDF рядом с результатом","отдельный PDF в архиве")+"\nRAR    "+(split?"По одному PDF на исходную страницу":"Один PDF");
            ui.Busy=false;ui.Status="";Invalidate();
            using(var dialog=new ReviewDialog("Проверка перед сохранением",summary,review[2],ui.Primary,false,review[0]=="1"))
                if(dialog.ShowDialog(this)!=DialogResult.OK) {if(press!=null)BeginInvoke(new Action(()=>{if(press.Options.Contains("press=mixed")) OpenMixed(); else OpenPress(press.Options.Contains("press=book"),press.Options.Contains("press=stack"));}));return;}
        }
        catch(OperationCanceledException) {return;}
        catch(Exception ex)
        {
            MessageBox.Show(this,ex.Message,"Проверьте параметры",MessageBoxButtons.OK,MessageBoxIcon.Information);
            return;
        }
        finally {ui.Busy=false;ui.Status="";Invalidate();}
        string destination;
        if (folder)
        {
            using (var dialog=new FolderBrowserDialog {
                Description="Папка для готовых файлов", ShowNewFolderButton=true
            })
            {
                if (dialog.ShowDialog(this)!=DialogResult.OK) return;
                destination=dialog.SelectedPath;
            }
        }
        else
        {
            string format=archive ? "RAR" : export.OutputFormat;
            string extension=format=="JPEG" ? "jpg" : format.ToLowerInvariant();
            string stem=!export.Wide ? Path.GetFileNameWithoutExtension(export.Files[0].Name)+"_готовый" :
                !archive && export.Files.Count>1 ? "Документ" :
                Path.GetFileNameWithoutExtension(export.Current.Name)+(archive?"_страницы":"_готово");
            using (var dialog=new SaveFileDialog {
                Title=archive ? "Сохранить страницы PDF в RAR" : "Сохранить результат",
                FileName=stem+"."+extension, AddExtension=true,
                Filter=format+" (*."+extension+")|*."+extension, DefaultExt=extension, RestoreDirectory=true
            })
            {
                if (dialog.ShowDialog(this)!=DialogResult.OK) return;
                destination=dialog.FileName;
            }
            if (State.Files.Concat(otherJob.Files).Any(f=>string.Equals(destination,f.Origin,StringComparison.OrdinalIgnoreCase) || string.Equals(destination,f.FilePath,StringComparison.OrdinalIgnoreCase)))
            {
                MessageBox.Show(this,"Выберите другое имя, чтобы сохранить исходный файл.",Text);
                return;
            }
        }
        string[] request;
        if (archive)
        {
            request=new [] {"archive",export.Options,split ? "split" : "single",Processor.Encode(destination),archiveFile.Serialize()};
        }
        else
        {
            request=export.BuildExport(destination,folder);
            if(folder)request[4]="folder-report";
        }
        ui.Busy=true;
        ui.Status=archive ? "Создаю архив…" : "Сохраняю…";
        Invalidate();
        try
        {
            var result=await ProcessJob(request,archive?"Создаю архив":"Сохраняю файлы");
            if(folder)
            {
                ui.Status="Сохранено файлов  ·  "+result[0];
                ShowIssues(BatchRun.Export(result,destination,request));
            }
            else
            {
                ui.Status=archive?"Готово  ·  PDF в архиве  "+result[0]+(result[1]=="store"?"  ·  RAR без сжатия":"  ·  Сжато в RAR")
                                  :result[0]!="1"?"Сохранено с картой сборки  ·  "+result[0]+" PDF":"Сохранено  ·  "+Path.GetFileName(destination);
                var report=new BatchRun(false){Destination=Path.GetDirectoryName(destination)};
                report.Success.Add(Path.GetFileName(destination)+(archive?"   ·   PDF в архиве "+result[0]:""));
                ShowIssues(report);
            }
        }
        catch(OperationCanceledException) { ui.Status="Сохранение отменено"; }
        catch (Exception ex)
        {
            ui.Status="Ошибка сохранения";
            MessageBox.Show(this,"Не удалось сохранить результат.\n"+ex.Message,Text,MessageBoxButtons.OK,MessageBoxIcon.Error);
        }
        finally { ui.Busy=false; Invalidate(); }
    }

    private void Remove(bool pageOnly)
    {
        if (State.Current==null) return;
        Remember();
        int file=State.Selected;
        if(!pageOnly && State.Selection.Count>1)
        {
            State.Files.RemoveAll(f=>State.Selection.Contains(f.Id));
            State.Select(file);
        }
        else if (pageOnly && State.Current.Pages.Length>1)
        {
            State.Files[file]=State.Current.Exclude(State.Page);
            State.Select(file,State.Page);
        }
        else
        {
            State.Files.RemoveAt(file);
            State.Select(file);
        }
        RefreshPreview();
    }

    private void MoveItem(int offset)
    {
        int index=State.Selected+offset;
        if (index<0 || index>=State.Files.Count) return;
        Remember();
        Input item=State.Current;
        State.Files.RemoveAt(State.Selected);
        State.Files.Insert(index,item);
        State.Select(index,State.Page);
        RefreshPreview();
    }

    private void Navigate(int index,int page)
    {
        if (State.Current==null) return;
        State.Select(index,page);
        if(!ui.Busy) ui.Status="";
        if(State.Roll)
        {
            ui.SelectedObject="p"+State.Current.Id+"_"+State.Current.Pages[State.Page];
            Invalidate();
        }
        else RefreshPreview();
    }

    private int Choose(string id, string[] options, int current, int width, int cols=1)
    {
        Rectangle area;
        if(!ui.Areas.TryGetValue(id,out area))return -1;
        var anchor=PointToScreen(ui.Physical(area.Location));
        ui.OpenChoice=id;
        Invalidate();
        try
        {
            using (var menu=new Choices(options,current,width,ui.Scale,cols,ui.Primary,ui.Accent))
                return menu.Pick(this,anchor);
        }
        finally { ui.OpenChoice=""; Invalidate(); }
    }

    private void Paper()
    {
        var labels=new List<string> { "Исходный размер", "Свой размер…" };
        for (int i=0;i<Job.Widths.Length;i++)
            for (int plus=0;plus<=1;plus++)
                labels.Add(string.Format("A{0}{1}    {2} × {3} мм",i,plus==1?"+":"",Job.Widths[i]+4*plus,Job.Heights[i]+4*plus));
        labels.Add("SRA3    320 × 450 мм");
        labels.Add("SRA4    225 × 320 мм");
        int active=State.Paper==0 ? 0 : State.Paper<0 ? 1 : State.Paper+1;
        int choice=Choose("size",labels.ToArray(),active,230,2);
        if (choice<0) return;
        if (choice==1)
        {
            BeginSize("width");
            return;
        }
        else
        {
            if (choice==active && State.Selection.Count<2) return;
            Remember();
            State.Paper=choice==0 ? 0 : choice-1;
        }
        if(State.Setup["inset"]==.4m || State.Setup["inset"]==2m) State.Setup["inset"]=State.Plus?2m:.4m;
        State.Commit("size"); RefreshPreview();
    }

    private async void Details()
    {
        if(State.Current==null) return;
        ui.Busy=true;
        var request=new[]{"detail",State.Options,State.Current.Serialize(State.Page)};
        try
        {
            var lines=await Task.Run(()=>processor.Request(request));
            var info=string.Join("\n",lines);
            var input=State.Current;
            if(input.IsDocument)
            {
                info="Исходник    "+input.DisplayType+"    ·    "+input.Size+"\n"+input.ImportMethod+"    ·    "+input.Type+"\n"+info;
                if(!string.IsNullOrEmpty(input.ImportWarning))info+="\n\n"+input.ImportWarning;
            }
            if(!string.IsNullOrEmpty(ui.Density) && !State.Roll) info+="\nПри печати    "+ui.Density;
            ui.Busy=false; Invalidate();
            using(var dialog=new ReviewDialog(State.Current.Name,info,"",ui.Primary,true,true))
                dialog.ShowDialog(this);
        }
        catch(Exception ex){ MessageBox.Show(this,ex.Message,Text); }
        finally{ ui.Busy=false; Invalidate(); }
    }

    private void Setup(string key)
    {
        using(var dialog=new SetupDialog(key,State,ui.Primary,previewProcessor))
        {
            if(dialog.ShowDialog(this)!=DialogResult.OK) return;
            Remember();
            State.Setup=dialog.Result;
            if(key=="rollcfg") State.Setup.Forget("p");
            if(key=="cutset") State.Cut=State.Setup.On("line");
            State.Commit(key);
            RefreshPreview();
        }
    }

    private void AdjustZoom(float factor,Point? point=null)
    {
        var board=ui.Viewport;
        PointF center=new PointF(board.Left+board.Width/2f,board.Top+board.Height/2f);
        PointF focus=point.HasValue?(PointF)point.Value:center;
        ui.FocusZoom(factor,new PointF(focus.X-center.X,focus.Y-center.Y));
        RequestTile();
        Invalidate();
    }

    private void Configure(string id)
    {
        switch (id)
        {
            case "digital": case "wide":
                if (State.Wide==(id=="wide")) return;
                int level=WorkspaceView.MotionLevel;
                WorkspaceView.MotionLevel=otherMotion;otherMotion=level;
                ui.MotionEnabled=WorkspaceView.MotionAllowed();
                bool folded=ui.Folded;ui.Folded=otherFolded;otherFolded=folded;
                Job old=State; ui.State=otherJob; otherJob=old;
                var list=history; history=otherHistory; otherHistory=list;
                ui.CanUndo=history.Count>0;
                var z=ui.Zoom;var pan=ui.Pan;
                ui.Center(); ui.Zoom=ui.DesiredZoom=otherZoom;ui.Pan=otherPan;
                otherZoom=z;otherPan=pan;
                ui.SelectedObject=State.Roll && State.Current!=null?"p"+State.Current.Id+"_"+State.Current.Pages[State.Page]:"";
                ui.Status="";ui.Enter();
                break;
            case "drawer":ui.Folded=!ui.Folded;Invalidate();return;
            case "motion":
                int effects=Choose("tools",new[]{"Полные","Сбалансированные","Минимальные"},WorkspaceView.MotionLevel,252);
                if(effects>=0){WorkspaceView.MotionLevel=effects;ui.MotionEnabled=WorkspaceView.MotionAllowed();Invalidate();}
                return;
            case "tools": OpenTools();return;
            case "material":case "stock":Setup("rollcfg");return;
            case "ink":OpenInk();return;
            case "scan":OpenTools("scan");return;
            case "book":OpenPress(true);return;
            case "preset": Preset();return;
            case "quantity": Estimate();return;
            case "coords": Coordinates();return;
            case "roll": case "art":
                if(State.Roll==(id=="roll")) return;
                State.Roll=id=="roll";
                ui.SelectedObject=State.Roll && State.Current!=null?"p"+State.Current.Id+"_"+State.Current.Pages[State.Page]:"";
                ui.Center();
                break;
            case "plus": AdjustZoom(1.25f); return;
            case "minus": AdjustZoom(.8f); return;
            case "center": ui.Center(); Invalidate(); return;
            case "advanced":ui.Advanced=!ui.Advanced;Invalidate();return;
            case "viewcutset":ui.HideCut=!ui.HideCut;break;
            case "vieweye":ui.HideEye=!ui.HideEye;break;
            case "viewhem":ui.HideHem=!ui.HideHem;Invalidate();return;
            case "width":case "height":BeginSize(id);return;
            case "lock":
                Remember();State.Setup["ratioLock"]=State.Setup.On("ratioLock")?0:1;
                State.Commit("lock");Invalidate();return;
            case "original":
                Remember();State.Paper=0;State.CustomWidth=210;State.CustomHeight=297;
                State.Landscape=false;State.Commit("size");break;
            case "rollqty":SetRollQuantity(State.Selected);return;
            case "auto": ui.BeginArrange(); Remember(); State.Setup.Forget("p"); ui.Center(); break;
            case "grid":
                if(State.Current==null){Setup(id);return;}
                int layout=Choose("grid",new[]{"Копии на листе","Двусторонняя печать","Брошюра","Разные макеты на листе","Стопками под резку"},-1,282);
                if(layout==0)Setup("grid");
                if(layout==4)OpenPress(false,true);
                else if(layout==3)OpenMixed();
                else if(layout>0)OpenPress(layout==2);
                return;
            case "eye": case "hem": case "cutset": case "tiles": case "rollcfg": case "dpi":
                Setup(id); return;
            case "info": Details(); return;
            case "rotate":
                int rotation=Choose("rotate",new[]{"0°","90°","180°","270°"},State.Angle/90,170);
                if(rotation<0 || rotation*90==State.Angle) return;
                Remember();
                State.Files[State.Selected]=State.Current.Rotated(State.Page,rotation*90);
                State.Setup.Forget("g"+State.Current.Id+"_"+State.Current.Pages[State.Page]+"_");
                break;
            case "cut": Remember(); State.Cut=!State.Cut; State.Commit("cut"); break;
            case "size":
                Paper(); return;
            case "swap":
                if(State.Paper==0)
                {
                    decimal sw=ui.ValueFor("width"), sh=ui.ValueFor("height");
                    if(sw>0 && sh>0)SetSize(sh,sw);
                    return;
                }
                Remember();
                if (State.Paper<0)
                {
                    decimal oldWidth=State.CustomWidth;
                    State.CustomWidth=State.CustomHeight;
                    State.CustomHeight=oldWidth;
                }
                else State.Landscape=!State.Landscape;
                State.Commit("swap");
                break;
            case "reset":
                Remember();
                ui.Center();
                State.Apply(new Job(),"all");
                State.Commit("all");
                if(State.Selection.Count==State.Files.Count) { State.Setup=new PrintSetup(); State.Merge=true; }
                break;
            case "merge":
                Remember();
                State.Merge=!State.Merge;
                Invalidate();
                return;
            default:
                string[] options;
                int active;
                int width=180;
                switch(id)
                {
                    case "format": options=Job.Formats; active=Array.IndexOf(options,State.Format); break;
                    case "color": options=new [] {"Исходный","RGB   ·   sRGB","CMYK   ·   FOGRA39"}; active=State.Color; width=222; break;
                    case "fit": options=new [] {"Вписать целиком","Заполнить с обрезкой","Исходный размер","Растянуть"}; active=State.Fit; width=295; break;
                    case "quality":
                        options=(string[])Job.Compression.Clone();
                        if (State.Format=="JPEG") options[0]="Минимальное";
                        active=State.Quality; width=270; break;
                    default: return;
                }
                int index=Choose(id,options,active,width);
                if (index<0 || (index==active && State.Selection.Count<2)) return;
                Remember();
                if (id=="format") State.Format=options[index];
                if (id=="color") State.Color=index;
                if (id=="fit") State.Fit=index;
                if (id=="quality") State.Quality=index;
                State.Commit(id);
                break;
        }
        RefreshPreview();
    }

    private void ActivateAction(string id)
    {
        if (id=="exit") { Close(); return; }
        if (id=="min") { WindowState=FormWindowState.Minimized; return; }
        if (id=="zoom") { Zoom(); return; }
        if(id=="cancelJob"){StopWork();return;}
        if(ui.Busy)
        {
            if(!ui.CanCancel || id==null) return;
            if(id.StartsWith("file")) Navigate(int.Parse(id.Substring(4)),0);
            else if(id=="prev" || id=="next") Navigate(State.Selected,State.Page+(id=="prev"?-1:1));
            return;
        }
        if(id.StartsWith("qty")) {SetRollQuantity(int.Parse(id.Substring(3)));return;}
        if (id.StartsWith("file"))
        {
            int index=int.Parse(id.Substring(4));
            if(index<State.Files.Count)
            {
                State.Pick(index,(ModifierKeys & Keys.Control)!=0,(ModifierKeys & Keys.Shift)!=0);
                ui.Status="";
                if(State.Roll) { ui.SelectedObject="p"+State.Current.Id+"_"+State.Current.Pages[0];Invalidate(); }
                else RefreshPreview();
            }
            return;
        }
        switch(id)
        {
            case "canvasDrop": case "drop": PickFiles(); break;
            case "undo": Undo(); break;
            case "up": MoveItem(-1); break;
            case "down": MoveItem(1); break;
            case "remove": Remove(false); break;
            case "clear":
                Remember();
                State.Files.Clear();
                State.Setup.Positions.Clear();
                State.Select(0);
                RefreshPreview();
                break;
            case "save": Save(); break;
            case "split": Pages(); break;
            case "prev": Navigate(State.Selected,State.Page-1); break;
            case "next": Navigate(State.Selected,State.Page+1); break;
            case "deletePage": Remove(true); break;
            default: Configure(id); break;
        }
    }

    private Point Logical(Point pt)
    {
        return ui.Logical(pt);
    }

    private void DetectEdge(Point pt)
    {
        edgeX=ui.Full ? 0 : pt.X<6 ? -1 : pt.X>=Width-6 ? 1 : 0;
        edgeY=ui.Full ? 0 : pt.Y<6 ? -1 : pt.Y>=Height-6 ? 1 : 0;
    }

    private void ScrollTo(Point pt)
    {
        double fraction=(Logical(pt).Y-ui.ListTop)/(6.0*ui.ListStep);
        State.First=(int)Math.Round(Math.Min(1,Math.Max(0,fraction))*Math.Max(0,State.Files.Count-6));
        Invalidate();
    }

    protected override void OnMouseDown(MouseEventArgs e)
    {
        if (e.Button!=MouseButtons.Left) return;
        FinishSize(true);
        startMouse=Cursor.Position;
        initial=Bounds;
        DetectEdge(e.Location);
        if (edgeX!=0 || edgeY!=0)
        {
            resizing=Capture=true;
            return;
        }
        Point pos=Logical(e.Location);
        pressed=ui.Hit(pos);
        hint.SetToolTip(this,null);
        ui.Held=pressed;
        Invalidate();
        if (pos.Y<48 && pos.X<1284 && pressed=="")
        {
            if (e.Clicks==2) Zoom();
            else if (!ui.Full) moving=Capture=true;
            return;
        }
        if(ui.Busy)
        {
            if(ui.CanCancel && pressed=="scroll")
            {
                scrolling=Capture=true;
                ScrollTo(e.Location);
            }
            return;
        }
        downPoint=pos;
        if(pressed.StartsWith("file"))
        {
            rowStart=int.Parse(pressed.Substring(4));
            Capture=true;
        }
        if(ui.Viewport.Contains(pos) && ui.Preview!=null && pressed=="")
        {
            ui.HeldObject=ui.At(pos);
            ui.Shift=PointF.Empty;
            if(ui.HeldObject==null || (ModifierKeys & Keys.Shift)!=0)
            {
                ui.HeldObject=null;
                ui.DesiredZoom=ui.Zoom;
                initialPan=ui.Pan;
                panning=true;
            }
            Capture=true;
        }
        if (pressed=="scroll" && !ui.Busy)
        {
            scrolling=Capture=true;
            ScrollTo(e.Location);
        }
    }

    internal static Rectangle Resized(Rectangle origin, Point delta, int xSide, int ySide, Rectangle area)
    {
        // Project the pointer movement onto the 16:9 diagonal and keep the center fixed.
        double x=16*xSide, y=9*ySide;
        double change=2*(x*delta.X+y*delta.Y)/(x*x+y*y);
        double maximum=Math.Min(area.Width/16.0,area.Height/9.0);
        double units=Math.Min(maximum,Math.Max(58,origin.Width/16.0+change));
        int width=2*(int)Math.Round(8*units);
        int height=2*(int)Math.Round(4.5*units);
        return new Rectangle(origin.Left+(origin.Width-width)/2,origin.Top+(origin.Height-height)/2,width,height);
    }

    private string Tip(string id)
    {
        if (id.StartsWith("file"))
        {
            int index=int.Parse(id.Substring(4));
            if (index>=State.Files.Count) return "";
            var f=State.Files[index];
            return "Ctrl или Shift — выделить несколько файлов. Ctrl+A — все.\n"+f.Origin+(f.Origin==f.FilePath?"":"  →  "+f.Name);
        }
        switch(id)
        {
            case "rollcfg":return "Ширина материала, непечатаемые поля и интервал";
            case "coords":return "Точные координаты от левого верхнего угла рулона";
            case "preset":return "Пресеты · сохранить или применить параметры раздела";
            case "scan":return "Проверить макеты · порог DPI и замечания по страницам\n"+ui.Warning;
            case "ink":return "Тонер и каналы · цветоделение PDF и лимит покрытия";
            case "book":return "Брошюра · спуск и компенсация толщины бумаги";
            case "drawer":return ui.Folded?"Показать параметры макета":"Скрыть параметры макета";
            case "quantity":return "Расчёт расхода материала с запасом";
            case "zoom":return "Развернуть или восстановить окно  ·  F11 — полный экран";
            case "warning": return ui.Warning;
            case "undo": return "Отменить последнее действие  ·  Ctrl+Z";
            case "remove": return "Убрать из списка  ·  Delete";
            case "viewcutset":return "Показать или скрыть рез и метки только в окне предпросмотра";
            case "vieweye":return "Показать или скрыть люверсы только в окне предпросмотра";
            case "viewhem":return "Показать или скрыть границу подгиба. Размер печати сохранится";
            case "original":return "Вернуть исходный размер каждого файла";
            case "lock":return State.Setup.On("ratioLock")?"Разрешить независимое изменение сторон":"Сохранять пропорции при вводе размера";
            case "width":case "height":return "Размер в мм. Enter — применить, Tab — соседнее поле, Esc — отменить";
            case "advanced":return "Цветовой профиль и сжатие";
            case "swap": return "Поменять ширину и высоту местами";
            case "split": return "Выбор страниц  ·  Ctrl+P";
            case "cancelJob":return "Отменить обработку  ·  Esc";
            case "cut": return "Чёрная линия на отдельном слое PDF. Тип линии выбирается в разделе «Рез». В растровых форматах она станет частью изображения.";
            case "grid": return "Раскладка и спуск · копии, лицо и оборот, брошюра, стопки под резку";
            case "dpi": return "Порог предупреждения о низком разрешении";
            case "info": return "Размер, DPI, страницы и встроенный ICC";
            case "rotate": return "Поворот страницы · сейчас "+State.Angle+"°";
            case "center": return "Вписать макет. Для перемещения холста зажмите Shift";
            case "auto": return "Выбрать наиболее компактную из рассчитанных раскладок и сбросить ручные координаты";
            case "canvasDrop": case "drop": return "Перетащите файлы или щёлкните для выбора";
            case "digital": return "Цифровая печать";
            case "wide": return "Широкоформатная печать";
            case "tools": return "Инструменты  ·  Ctrl+T";
            case "add": return "Добавить макеты, документы или архивы  ·  Ctrl+O";
            case "deletePage": return "Исключить страницу из результата";
            case "reset": return "Сбросить параметры конвертации";
            case "merge": return "Выключите для пакетного сохранения";
            case "fit": return "Размещение по центру листа";
            default: return id.StartsWith("qty") || id=="rollqty"?"Количество копий на рулоне. Ctrl и Shift позволяют применить одно значение к нескольким файлам.":"";
        }
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        var pt=Logical(e.Location);
        int dx=pt.X-downPoint.X,dy=pt.Y-downPoint.Y;
        if(!ui.Busy && rowStart>=0 && (Math.Abs(dx)+Math.Abs(dy)>5 || ui.MovingRow>=0))
        {
            int y0=ui.ListTop,step=ui.ListStep;
            if(Environment.TickCount-scrollTime>130)
            {
                if(pt.Y<y0 && State.First>0) State.First--;
                if(pt.Y>y0+step*6 && State.First+6<State.Files.Count) State.First++;
                scrollTime=Environment.TickCount;
            }
            ui.MovingRow=rowStart;
            ui.Destination=Math.Max(State.First,Math.Min(Math.Min(State.First+5,State.Files.Count-1),State.First+(pt.Y-y0)/step));
            Cursor=Cursors.SizeNS;
            Invalidate();
            return;
        }
        if(ui.HeldObject!=null)
        {
            ui.Shift=new PointF(dx,dy);
            Cursor=Cursors.SizeAll; Invalidate(); return;
        }
        if(panning)
        {
            ui.Pan=new PointF(initialPan.X+dx,initialPan.Y+dy);
            RequestTile();
            Cursor=Cursors.SizeAll; Invalidate(); return;
        }
        if (scrolling) { ScrollTo(e.Location); return; }
        if (moving || resizing)
        {
            Point delta=new Point(Cursor.Position.X-startMouse.X, Cursor.Position.Y-startMouse.Y);
            if (moving) Location=new Point(initial.X+delta.X,initial.Y+delta.Y);
            else Bounds=Resized(initial,delta,edgeX,edgeY,Screen.FromRectangle(initial).WorkingArea);
            return;
        }
        DetectEdge(e.Location);
        string hit=ui.Hit(pt);
        if(WorkspaceView.MotionLevel==0 && ui.MotionEnabled && hit==ui.Hover && Math.Abs(pt.X-ui.Pointer.X)>2)
        {
            Rectangle rect;
            if(ui.Areas.TryGetValue(hit,out rect) && rect.Height<=50)
                Invalidate(new Rectangle(ui.Physical(rect.Location),new Size((int)(rect.Width*ui.Scale)+3,(int)(rect.Height*ui.Scale)+3)));
        }
        ui.Pointer=pt;
        if (edgeX!=0 && edgeY!=0) Cursor=edgeX==edgeY ? Cursors.SizeNWSE : Cursors.SizeNESW;
        else if (edgeX!=0) Cursor=Cursors.SizeWE;
        else if (edgeY!=0) Cursor=Cursors.SizeNS;
        else if(ui.At(pt)!=null) Cursor=Cursors.SizeAll;
        else if(ui.CanCancel && (hit=="cancelJob" || hit=="scroll" || hit.StartsWith("file") || hit=="prev" || hit=="next"))
            Cursor=Cursors.Hand;
        else Cursor=ui.Busy ? Cursors.AppStarting : hit=="" ? Cursors.Default : Cursors.Hand;
        if (hit!=ui.Hover)
        {
            ui.Hover=hit;
            hint.SetToolTip(this,Tip(hit));
            Invalidate();
        }
    }

    protected override void OnMouseLeave(EventArgs e) { ui.Hover=""; Invalidate(); }

    protected override void OnMouseUp(MouseEventArgs e)
    {
        if (e.Button!=MouseButtons.Left) return;
        var id=pressed;
        bool drag=moving || resizing || scrolling || panning;
        if(moving && !ui.Full)
        {
            var display=Screen.FromPoint(Cursor.Position);
            if(Cursor.Position.Y<=display.WorkingArea.Top+5 && Cursor.Position.Y<startMouse.Y-4)
            {
                restored=initial;
                Bounds=display.WorkingArea;
                ui.Full=true;
            }
        }
        var target=ui.HeldObject;
        var shift=ui.Shift;
        int original=ui.MovingRow, destination=ui.Destination;
        ClearDrag();
        Capture=false;
        pressed=ui.Held="";
        ui.Hover="";
        Invalidate();
        if(original>=0)
        {
            if(destination==original || destination<0 || original>=State.Files.Count || destination>=State.Files.Count) return;
            if(!ui.FileRegion.Contains(Logical(e.Location))) return;
            Remember();
            Input item=State.Files[original];
            State.Files.RemoveAt(original);
            State.Files.Insert(destination,item);
            State.Select(destination);
            RefreshPreview();
            return;
        }
        if(target!=null)
        {
            ui.SelectedObject=target.Key;
            if(target.Key.StartsWith("p"))
            {
                var ids=target.Key.Substring(1).Split(new[]{'_'},StringSplitOptions.None);
                int file=State.Files.FindIndex(f=>f.Id==int.Parse(ids[0]));
                if(file>=0) State.Select(file,Array.IndexOf(State.Files[file].Pages,int.Parse(ids[1])));
            }
            if(Math.Abs(shift.X)+Math.Abs(shift.Y)>3 && ui.PixelsPerMM>0)
            {
                Remember();
                if(State.Roll)
                    foreach(var other in ui.Targets.Where(o=>o.Key.StartsWith("p"))) State.Setup.Positions[other.Key]=other.Coords(0,0);
                State.Setup.Positions[target.Key]=target.Coords(shift.X/ui.PixelsPerMM,shift.Y/ui.PixelsPerMM);
                RefreshPreview();
            }
            return;
        }
        if (!drag && !string.IsNullOrEmpty(id) && ui.Hit(Logical(e.Location))==id)
            ActivateAction(id);
    }

    private void ClearDrag()
    {
        moving=resizing=scrolling=panning=false;
        ui.HeldObject=null;
        rowStart=ui.MovingRow=ui.Destination=-1;
    }

    protected override void OnMouseCaptureChanged(EventArgs e)
    {
        if (!Capture) { ClearDrag(); ui.Held=""; Invalidate(); }
        base.OnMouseCaptureChanged(e);
    }

    protected override void OnMouseWheel(MouseEventArgs e)
    {
        if(State.Current==null || edit!=null) return;
        int direction=Math.Sign(e.Delta);
        if(ui.Busy)
        {
            if(ui.CanCancel && !ui.Viewport.Contains(Logical(e.Location)))
                Navigate(State.Selected-direction,0);
            return;
        }
        if(ui.Viewport.Contains(Logical(e.Location)) && ui.Preview!=null)
        {
            AdjustZoom(direction>0?1.18f:1/1.18f,Logical(e.Location)); return;
        }
        if (Logical(e.Location).X<1048) Navigate(State.Selected,State.Page-direction);
        else Navigate(State.Selected-direction,0);
    }

    protected override void OnKeyDown(KeyEventArgs e)
    {
        if(edit!=null) return;
        if(ui.Busy)
        {
            if(!ui.CanCancel) return;
            if(e.KeyCode==Keys.Escape) StopWork();
            if(e.KeyCode==Keys.F11) Cinema();
            if(e.KeyCode==Keys.Up || e.KeyCode==Keys.Down)
                Navigate(State.Selected+(e.KeyCode==Keys.Up?-1:1),0);
            if(e.KeyCode==Keys.Left || e.KeyCode==Keys.Right)
                Navigate(State.Selected,State.Page+(e.KeyCode==Keys.Left?-1:1));
            return;
        }
        if(e.KeyCode==Keys.F11 || (cinema && e.KeyCode==Keys.Escape)) {Cinema();return;}
        if(e.Control && e.KeyCode==Keys.A)
        {
            State.Selection.UnionWith(State.Files.Select(f=>f.Id)); Invalidate();return;
        }
        if(e.KeyCode==Keys.D0 && e.Control){ui.Center();Invalidate();return;}
        if (e.Control && e.KeyCode==Keys.Z) Undo();
        if(e.Control && e.Shift && (e.KeyCode==Keys.S || e.KeyCode==Keys.O))return;
        if (e.Control && e.KeyCode==Keys.O) PickFiles();
        if(e.Control && e.KeyCode==Keys.T){OpenTools();return;}
        if(e.Control && e.KeyCode==Keys.B && !State.Wide && State.Current!=null)OpenPress(true);
        if(e.Control && e.KeyCode==Keys.D && !State.Wide && State.Current!=null)OpenPress(false);
        if (e.Control && e.KeyCode==Keys.S) Save();
        if (e.Control && e.KeyCode==Keys.P) Pages();
        if (e.KeyCode==Keys.Delete) Remove(false);
        if (e.KeyCode==Keys.Up || e.KeyCode==Keys.Down)
        {
            int offset=e.KeyCode==Keys.Up ? -1 : 1;
            if (e.Control) MoveItem(offset);
            else Navigate(State.Selected+offset,0);
        }
        if (e.KeyCode==Keys.Left || e.KeyCode==Keys.Right)
            Navigate(State.Selected,State.Page+(e.KeyCode==Keys.Left ? -1 : 1));
    }

    protected override void OnDragEnter(DragEventArgs e)
    {
        if (!ui.Busy && e.Data.GetDataPresent(DataFormats.FileDrop))
        {
            ui.Dragging=true;
            e.Effect=DragDropEffects.Copy;
            Invalidate();
        }
    }
    protected override void OnDragLeave(EventArgs e) { ui.Dragging=false; Invalidate(); }
    protected override void OnDragDrop(DragEventArgs e)
    {
        FinishSize(true);
        ui.Dragging=false;
        if (!ui.Busy) AddFiles((string[])e.Data.GetData(DataFormats.FileDrop));
        Invalidate();
    }
    protected override void OnActivated(EventArgs e)
    {
        base.OnActivated(e);
        if(closing)return;
        ui.MotionEnabled=WorkspaceView.MotionAllowed();
        Invalidate();
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        if (ClientSize.Width>0 && ClientSize.Height>0 && !closing)
        {
            ui.FastPaint=panning || resizing;
            PaintSurface(e);
            int delay=ui.StatusDelay;
            if(delay>0 && !expireTimer.Enabled){expireTimer.Interval=delay;expireTimer.Start();}
            if (ui.Animating && Enabled && Visible && WindowState!=FormWindowState.Minimized)
            {
                if(frameTimer.Interval!=ui.FrameInterval)frameTimer.Interval=ui.FrameInterval;
                if(!frameTimer.Enabled)frameTimer.Start();
            }
            else frameTimer.Stop();
        }
    }
    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        if (ui.Busy && e.CloseReason==CloseReason.UserClosing)
        {
            ui.Status="Дождитесь окончания обработки";
            Invalidate();
            e.Cancel=true;
            return;
        }
        FinishSize(false);
        closing=true;
        if(surface!=null)surface.Dispose();
        expireTimer.Dispose();
        ui.ReleaseResources();
        frameTimer.Dispose();
        previewTimer.Dispose();
        tileTimer.Dispose();
        ui.ClearTile();
        hint.Dispose();
        previewProcessor.ClosePreview();
        processor.Dispose();
        if (ui.Preview!=null) ui.Preview.Dispose();
        base.OnFormClosing(e);
    }
}
