using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Globalization;
using System.Collections.Generic;

internal partial class Job
{
    // Saved entries are immutable snapshots without input paths or selection history.
    private Dictionary<int,Job> saved=new Dictionary<int,Job>();
    internal HashSet<int> Selection=new HashSet<int>();
    private static readonly string[] Shared={"rollW","rollL","rollR","space","dpiWide","dpiDigital","copies","spare"};
    private static readonly Dictionary<string,string[]> Groups=new Dictionary<string,string[]> {
        {"grid",new[]{"grid","sheet","horizontal","cols","rows","bleed","gap","crop"}},
        {"eye",new[]{"eyes","eyeL","eyeR","eyeT","eyeB","stepX","stepY","offset","diameter"}},
        {"hem",new[]{"linked","hemL","hemR","hemT","hemB"}},
        {"cutset",new[]{"cutStyle","stroke","ink","dash","interval","inset","marks"}},
        {"rollQty",new[]{"rollQty"}},
        {"tiles",new[]{"tiles","separate","axis","byCount","tileCols","tileRows","tileW","tileH","overlap"}}
    };
    internal void Apply(Job from,string key)
    {
        bool all=key=="all";
        if(all||key=="size"||key=="swap")
        {
            Paper=from.Paper; CustomWidth=from.CustomWidth; CustomHeight=from.CustomHeight;
            Landscape=from.Landscape; Setup["inset"]=from.Setup["inset"];
        }
        if(all||key=="tiles")
        {
            foreach(string k in new[]{"seamX","seamY"})
            {
                string coords;
                if(from.Setup.Positions.TryGetValue(k,out coords))Setup.Positions[k]=coords;
                else Setup.Positions.Remove(k);
            }
        }
        if(all||key=="lock") Setup["ratioLock"]=from.Setup["ratioLock"];
        if(all||key=="fit") Fit=from.Fit;
        if(all||key=="color") Color=from.Color;
        if(all||key=="format") Format=from.Format;
        if(all||key=="quality") Quality=from.Quality;
        if(all||key=="cut"||key=="cutset") Cut=from.Cut;
        foreach(var group in Groups)
            if(all||key==group.Key)
                foreach(string field in group.Value) Setup[field]=from.Setup[field];
    }
    private Job Profile()
    {
        var result=new Job{Wide=Wide};
        result.Apply(this,"all");
        return result;
    }
    internal void Register(IEnumerable<Input> items,Job initial=null,bool restoring=false)
    {
        var defaults=(initial??this).Profile();
        if(!restoring)
        {
            if(Files.Count>0) defaults.Setup["rollQty"]=1;
            defaults.Setup.Forget("seam");
        }
        foreach(var item in items) saved[item.Id]=defaults;
    }
    internal void Commit(string key)
    {
        foreach(var id in Selection)
        {
            Job original;
            if(!saved.TryGetValue(id,out original)) continue;
            var update=original.Profile();
            update.Apply(this,key);
            saved[id]=update;
            bool moved=(key=="eye" || key=="hem") && Groups[key].Any(field=>field!="eyes" && original.Setup[field]!=update.Setup[field]);
            if(moved||key=="size"||key=="swap"||key=="all") Setup.Forget("g"+id+"_");
        }
    }
    internal void Pick(int index,bool ctrl,bool shift)
    {
        if(Current==null) return;
        var keep=new HashSet<int>(Selection);
        if(shift)
        {
            if(!ctrl) keep.Clear();
            for(int i=Math.Min(index,Selected);i<=Math.Max(index,Selected);i++) keep.Add(Files[i].Id);
        }
        else if(ctrl && keep.Contains(Files[index].Id) && keep.Count>1)
        {
            keep.Remove(Files[index].Id);
            if(!keep.Contains(Current.Id)) Select(Files.FindIndex(f=>keep.Contains(f.Id)));
            Selection=keep; return;
        }
        else if(!ctrl) keep.Clear();
        Select(index);
        Selection.UnionWith(keep);
    }
    private string FormatOf(Input f)
    {
        Job data;
        if(Roll) return "PDF";
        if(Current==f || !saved.TryGetValue(f.Id,out data)) return OutputFormat;
        return data.OutputFormat;
    }
    internal bool Separate {get{return Wide && !Roll && Files.Any(f=>{
        Job data;
        var q=f==Current || !saved.TryGetValue(f.Id,out data)?this:data;
        return q.Parts && q.Setup.On("separate");
    });}}
    internal bool Mixed {get {return PressOptions==null && !Roll && Files.Any(f=>FormatOf(f)!=OutputFormat);}}
    internal string[] Sources()
    {
        if(PressOptions!=null)return Files.Select(f=>f.Serialize()).ToArray();
        var eyePositions=Setup.Positions.Where(p=>p.Key.StartsWith("g",StringComparison.Ordinal)).ToLookup(p=>p.Key.Split('_')[0]);
        return Files.Select(f=>{
            Job data;
            var job=(f==Current || !saved.TryGetValue(f.Id,out data)?this:data).Profile();
            job.Roll=Roll;
            foreach(var k in Shared) job.Setup[k]=Setup[k];
            foreach(var pair in eyePositions["g"+f.Id]) job.Setup.Positions[pair.Key]=pair.Value;
            return f.Serialize()+"|"+job.Options;
        }).ToArray();
    }
    internal string PresetData()
    {
        var c=CultureInfo.InvariantCulture;
        return string.Join(",",Format,Color,Paper,Fit,Quality,Landscape?1:0,Cut?1:0,
            CustomWidth.ToString(c),CustomHeight.ToString(c),Merge?1:0)+";"+
            string.Join(";",Setup.Fields.Select(p=>p.Key+"="+p.Value.ToString(c)));
    }
    internal void ApplyPreset(string data)
    {
        var parts=data.Split(';'); var p=parts[0].Split(',');
        var job=new Job {Wide=Wide,Format=p[0],Color=int.Parse(p[1]),Paper=int.Parse(p[2]),Fit=int.Parse(p[3]),
            Quality=int.Parse(p[4]),Landscape=p[5]=="1",Cut=p[6]=="1",
            CustomWidth=decimal.Parse(p[7],CultureInfo.InvariantCulture),CustomHeight=decimal.Parse(p[8],CultureInfo.InvariantCulture)};
        if(!Formats.Contains(job.Format)||job.Color<0||job.Color>2||job.Fit<0||job.Fit>3||job.Quality<0||
            job.Quality>3||job.Paper < -1||job.Paper>24) throw new InvalidDataException("Проверьте пресет.");
        foreach(string value in parts.Skip(1))
        {
            var pair=value.Split('=');
            if(job.Setup.Fields.ContainsKey(pair[0])) job.Setup[pair[0]]=decimal.Parse(pair[1],CultureInfo.InvariantCulture);
        }
        if(job.Setup["rollQty"]<1 || job.Setup["rollQty"]>5000 || job.Usable<1)throw new InvalidDataException("Проверьте поля и количество копий на рулоне.");
        if(job.Setup["sheet"]<0 || job.Setup["sheet"]>3) throw new InvalidDataException("Неизвестный лист.");
        job.Setup["diameter"]=6;
        job.Setup["ink"]=0;
        if(job.Setup["cutStyle"]==2) job.Setup["inset"]=0;
        Apply(job,"all");
        if(Files.Count==Selection.Count)
        {
            Merge=p[9]=="1";
            foreach(string k in Shared) Setup[k]=job.Setup[k];
        }
        Commit("all");
    }
}

internal class Presets
{
    private readonly string filename;
    internal SortedDictionary<string,string> Items=new SortedDictionary<string,string>(StringComparer.CurrentCultureIgnoreCase);
    internal Presets(bool wide)
    {
        filename=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"OPU-Converter",
            wide?"wide.presets":"digital.presets");
        if(File.Exists(filename))
            foreach(var line in File.ReadAllLines(filename,Encoding.UTF8))
            {
                int i=line.IndexOf('\t');
                if(i>0) Items[line.Substring(0,i)]=line.Substring(i+1);
            }
    }
    internal void Write()
    {
        Directory.CreateDirectory(Path.GetDirectoryName(filename));
        var temp=filename+"."+Guid.NewGuid().ToString("N");
        File.WriteAllLines(temp,Items.Select(p=>p.Key+"\t"+p.Value),Encoding.UTF8);
        if(File.Exists(filename)) File.Replace(temp,filename,null);
        else File.Move(temp,filename);
    }
}
