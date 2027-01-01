using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Globalization;

internal partial class Input
{
    internal string FilePath, Type, Size, Detail, Color, ImportedName, ImportFormat, ImportMethod, ImportWarning;
    internal string DisplayType {get{return ImportFormat??Type;}}
    internal bool IsDocument {get{return ImportFormat!=null;}}
    internal int[] Pages;
    private static int sequence;
    internal readonly int Id = ++sequence;
    private Dictionary<int,int> rotations = new Dictionary<int,int>();
    internal int Rotation(int n) { int value; return rotations.TryGetValue(n,out value)?value:0; }
    internal Input Rotated(int index,int degrees)
    {
        var copy=WithPages(Pages);
        copy.rotations=new Dictionary<int,int>(rotations);
        copy.rotations[Pages[index]]=degrees;
        return copy;
    }
    internal string Name { get { return ImportedName??Path.GetFileName(FilePath); } }

    internal int TotalPages;
    internal bool PageChoice {get{return Type=="PDF" || Type=="TIFF" && TotalPages>1;}}
    internal string Origin;
    internal static IEnumerable<Input> Load(Processor processor, string path, List<string> errors,
        string[] retryMembers=null, List<string> failedMembers=null)
    {
        var fields=new[]{"info",Processor.Encode(path)};
        if(retryMembers!=null && retryMembers.Length>0)fields=fields.Concat(retryMembers.Select(Processor.Encode)).ToArray();
        var info=processor.Request(fields);
        for (int i=0;i<info.Length;i+=6)
        {
            if (info[i+1]=="ERROR")
            {
                if(failedMembers!=null)failedMembers.Add(Path.GetFileName(Path.GetDirectoryName(info[i]))+"|"+Path.GetFileName(info[i]));
                errors.Add(Path.GetFileName(path)+" / "+Path.GetFileName(info[i])+" — "+info[i+4]);
                continue;
            }
            long length = long.Parse(info[i+2], CultureInfo.InvariantCulture);
            string size = length < 1048576 ? (length / 1024d).ToString("0.#") + " КБ"
                        : length < 1073741824 ? (length / 1048576d).ToString("0.##") + " МБ"
                        : (length / 1073741824d).ToString("0.##") + " ГБ";
            int pages = int.Parse(info[i+3]);
            var doc=info[i+5].StartsWith("@") ? info[i+5].Substring(1).Split(new[]{'|'},4,StringSplitOptions.None):new string[0];
            bool converted=doc.Length==4;
            yield return new Input {
                ImportedName=converted?doc[1]:null,ImportFormat=converted?doc[0]:null,
                ImportMethod=converted?doc[2]:null,ImportWarning=converted?doc[3]:null,
                FilePath = info[i], Origin = path, Type = info[i+1], Size = size,
                Pages = Enumerable.Range(0, pages).ToArray(), TotalPages = pages,
                Detail = info[i+4].Replace(".", ","), Color = converted?(info[i+1]=="TIFF"?"RGB":"—"):info[i+5]
            };
        }
    }

    internal Input WithPages(int[] pages)
    {
        var copy = (Input)MemberwiseClone();
        copy.Pages = pages;
        return copy;
    }

    internal string Serialize(int page = -1)
    {
        var chosen=page<0 ? Pages : new[]{Pages[page]};
        return Processor.Encode(FilePath)+":"+Type+":"+string.Join(",",chosen)+":"+Id+":"+string.Join(",",chosen.Select(Rotation))
            +(ImportedName==null ? "" : ":"+Processor.Encode(ImportedName));
    }

    internal Input Exclude(int page)
    {
        var copy = (Input)MemberwiseClone();
        copy.Pages = Pages.Where((p, index) => index != page).ToArray();
        return copy;
    }
}

internal sealed class PrintSetup
{
    internal Dictionary<string,decimal> Fields = new Dictionary<string,decimal> {
        {"grid",0},{"cols",2},{"rows",3},{"sheet",0},{"horizontal",0},{"gap",6},{"bleed",0},{"crop",1},
        {"cutStyle",0},{"ratioLock",0},{"ink",0},{"stroke",.2m},{"interval",1.5m},{"dash",2},{"inset",.4m},{"marks",0},
        {"hemL",0},{"hemR",0},{"hemT",0},{"hemB",0},
        {"eyes",0},{"eyeL",1},{"eyeR",1},{"eyeT",1},{"eyeB",1},{"offset",25},{"stepX",500},{"stepY",500},{"diameter",6},
        {"byCount",0},{"tileCols",2},{"tileRows",2},{"tiles",0},{"tileW",1000},{"tileH",1500},{"overlap",20},{"rollW",1600},{"space",10},{"rollL",0},{"rollR",0},{"rollQty",1},
        {"line",0},{"separate",0},{"axis",1},{"linked",1},{"copies",100},{"spare",0},{"dpiDigital",300},{"dpiWide",100}
    };
    internal Dictionary<string,string> Positions = new Dictionary<string,string>();
    internal decimal this[string key] { get {return Fields[key];} set {Fields[key]=value;} }
    internal bool On(string key) {return this[key]!=0;}
    internal void Forget(string prefix)
    {
        foreach(var key in Positions.Keys.Where(k=>k.StartsWith(prefix)).ToArray()) Positions.Remove(key);
    }
    internal PrintSetup Copy()
    {
        return new PrintSetup {Fields=new Dictionary<string,decimal>(Fields),Positions=new Dictionary<string,string>(Positions)};
    }

    internal string Encode(Job job)
    {
        var fields=new Dictionary<string,decimal>(Fields);
        int paper=(int)this["sheet"];
        int[] widths={320,225,297,210}, heights={450,320,420,297};
        fields["sheetW"]=On("horizontal")?heights[paper]:widths[paper];
        fields["sheetH"]=On("horizontal")?widths[paper]:heights[paper];
        fields["threshold"]=this[job.Wide?"dpiWide":"dpiDigital"];
        if (!job.Wide)
        {
            foreach(string k in new[]{"eyes","tiles","hemL","hemR","hemT","hemB"}) fields[k]=0;
            fields["marks"]=On("grid")?this["crop"]:0;
        }
        if (job.Roll) fields["tiles"]=0;
        string mode=job.Wide?(job.Roll?"roll":"wide"):On("grid")?"grid":"digital";
        return ";mode="+mode+";"+string.Join(";",fields.Select(f=>f.Key+"="+f.Value.ToString(CultureInfo.InvariantCulture))
            .Concat(Positions.Select(p=>p.Key+"="+p.Value)));
    }
}

internal partial class Job
{
    internal static readonly string[] Formats = { "PDF", "TIFF", "JPEG", "PNG" };
    internal static readonly string[] Colors = { "Исходный", "RGB", "CMYK" };
    internal static readonly string[] Placement = { "Вписать", "Заполнить", "Исходный размер", "Растянуть" };
    internal static readonly string[] Compression = { "Без потерь", "Слабое", "Среднее", "Сильное" };
    internal static readonly int[] Widths = {841, 594, 420, 297, 210, 148, 105, 74, 52, 37, 26};
    internal static readonly int[] Heights = {1189, 841, 594, 420, 297, 210, 148, 105, 74, 52, 37};
    internal List<Input> Files = new List<Input>();
    internal int Selected, Page, First, Color, Paper, Fit, Quality;
    internal string Format = "PDF", PressOptions;
    internal bool Landscape, Merge = true, Wide, Roll, Cut;
    internal PrintSetup Setup=new PrintSetup();
    internal bool Parts { get {return Wide && !Roll && Setup.On("tiles");} }
    internal bool PdfOnly { get {return Roll || Parts;} }
    internal string OutputFormat { get {return PdfOnly?"PDF":Format;} }
    internal int Angle {get {return Current==null?0:Current.Rotation(Current.Pages[Page]);}}
    internal decimal CustomWidth = 210, CustomHeight = 297;

    internal Job Copy()
    {
        var job = (Job)MemberwiseClone();
        job.Files = new List<Input>(Files);
        job.Setup = Setup.Copy();
        job.saved=new Dictionary<int,Job>(saved);
        job.Selection=new HashSet<int>(Selection);
        return job;
    }
    internal int RollQuantity(Input input)
    {
        Job data;
        return (int)(Current==input || !saved.TryGetValue(input.Id,out data)?Setup:data.Setup)["rollQty"];
    }
    internal decimal Usable {get{return Setup["rollW"]-Setup["rollL"]-Setup["rollR"];}}
    internal Input Current { get { return Files.Count == 0 ? null : Files[Selected]; } }
    internal bool Multi { get { return (OutputFormat == "PDF" || OutputFormat == "TIFF") && !Mixed && !Separate; } }
    internal int PageCount { get { return Files.Sum(f => f.Pages.Length); } }
    internal int OutputCount { get { return Roll || Merge && Multi ? 1 : Files.Sum(f=> {var fmt=FormatOf(f); return fmt=="PDF" || fmt=="TIFF" ? 1 : f.Pages.Length;}); } }
    internal bool RasterPDF { get { return Format == "PDF" && (Color != 0 || Quality != 0) && Files.Any(f => f.Type == "PDF"); } }
    internal bool Plus { get { return Paper > 0 && Paper <=22 && Paper % 2 == 0; } }
    internal string PaperName
    {
        get { return Paper==23?"SRA3":Paper==24?"SRA4":Paper < 0 ? "Свой размер" : Paper == 0 ? "Исходный" : "A" + ((Paper-1)/2) + (Plus ? "+" : ""); }
    }

    internal decimal Width
    {
        get
        {
            if (Paper==23) return Landscape?450:320;
            if (Paper==24) return Landscape?320:225;
            if (Paper < 0) return CustomWidth;
            if (Paper == 0) return 0;
            return (Landscape ? Heights : Widths)[(Paper-1)/2] + (Plus ? 4 : 0);
        }
    }
    internal decimal Height
    {
        get
        {
            if (Paper==23) return Landscape?320:450;
            if (Paper==24) return Landscape?225:320;
            if (Paper < 0) return CustomHeight;
            if (Paper == 0) return 0;
            return (Landscape ? Widths : Heights)[(Paper-1)/2] + (Plus ? 4 : 0);
        }
    }

    internal string Options
    {
        get
        {
            if(PressOptions!=null)return PressOptions;
            string model = OutputFormat == "PNG" ? "RGB" : Color == 0 ? "auto" : Colors[Color];
            int quality = OutputFormat == "PNG" ? 0 : OutputFormat == "JPEG" && Quality == 0 ? 95 :
                          new [] { 0, 94, 75, 50 }[Quality];
            return string.Format(CultureInfo.InvariantCulture, "{0},{1},{2},{3},{4},{5},{6},{7},{8}",
                OutputFormat, model, Width, Height, new [] {"fit", "fill", "actual","stretch"}[Fit], quality,
                0, Wide && Cut ? 1 : 0, Plus ? 1 : 0)+Setup.Encode(this);
        }
    }

    internal void Select(int index, int page = 0)
    {
        Selected = Math.Max(0, Math.Min(Files.Count-1, index));
        Selection.Clear();
        if(Current!=null)
        {
            Selection.Add(Current.Id);
            Job data;
            if(saved.TryGetValue(Current.Id,out data)) Apply(data,"all");
        }
        Page = Current == null ? 0 : Math.Max(0, Math.Min(Current.Pages.Length-1, page));
        First = Math.Max(0, Math.Min(Files.Count - 6, Math.Max(Selected-5, Math.Min(First, Selected))));
    }

    internal string[] BuildExport(string output, bool directory)
    {
        var mode = (Roll || Merge) && Multi ? "merge" : "batch";
        var args = new [] {"export", Options, mode, Processor.Encode(output), directory ? "folder" : "file"};
        return args.Concat(Sources()).ToArray();
    }
}
