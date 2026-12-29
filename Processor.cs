using System;
using System.IO;
using System.IO.Compression;
using System.Diagnostics;
using System.Reflection;
using System.Text;
using System.Linq;
using System.Drawing;

internal sealed class Processor : IDisposable
{
    private readonly object gate = new object();
    private volatile Process worker;
    private volatile string directory;
    private volatile bool closed;
    private string lastError;

    internal static string Encode(string value)
    {
        return Convert.ToBase64String(Encoding.UTF8.GetBytes(value));
    }

    private static string Decode(string value)
    {
        return Encoding.UTF8.GetString(Convert.FromBase64String(value));
    }

    private void Extract()
    {
        directory = Path.Combine(Path.GetTempPath(), "OPU-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(directory);
        using (var resource = Assembly.GetExecutingAssembly().GetManifestResourceStream("runtime.gz"))
        using (var compressed = new GZipStream(resource, CompressionMode.Decompress))
        using (var reader = new BinaryReader(compressed))
        {
            int length;
            while ((length = reader.ReadInt32()) > 0)
            {
                string name = Encoding.UTF8.GetString(reader.ReadBytes(length));
                string target = Path.Combine(directory, name);
                Directory.CreateDirectory(Path.GetDirectoryName(target));
                int size = reader.ReadInt32();
                byte[] content = reader.ReadBytes(size);
                if (content.Length != size) throw new InvalidDataException("Сборка повреждена.");
                File.WriteAllBytes(target, content);
            }
        }
    }

    private void Start()
    {
        if (worker != null && !worker.HasExited) return;
        if (worker != null) worker.Dispose();
        if (directory == null)
        {
            try { Extract(); }
            catch
            {
                if(directory!=null) try{Directory.Delete(directory,true);}catch(IOException){}catch(UnauthorizedAccessException){}
                directory=null;
                throw;
            }
        }
        if(closed) throw new ObjectDisposedException("OPU");
        var config = new ProcessStartInfo {
            FileName = Path.Combine(directory, "python.exe"),
            WorkingDirectory = directory,
            Arguments = "-X utf8 -B -u engine.py",
            UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true
        };
#if UNIX_TEST
        config.FileName = "/opt/codex/runtimes/codex-primary-runtime/dependencies/python/bin/python3";
        config.Arguments = "-B -u -c \"import sys,runpy;sys.path.pop(0);runpy.run_path('engine.py',run_name='__main__')\"";
#endif
        lastError = "";
        worker = new Process { StartInfo = config };
        worker.ErrorDataReceived += (sender, args) => { if (!string.IsNullOrEmpty(args.Data)) lastError = args.Data; };
        worker.Start();
        worker.BeginErrorReadLine();
    }

    internal volatile bool Cancelled;
    internal Action<string,int,int> Progress;
    internal void Cancel()
    {
        Cancelled=true;
        if(directory!=null && Directory.Exists(directory))
            try {File.WriteAllText(Path.Combine(directory,"cancel.job"),"1");}
            catch(IOException) {} catch(UnauthorizedAccessException) {}
    }
    internal string[] Request(params string[] fields)
    {
        lock (gate)
        {
            if (closed) throw new ObjectDisposedException("OPU");
            Start();
            bool track=fields[0]=="info" || fields[0]=="export" || fields[0]=="check" || fields[0]=="estimate" || fields[0]=="archive";
            if(track)
            {
                File.Delete(Path.Combine(directory,"cancel.job"));
                if(Cancelled) throw new OperationCanceledException();
            }
            // Always send ASCII bytes to avoid an encoding preamble in the pipe.
            var request = Encoding.ASCII.GetBytes(string.Join("\t", fields) + "\n");
            var input = worker.StandardInput.BaseStream;
            input.Write(request, 0, request.Length);
            input.Flush();
            string line = worker.StandardOutput.ReadLine();
            while(line!=null && line.StartsWith("progress\t",StringComparison.Ordinal))
            {
                var parts=line.Split('\t');
                var callback=Progress;
                if(callback!=null) callback(Decode(parts[1]),int.Parse(parts[2]),int.Parse(parts[3]));
                line=worker.StandardOutput.ReadLine();
            }
            if (line == null)
                throw new IOException("Обработка прервана. " + lastError);
            string[] reply = line.Split(new[] { '\t' }, StringSplitOptions.None);
            if(reply[0]!="ok" && track && Cancelled) throw new OperationCanceledException();
            if (reply[0] != "ok") throw new InvalidDataException(Decode(reply[1]));
            return reply.Skip(1).Select(Decode).ToArray();
        }
    }

    // A cancelled batch may already have extracted earlier archives. Only
    // remove disposable subfolders inside this worker's own session directory.
    internal void DiscardImports(System.Collections.Generic.IEnumerable<Input> items)
    {
        if(directory==null) return;
        var roots=items.Where(item=>item.FilePath!=item.Origin)
            .Select(item=>Path.GetDirectoryName(Path.GetDirectoryName(item.FilePath)))
            .Distinct(StringComparer.OrdinalIgnoreCase);
        foreach(var root in roots)
        {
            if(!string.Equals(Path.GetDirectoryName(root),directory,StringComparison.OrdinalIgnoreCase)
                || !Path.GetFileName(root).StartsWith("imports-",StringComparison.Ordinal)) continue;
            try {Directory.Delete(root,true);} catch(IOException) {} catch(UnauthorizedAccessException) {}
        }
    }

    // An obsolete preview may still be decoding a very large source. Stop only
    // this independent, read-only worker before deleting its working folder.
    internal void ClosePreview()
    {
        closed=true;
        var active=worker;
        if(active!=null)
        {
            try { if(!active.HasExited) active.Kill(); }
            catch(InvalidOperationException) {}
            catch(System.ComponentModel.Win32Exception) {}
        }
        Dispose();
    }

    public void Dispose()
    {
        lock (gate)
        {
            closed = true;
            if (worker != null)
            {
                if (!worker.HasExited)
                {
                    worker.StandardInput.Close();
                    if (!worker.WaitForExit(2500)) { worker.Kill(); worker.WaitForExit(); }
                }
                worker.Dispose();
            }
            if (directory == null) return;
            for (int attempt = 0; attempt < 4; attempt++)
            {
                try { Directory.Delete(directory, true); return; }
                catch (IOException) { System.Threading.Thread.Sleep(120); }
                catch (UnauthorizedAccessException) { return; }
            }
        }
    }
}
