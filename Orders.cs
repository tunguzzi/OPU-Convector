using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Forms;

internal partial class Input
{
    // One source may occur more than once in an order, each time with a
    // different page selection, rotation and roll placement.
    internal Input ForOrder(int[] pages,int[] angles)
    {
        var item=new Input {
            FilePath=FilePath, Origin=Origin, Type=Type, Size=Size, Detail=Detail, Color=Color,
            ImportedName=ImportedName, ImportFormat=ImportFormat, ImportMethod=ImportMethod, ImportWarning=ImportWarning,
            TotalPages=TotalPages, Pages=pages
        };
        for(int i=0;i<pages.Length;i++)if(angles[i]!=0)item.rotations[pages[i]]=angles[i];
        return item;
    }
}

internal partial class Job
{
    // Press choices belong to this order. Undoing a restore recovers the
    // previous order with its own sheet settings and per-file quantities.
    internal Dictionary<string,decimal>[] PressMemory={new Dictionary<string,decimal>(),new Dictionary<string,decimal>()};
    internal Dictionary<string,decimal> MixedMemory=new Dictionary<string,decimal>();
    internal Job OrderSettings(Input file)
    {
        Job settings;
        var data=Current==file || !saved.TryGetValue(file.Id,out settings)?this:settings;
        var result=data.Profile();
        result.Merge=Merge;
        foreach(var key in Shared)result.Setup[key]=Setup[key];
        return result;
    }
}

// A bounded, versioned data format. No absolute paths, executable actions,
// serialized objects or artwork. Source paths are supplied only by the operator.
internal sealed class WorkspaceOrder
{
    const string Magic="OPU-ORDER-1";
    const int MaxBytes=32*1024*1024;
    internal sealed class Source
    {
        internal string Name;
        internal byte[] Hash;
    }
    sealed class Item
    {
        internal string Name,Kind,Detail;
        internal int Source,Member,Total;
        internal int[] Pages,Angles;
        internal Job Settings;
        internal bool Selected;
        internal Dictionary<string,string> Marks=new Dictionary<string,string>();
        internal Dictionary<string,decimal> Mixed=new Dictionary<string,decimal>();
    }

    internal readonly List<Source> Sources=new List<Source>();
    readonly List<Item> rows=new List<Item>();
    internal readonly Dictionary<string,decimal>[] Press={new Dictionary<string,decimal>(),new Dictionary<string,decimal>()};
    internal readonly Dictionary<string,decimal> Mixed=new Dictionary<string,decimal>();
    internal bool Wide,Roll;
    int selected,page;
    static readonly CultureInfo Inv=CultureInfo.InvariantCulture;
    static void Check(bool valid)
    {
        if(!valid)throw new InvalidDataException("Проверьте файл заказа. Данные повреждены или несовместимы с этой версией.");
    }
    static int Number(int value,int min,int max){Check(value>=min && value<=max);return value;}
    static string Name(BinaryReader reader)
    {
        string value=reader.ReadString();
        Check(value.Length>0 && value.Length<1024 && value==Path.GetFileName(value) &&
              value.IndexOfAny(new[]{'/', '\\', ':', '\r', '\n','\0'})<0);
        return value;
    }
    static int MemberOf(Input file)
    {
        int n;
        // The archive reader gives duplicate names different numbered folders.
        return file.FilePath!=file.Origin &&
            int.TryParse(Path.GetFileName(Path.GetDirectoryName(file.FilePath)),out n) ? n : -1;
    }
    static byte[] Fingerprint(string path,Action check)
    {
        using(var file=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read,65536,FileOptions.SequentialScan))
        using(var hash=SHA256.Create())
        {
            var buffer=new byte[262144];
            int n;
            while((n=file.Read(buffer,0,buffer.Length))>0)
            {
                check();
                hash.TransformBlock(buffer,0,n,buffer,0);
            }
            hash.TransformFinalBlock(buffer,0,0);
            return hash.Hash;
        }
    }

    static void WriteValues(BinaryWriter writer,IEnumerable<KeyValuePair<string,decimal>> fields)
    {
        var entries=fields.ToArray();
        writer.Write(entries.Length);
        foreach(var kv in entries){writer.Write(kv.Key);writer.Write(kv.Value);}
    }
    static void ReadValues(BinaryReader reader,Dictionary<string,decimal> values)
    {
        int n=Number(reader.ReadInt32(),0,40);
        for(int i=0;i<n;i++)
        {
            string key=reader.ReadString();
            decimal v=reader.ReadDecimal();
            switch(key)
            {
                case "sheet":case "fit": Check(v>=0 && v<=3);break;
                case "color":case "pair":case "view":Check(v>=0 && v<=2);break;
                case "orient":case "flip":case "marks":Check(v==0 || v==1);break;
                case "trim":Check(v>=0 && v<=5);break;
                case "front":case "back":Check(v>=0 && v<=1000000);break;
                case "qty":Check(v>=1 && v<=10000);break;
                case "nx":case "ny":Check(v>=1 && v<=50);break;
                case "w":case "h":Check(v>=0 && v<=100000);break;
                case "gap":case "bleed":case "margin":Check(v>=0 && v<=200);break;
                case "caliper":Check(v>=0 && v<=2);break;
                case "backX":case "backY":Check(v>=-20 && v<=20);break;
                default:Check(false);break;
            }
            values.Add(key,v);
        }
    }
    static void Validate(Job job)
    {
        var f=job.Setup;
        Check(job.CustomWidth>=1 && job.CustomWidth<=100000 && job.CustomHeight>=1 && job.CustomHeight<=100000);
        foreach(var kv in f.Fields)
        {
            decimal v=kv.Value;
            Check(v>=0 && v<=1000000);
            switch(kv.Key)
            {
                case "sheet":Check(v<=3 && v==Math.Truncate(v));break;
                case "axis":case "cutStyle":Check(v<=2 && v==Math.Truncate(v));break;
                case "cols":case "rows":Check(v>=1 && v<=50 && v==Math.Truncate(v));break;
                case "tileCols":case "tileRows":Check(v>=1 && v<=2000 && v==Math.Truncate(v));break;
                case "tileW":case "tileH":Check(v>=10 && v<=5000);break;
                case "rollQty":Check(v>=1 && v<=5000 && v==Math.Truncate(v));break;
                case "dpiWide":case "dpiDigital":Check(v>=20 && v<=1200);break;
                case "stepX":case "stepY":Check(v>=6.6m && v<=5000);break;
                case "dash":case "interval":Check(v>=.1m && v<=500);break;
                case "stroke":Check(v>=.05m && v<=20);break;
                case "offset":Check(v>=3.3m && v<=500);break;
                case "rollW":Check(v>=50 && v<=10000);break;
                case "rollL":case "rollR":Check(v<=5000);break;
                case "space":case "overlap":Check(v<=500);break;
                case "hemL":case "hemT":case "hemR":case "hemB":case "inset":Check(v<=1000);break;
                case "bleed":Check(v<=30);break;
                case "gap":Check(v<=200);break;
                case "copies":Check(v>=1);break;
                case "diameter":case "spare":break;
                default:Check(v==0 || v==1);break;
            }
        }
        Check(job.Usable>=1);
    }
    static string Ratios(string value)
    {
        if(value=="")return value;
        var parts=value.Split(':');
        Check(parts.Length<2000);
        double prev=0;
        foreach(var part in parts)
        {
            double ratio=double.Parse(part,NumberStyles.Float,Inv);
            Check(ratio>prev && ratio<1);
            prev=ratio;
        }
        return value;
    }

    internal static void Save(string destination,Job job,Dictionary<string,decimal>[] press,
        Dictionary<string,decimal> mixed,Action check,Action<string,int,int> report)
    {
        Check(job.Files.Count>0 && job.Files.Count<=10000 && job.PageCount<=1000000);
        var paths=job.Files.Select(f=>f.Origin).Distinct(StringComparer.OrdinalIgnoreCase).ToList();
        if(paths.Contains(destination,StringComparer.OrdinalIgnoreCase))
            throw new InvalidDataException("Выберите отдельное имя для заказа. Перезаписывать исходники нельзя.");
        var ids=new Dictionary<string,int>(StringComparer.OrdinalIgnoreCase);
        var marks=job.Setup.Positions.Where(p=>p.Key.StartsWith("p") || p.Key.StartsWith("g"))
            .ToLookup(p=>p.Key.Split('_')[0]);
        using(var data=new MemoryStream())
        using(var writer=new BinaryWriter(data,Encoding.UTF8,true))
        {
            writer.Write(Magic);
            writer.Write(job.Wide);
            writer.Write(job.Roll);
            writer.Write(job.Selected);
            writer.Write(job.Page);
            writer.Write(paths.Count);
            foreach(string path in paths)
            {
                check();
                var name=Path.GetFileName(path);
                report(name,ids.Count,paths.Count);
                ids.Add(path,ids.Count);
                writer.Write(name);
                writer.Write(Fingerprint(path,check));
            }
            if(!job.Wide)
            {
                WriteValues(writer,press[0]);
                WriteValues(writer,press[1]);
                WriteValues(writer,mixed.Where(p=>!p.Key.Contains(":")));
            }
            writer.Write(job.Files.Count);
            foreach(var file in job.Files)
            {
                check();
                writer.Write(ids[file.Origin]);
                writer.Write(MemberOf(file));
                writer.Write(file.Name);
                writer.Write(file.DisplayType);
                writer.Write(file.Detail??"");
                writer.Write(file.TotalPages);
                writer.Write(job.Selection.Contains(file.Id));
                writer.Write(file.Pages.Length);
                foreach(int n in file.Pages){writer.Write(n);writer.Write(file.Rotation(n));}
                var settings=job.OrderSettings(file);
                Validate(settings);
                writer.Write(settings.PresetData());
                foreach(var seam in new[]{"seamX","seamY"})
                {
                    string value;
                    writer.Write(settings.Setup.Positions.TryGetValue(seam,out value)?Ratios(value):"");
                }
                var coords=marks["p"+file.Id].Concat(marks["g"+file.Id]).ToArray();
                Check(coords.Length<=300000);
                writer.Write(coords.Length);
                foreach(var entry in coords)
                {
                    writer.Write(entry.Key[0]+entry.Key.Substring(entry.Key.IndexOf('_')));
                    writer.Write(entry.Value);
                }
                if(!job.Wide)
                {
                    var prefix=file.Id+":";
                    var fields=new Dictionary<string,decimal>();
                    foreach(var k in new[]{"w","h","qty","fit","color"})
                    {
                        decimal v;
                        if(mixed.TryGetValue(prefix+k,out v))fields[k]=v;
                    }
                    WriteValues(writer,fields);
                }
                if(data.Length>MaxBytes-32)throw new InvalidDataException("Слишком много данных для одного заказа.");
            }
            writer.Flush();check();
            byte[] digest;
            using(var sha=SHA256.Create())digest=sha.ComputeHash(data.GetBuffer(),0,(int)data.Length);
            string temp=destination+"."+Guid.NewGuid().ToString("N")+".tmp";
            try
            {
                using(var stream=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
                {
                    data.WriteTo(stream);stream.Write(digest,0,digest.Length);
                }
                check();
                if(File.Exists(destination))File.Replace(temp,destination,null);
                else File.Move(temp,destination);
            }
            finally{if(File.Exists(temp))File.Delete(temp);}
        }
    }

    internal static WorkspaceOrder Read(string path,bool wide)
    {
        var order=new WorkspaceOrder();
        using(var stream=File.OpenRead(path))
        {
            Check(stream.Length>40 && stream.Length<=MaxBytes);
            var contents=new BinaryReader(stream).ReadBytes((int)stream.Length);
            int length=contents.Length-32;
            using(var sha=SHA256.Create())Check(sha.ComputeHash(contents,0,length).SequenceEqual(contents.Skip(length)));
            using(var reader=new BinaryReader(new MemoryStream(contents,0,length,false)))
            {
                Check(reader.ReadString()==Magic);
                order.Wide=reader.ReadBoolean();
                if(order.Wide!=wide)throw new InvalidDataException("Для этого заказа откройте раздел «"+
                    (order.Wide?"Широкоформатная печать":"Цифровая печать")+"».");
                order.Roll=reader.ReadBoolean();
                Check(wide || !order.Roll);
                order.selected=reader.ReadInt32();
                order.page=reader.ReadInt32();
                int count=Number(reader.ReadInt32(),1,10000);
                for(int i=0;i<count;i++)order.Sources.Add(new Source{Name=Name(reader),Hash=reader.ReadBytes(32)});
                if(!wide)
                {
                    ReadValues(reader,order.Press[0]);ReadValues(reader,order.Press[1]);ReadValues(reader,order.Mixed);
                }
                int n=Number(reader.ReadInt32(),1,10000);
                int remaining=1000000;
                for(int i=0;i<n;i++)
                {
                    var row=new Item { Source=Number(reader.ReadInt32(),0,count-1),Member=Number(reader.ReadInt32(),-1,5000),
                        Name=Name(reader),Kind=reader.ReadString(),Detail=reader.ReadString(),Total=Number(reader.ReadInt32(),1,10000000),
                        Selected=reader.ReadBoolean() };
                    int pages=Number(reader.ReadInt32(),1,Math.Min(remaining,row.Total));
                    remaining-=pages;
                    row.Pages=new int[pages];row.Angles=new int[pages];
                    for(int j=0;j<pages;j++)
                    {
                        row.Pages[j]=Number(reader.ReadInt32(),j==0?0:row.Pages[j-1]+1,row.Total-1);
                        row.Angles[j]=Number(reader.ReadInt32(),0,270);
                        Check(row.Angles[j]%90==0);
                    }
                    row.Settings=new Job{Wide=wide};
                    row.Settings.ApplyPreset(reader.ReadString());
                    Validate(row.Settings);
                    foreach(var seam in new[]{"seamX","seamY"})
                    {
                        string value=Ratios(reader.ReadString());
                        if(value!="")row.Settings.Setup.Positions[seam]=value;
                    }
                    int positions=Number(reader.ReadInt32(),0,300000);
                    for(int j=0;j<positions;j++)
                    {
                        var key=reader.ReadString().Split('_');
                        Check((key.Length==2 || key.Length==3) && (key[0]=="p" || key[0]=="g"));
                        int pageIndex=Number(int.Parse(key[1],Inv),0,10000000);
                        string suffix=key.Length==2?"":"_"+Number(int.Parse(key[2],Inv),0,1000000);
                        var values=reader.ReadString().Split(':');
                        Check(values.Length==2);
                        decimal x=decimal.Parse(values[0],NumberStyles.AllowDecimalPoint,Inv);
                        decimal y=decimal.Parse(values[1],NumberStyles.AllowDecimalPoint,Inv);
                        Check(x<=1e10m && y<=1e10m);
                        row.Marks.Add(key[0]+"_"+pageIndex+suffix,x.ToString(Inv)+":"+y.ToString(Inv));
                    }
                    if(!wide)ReadValues(reader,row.Mixed);
                    order.rows.Add(row);
                }
                Number(order.selected,0,n-1);
                Number(order.page,0,order.rows[order.selected].Pages.Length-1);
                Check(reader.BaseStream.Position==length);
            }
        }
        return order;
    }

    // Match only the operator's explicit selection. A single renamed item can
    // be inferred after resolving the other names. Restore checks its bytes
    // against the original before applying anything to the workspace.
    internal string[] MatchSources(string[] paths)
    {
        var result=new string[Sources.Count];
        var names=paths.ToLookup(Path.GetFileName,StringComparer.OrdinalIgnoreCase);
        var missing=Sources.Count;
        var used=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach(var group in Enumerable.Range(0,Sources.Count).GroupBy(i=>Sources[i].Name,StringComparer.OrdinalIgnoreCase))
        {
            if(group.Count()!=1 || names[group.Key].Count()!=1)continue;
            result[group.First()]=names[group.Key].First();
            used.Add(result[group.First()]);
            missing--;
        }
        if(missing==1 && paths.Length==Sources.Count)
            result[Array.IndexOf(result,null)]=paths.First(p=>!used.Contains(p));
        return result;
    }

    internal Job Restore(string[] paths,Func<string,List<Input>> import,List<string> differences,
        Action check,Action<string,int,int> report)
    {
        Check(paths.Length==Sources.Count);
        var requests=rows.ToLookup(row=>row.Source);
        var matched=new Dictionary<Item,Input>();
        for(int i=0;i<paths.Length;i++)
        {
            check();
            string path=paths[i],name=Path.GetFileName(path);
            report(name,i,paths.Length);
            if(!Fingerprint(path,check).SequenceEqual(Sources[i].Hash))
                differences.Add(Sources[i].Name+"  →  "+name+"  ·  содержимое изменилось");
            var list=import(path);
            if(list.Count==0)throw new InvalidDataException("Не удалось открыть «"+name+"».");
            // An archive may contain several different designs called e.g.
            // "front.pdf". Only move by name if both sides have one such
            // member. Repeating the same source intentionally remains valid.
            var bySlot=list.ToDictionary(MemberOf);
            var byName=list.ToLookup(f=>f.Name);
            foreach(var group in requests[i].GroupBy(row=>row.Name))
            {
                var candidates=byName[group.Key];
                var single=group.Select(r=>r.Member).Distinct().Take(2).Count()==1;
                Input replacement=null;
                if(single)
                {
                    if(list.Count==1 && group.Key==Sources[i].Name && list[0].Name==name)
                        replacement=list[0]; // A renamed stand-alone source.
                    else if(candidates.Count()==1)replacement=candidates.First();
                }
                foreach(var row in group)
                {
                    Input source;
                    if(!bySlot.TryGetValue(row.Member,out source) || source.Name!=row.Name)
                        source=replacement;
                    if(source==null)
                        throw new InvalidDataException("В архиве «"+name+"» не найден однозначный исходник «"+row.Name+"». Проверьте состав архива.");
                    matched.Add(row,source);
                }
            }
        }
        var job=rows[selected].Settings.Copy();
        job.Roll=Roll;
        job.PressMemory=Press.Select(p=>new Dictionary<string,decimal>(p)).ToArray();
        job.MixedMemory=new Dictionary<string,decimal>(Mixed);
        foreach(var row in rows)
        {
            check();
            var source=matched[row];
            if(source.TotalPages<=row.Pages.Last())
                throw new InvalidDataException(row.Name+" — отсутствует страница "+(row.Pages.Last()+1)+". Выберите исходный файл.");
            if(row.Total!=source.TotalPages || row.Kind!=source.DisplayType || row.Detail!=source.Detail)
                differences.Add(row.Name+"  ·  "+row.Kind+", "+row.Detail+", стр. "+row.Total+
                    "  →  "+source.DisplayType+", "+source.Detail+", стр. "+source.TotalPages);
            var file=source.ForOrder(row.Pages,row.Angles);
            if(!Wide && row.Mixed.Count>0)
            {
                decimal w=0,h=0;
                Check(row.Mixed.TryGetValue("w",out w) && row.Mixed.TryGetValue("h",out h)
                    && ((w==0 && h==0) || (w>=1 && h>=1)));
            }
            job.Register(new[]{file},row.Settings,true);
            job.Files.Add(file);
            foreach(var p in row.Marks)
                job.Setup.Positions[p.Key.Substring(0,1)+file.Id+p.Key.Substring(1)]=p.Value;
            foreach(var p in row.Mixed)job.MixedMemory[file.Id+":"+p.Key]=p.Value;
        }
        job.Select(selected,page);
        for(int i=0;i<rows.Count;i++)if(rows[i].Selected)job.Selection.Add(job.Files[i].Id);
        return job;
    }
}

internal sealed partial class MainWindow
{
    const string OrderFilter="Заказ ОПУ (*.opu)|*.opu";

    private void CheckOrderCancel()
    {
        if(processor.Cancelled)throw new OperationCanceledException();
    }

    private async void SaveOrder()
    {
        if(ui.Busy || State.Current==null)return;
        var job=State.Copy();
        string destination;
        using(var pick=new SaveFileDialog {Title="Сохранить настройки заказа без исходных макетов",
            FileName=Path.GetFileNameWithoutExtension(job.Current.Name)+"_заказ.opu",DefaultExt="opu",
            Filter=OrderFilter,OverwritePrompt=true,RestoreDirectory=true})
        {
            if(pick.ShowDialog(this)!=DialogResult.OK)return;
            destination=pick.FileName;
        }
        if(job.Files.Concat(otherJob.Files).Any(f=>new[]{f.FilePath,f.Origin}.Contains(destination,StringComparer.OrdinalIgnoreCase))
            || !string.Equals(Path.GetExtension(destination),".opu",StringComparison.OrdinalIgnoreCase))
        {
            MessageBox.Show(this,"Выберите отдельный файл заказа с расширением .opu.",Text);
            return;
        }
        ui.Busy=true;
        try
        {
            using(var work=new WorkProgress(this,ui,processor,"Сохраняю заказ",true))
                await Task.Run(()=>WorkspaceOrder.Save(destination,job,job.PressMemory,job.MixedMemory,CheckOrderCancel,work.Report));
            ui.Status="Сохранено  ·  "+Path.GetFileName(destination);
        }
        catch(OperationCanceledException){ui.Status="Сохранение отменено";}
        catch(Exception ex){MessageBox.Show(this,ex.Message,"Не удалось сохранить заказ",MessageBoxButtons.OK,MessageBoxIcon.Warning);}
        finally{ui.Busy=false;Invalidate();}
    }

    // Only read files chosen by the operator. Matching is by basename, with
    // individual prompts for renamed files or sources with duplicate names.
    private string[] PickOrderSources(WorkspaceOrder order,string directory)
    {
        var result=new string[order.Sources.Count];
        if(result.Length>1)
        {
            using(var pick=new OpenFileDialog{Title="Выберите исходники заказа ("+result.Length+"). Можно выделить сразу несколько.",
                InitialDirectory=directory,RestoreDirectory=true,Filter="Макеты, документы и архивы|*.*",Multiselect=true,
                CheckFileExists=true,AddExtension=false})
            {
                if(pick.ShowDialog(this)!=DialogResult.OK)return null;
                directory=Path.GetDirectoryName(pick.FileName);
                result=order.MatchSources(pick.FileNames);
            }
        }
        for(int i=0;i<result.Length;i++)
        {
            if(result[i]!=null)continue;
            string name=order.Sources[i].Name;
            using(var pick=new OpenFileDialog{Title="Исходник "+(i+1)+" из "+result.Length+"  ·  "+name,
                InitialDirectory=directory,RestoreDirectory=true,Filter="Макеты, документы и архивы|*.*",CheckFileExists=true,AddExtension=false})
            {
                if(pick.ShowDialog(this)!=DialogResult.OK)return null;
                directory=Path.GetDirectoryName(pick.FileName);
                result[i]=pick.FileName;
            }
        }
        return result;
    }

    private async void RestoreOrder(string path=null)
    {
        if(ui.Busy)return;
        if(path==null)
        {
            using(var pick=new OpenFileDialog{Title="Открыть заказ",Filter=OrderFilter,RestoreDirectory=true,CheckFileExists=true})
            {
                if(pick.ShowDialog(this)!=DialogResult.OK)return;
                path=pick.FileName;
            }
        }
        ui.Busy=true;
        var imports=new List<Input>();
        bool applied=false;
        try
        {
            bool wide=State.Wide;
            var order=await Task.Run(()=>WorkspaceOrder.Read(path,wide));
            var sources=PickOrderSources(order,Path.GetDirectoryName(path));
            if(sources==null)return;
            Job loaded;
            var differences=new List<string>();
            using(var work=new WorkProgress(this,ui,processor,"Восстанавливаю заказ",true))
            {
                loaded=await Task.Run(()=>order.Restore(sources,file=>{
                    var list=Input.Load(processor,file,differences).ToList();
                    imports.AddRange(list);
                    return list;
                },differences,CheckOrderCancel,work.Report));
                CheckOrderCancel();
            }
            if(differences.Count>0)
            {
                var report=string.Join("\n",differences.Take(10));
                if(differences.Count>10)report+="\nЕщё отличий — "+(differences.Count-10);
                if(MessageBox.Show(this,report+"\n\nМакеты отличаются от сохранённого заказа. Применить настройки к этим файлам?",
                    "Проверка исходников",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return;
            }
            Remember();
            ui.State=loaded;
            ui.SelectedObject=loaded.Roll?"p"+loaded.Current.Id+"_"+loaded.Current.Pages[loaded.Page]:"";
            ui.Center();
            applied=true;
            RefreshPreview();
            ui.Status="Заказ открыт  ·  "+loaded.Files.Count+" файлов";
        }
        catch(OperationCanceledException){ui.Status="Открытие отменено";}
        catch(Exception ex){MessageBox.Show(this,ex.Message,"Не удалось открыть заказ",MessageBoxButtons.OK,MessageBoxIcon.Warning);}
        finally
        {
            if(!applied && imports.Count!=0)await Task.Run(()=>processor.DiscardImports(imports));
            ui.Busy=false;Invalidate();
        }
    }
}
