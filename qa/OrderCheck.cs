// Compile with the application sources and -target:exe -main:OrderCheck.
// Test the actual .opu serializer using local source fixtures. The document
// reader is replaced with known metadata so no Windows worker is needed.
using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Globalization;
using System.Collections.Generic;

internal static class OrderCheck
{
    static string folder;
    static readonly Action NoCancel=()=>{};
    static readonly Action<string,int,int> Report=(file,i,n)=>{};
    static void Check(bool condition,string why)
    {
        if(!condition)throw new Exception(why);
    }
    static void Reject<T>(Action action,string why) where T:Exception
    {
        try{action();}catch(T){return;}
        throw new Exception(why);
    }
    static string Fixture(string name,string contents)
    {
        string path=Path.Combine(folder,name);
        File.WriteAllText(path,contents);
        return path;
    }
    static Input Document(string path,int member=-1)
    {
        return new Input{Origin=path,FilePath=member<0?path:Path.Combine(folder,"imports-test",member.ToString(),"фото.pdf"),
            Type="PDF",Detail="210 × 297 мм",TotalPages=4,Pages=new[]{0,1,2,3}};
    }
    static Job Start(bool wide,params Input[] files)
    {
        var job=new Job{Wide=wide,Roll=wide,Merge=false};
        job.Register(files);
        job.Files.AddRange(files);
        job.Select(0);
        return job;
    }
    static void Save(string path,Job job,Action cancel=null)
    {
        WorkspaceOrder.Save(path,job,job.PressMemory,job.MixedMemory,cancel??NoCancel,Report);
    }
    static void Wide()
    {
        var source=Fixture("Баннер № 1.pdf","source bytes stay private");
        var a=Document(source).WithPages(new[]{0,3}).Rotated(1,270);
        var b=Document(source).WithPages(new[]{1,2}).Rotated(0,90);
        var j=Start(true,a,b);
        j.Setup["rollW"]=1820;j.Setup["rollL"]=17.5m;j.Setup["rollR"]=22.5m;
        j.Setup["rollQty"]=3;j.Setup["hemL"]=150;j.Setup["tiles"]=1;j.Setup["tileCols"]=3;
        j.Setup.Positions["seamX"]="0.33:0.64";
        j.Cut=true;j.Setup["eyes"]=1;j.Paper=-1;j.CustomWidth=473.25m;j.CustomHeight=280.34m;
        j.Commit("all");
        j.Select(1,1);
        j.Setup["rollQty"]=8;j.Setup["tiles"]=1;j.Setup["axis"]=2;
        j.Setup.Positions["seamY"]="0.5125";
        j.Commit("all");
        j.Selection.Add(a.Id);
        j.Setup.Positions["g"+a.Id+"_3_12"]="49.5:61.75";
        j.Setup.Positions["p"+b.Id+"_2_6"]="310.125:1550.3";
        string path=Path.Combine(folder,"раскладка.opu");
        Save(path,j);
        string bytes=Encoding.UTF8.GetString(File.ReadAllBytes(path));
        Check(!bytes.Contains(folder) && !bytes.Contains("source bytes stay private"),"Embedded private paths/data");
        Reject<InvalidDataException>(()=>WorkspaceOrder.Read(path,false),"Wrong mode accepted");
        var order=WorkspaceOrder.Read(path,true);
        Check(order.Sources.Count==1,"Duplicate source imported twice");
        var changes=new List<string>();
        var loaded=order.Restore(new[]{source},p=>new List<Input>{Document(p)},changes,NoCancel,Report);
        var first=loaded.Files[0];var second=loaded.Files[1];
        Check(changes.Count==0 && loaded.Wide && loaded.Roll && !loaded.Merge,"Changed roll workspace");
        Check(loaded.Current==second && loaded.Page==1 && loaded.Selection.SetEquals(new[]{first.Id,second.Id}),"Selection lost");
        Check(first.Id!=second.Id && first.Pages.SequenceEqual(new[]{0,3}) && second.Pages.SequenceEqual(new[]{1,2}),"Pages lost");
        Check(first.Rotation(3)==270 && second.Rotation(1)==90 && first.Rotation(1)==0,"Rotations crossed files");
        Check(loaded.Usable==1780 && loaded.RollQuantity(first)==3 && loaded.RollQuantity(second)==8,"Copies or margins lost");
        Check(loaded.Setup.Positions["p"+second.Id+"_2_6"]=="310.125:1550.3","Roll position lost");
        Check(loaded.Setup.Positions["seamY"]=="0.5125" && !loaded.Setup.Positions.ContainsKey("seamX"),"Wrong seams in second item");
        loaded.Select(0,1);
        Check(loaded.Setup.Positions["seamX"]=="0.33:0.64" && !loaded.Setup.Positions.ContainsKey("seamY"),"Seams crossed files");
        Check(loaded.Cut && loaded.Setup.On("eyes") && loaded.Setup["hemL"]==150 && loaded.Width==473.25m && loaded.Height==280.34m,"Print settings lost");
        Check(loaded.Sources()[0].Contains("g"+first.Id+"_3_12=49.5:61.75"),"Eyelet missing on export");
        var original=File.ReadAllBytes(path);
        Reject<OperationCanceledException>(()=>Save(path,j,()=>{
            if(Directory.GetFiles(folder,"*.tmp").Length>0)throw new OperationCanceledException();
        }),"Cancel before replace ignored");
        Check(File.ReadAllBytes(path).SequenceEqual(original) && Directory.GetFiles(folder,"*.tmp").Length==0,"Cancellation damaged order");
        Reject<InvalidDataException>(()=>Save(source,j),"Overwrote source file");
        Save(path,loaded);
        Check(WorkspaceOrder.Read(path,true).Sources.Count==1,"Re-saving order failed");
        original[14]^=1;File.WriteAllBytes(path,original);
        Reject<InvalidDataException>(()=>WorkspaceOrder.Read(path,true),"Damaged order accepted");
        Console.WriteLine("Roll settings, page rotations, seams, eyelets, selection, cancel and integrity OK");
    }
    static void Digital()
    {
        var source=Fixture("Листовки.pdf","original");
        var job=Start(false,Document(source));
        job.PressMemory[0]["backX"]=-1.25m;job.PressMemory[1]["sheet"]=2;
        job.MixedMemory["margin"]=4.25m;
        var prefix=job.Current.Id+":";
        job.MixedMemory[prefix+"qty"]=56;job.MixedMemory[prefix+"fit"]=3;
        job.MixedMemory[prefix+"w"]=91.5m;job.MixedMemory[prefix+"h"]=63.4m;
        job.MixedMemory[prefix+"color"]=2;
        var path=Path.Combine(folder,"Лист.opu");
        Save(path,job);
        var order=WorkspaceOrder.Read(path,false);
        var newSource=Fixture("Переименован.pdf","changed");
        var changes=new List<string>();
        Func<string,List<Input>> import=p=>new List<Input>{Document(p)};
        var result=order.Restore(new[]{newSource},import,changes,NoCancel,Report);
        string restored=result.Current.Id+":";
        Check(changes.Count==1 && result.Current.Origin==newSource,"Changed source not reported");
        Check(result.PressMemory[0]["backX"]==-1.25m && result.PressMemory[1]["sheet"]==2,"Duplex/book choices lost");
        Check(result.MixedMemory[restored+"qty"]==56 && result.MixedMemory[restored+"w"]==91.5m &&
              result.MixedMemory[restored+"fit"]==3 && result.MixedMemory["margin"]==4.25m,"Mixed layout changed");
        result.PressMemory[0]["backX"]=11;
        var repeat=order.Restore(new[]{source},import,changes,NoCancel,Report);
        Check(repeat.PressMemory[0]["backX"]==-1.25m,"Two restored workspaces share editable settings");
        var secondSource=Fixture("Лицо.pdf","other document");
        Save(path,Start(false,Document(source),Document(secondSource)));
        var pair=WorkspaceOrder.Read(path,false);
        Check(pair.MatchSources(new[]{secondSource,newSource}).SequenceEqual(new[]{newSource,secondSource}),"Renamed file required a second selection");
        Check(pair.MatchSources(new[]{secondSource}).SequenceEqual(new[]{null,secondSource}),"Missing source silently assigned");
        Check(pair.MatchSources(new[]{newSource,"other.pdf"}).All(s=>s==null),"Guessed ambiguous names");
        Reject<InvalidDataException>(()=>order.Restore(new[]{source},p=>{
            var brief=Document(p);brief.TotalPages=3;return new List<Input>{brief};
        },changes,NoCancel,Report),"Restored non-existent page");
        Reject<OperationCanceledException>(()=>order.Restore(new[]{source},import,changes,()=>{throw new OperationCanceledException();},Report),"Restore ignored cancellation");
        Console.WriteLine("Digital settings, renamed/changed sources, missing pages and restore cancellation OK");
    }
    static void Archive()
    {
        var path=Path.Combine(folder,"архив.opu");
        var zip=Fixture("Заказ.zip","archive mock");
        Save(path,Start(false,Document(zip,3),Document(zip,7)));
        var order=WorkspaceOrder.Read(path,false);
        var changes=new List<string>();
        var restored=order.Restore(new[]{zip},p=>new List<Input>{Document(p,7),Document(p,3)},changes,NoCancel,Report);
        Check(restored.Files[0].FilePath==Document(zip,3).FilePath && restored.Files[1].FilePath==Document(zip,7).FilePath,"Archive slot mapping failed");
        File.AppendAllText(zip,"removed one member");
        Reject<InvalidDataException>(()=>order.Restore(new[]{zip},p=>new List<Input>{Document(p,3)},changes,NoCancel,Report),
            "Missing duplicate archive member silently substituted");
        Save(path,Start(false,Document(zip,3),Document(zip,3)));
        var repeated=WorkspaceOrder.Read(path,false).Restore(new[]{zip},p=>new List<Input>{Document(p,7)},changes,NoCancel,Report);
        Check(repeated.Files.Count==2 && repeated.Files[0].FilePath==repeated.Files[1].FilePath,"Deliberate duplicate lost");
        Console.WriteLine("Duplicate archive member names and missing member detection OK");
    }
    public static void Main()
    {
        System.Threading.Thread.CurrentThread.CurrentCulture=new CultureInfo("ru-RU");
        folder=Directory.CreateDirectory(Path.Combine(Path.GetTempPath(),"opu-order-"+Guid.NewGuid().ToString("N"))).FullName;
        try{Wide();Digital();Archive();}
        finally{Directory.Delete(folder,true);}
    }
}
