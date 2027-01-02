using System.Linq;
using System.Collections.Generic;
using System;
using System.Drawing;
using System.Windows.Forms;

internal sealed class Choices : Form
{
    internal int Index = -1;
    private readonly string[] labels;
    private readonly int active, columns, cellWidth, cellHeight;
    private int focus,prior=-1,highlightAt;
    private readonly Timer highlight=new Timer{Interval=16};
    private readonly bool motion=WorkspaceView.MotionAllowed();
    private readonly float scale;

    private readonly int primary, accent;
    internal Choices(string[] items, int current, int width, float zoom, int cols, int primary, int accent)
    {
        this.primary = primary;
        this.accent = accent;
        scale = Math.Max(.78f,zoom);
        labels = items;
        active = current;
        focus = current;
        columns = cols;
        cellWidth = (int)(width*scale);
        cellHeight = Math.Max(25,(int)((cols==1 ? 41 : 35)*scale));
        FormBorderStyle = FormBorderStyle.None;
        ShowInTaskbar = false;
        StartPosition = FormStartPosition.Manual;
        ClientSize = new Size(cellWidth*cols+4, cellHeight*((items.Length+cols-1)/cols)+4);
        BackColor = WorkspaceView.Ink(WorkspaceView.Panel);
        HandleCreated+=(s,e)=>DialogGlass.SetFrame(this);
        highlight.Tick+=(s,e)=>{
            if(unchecked(Environment.TickCount-highlightAt)>=110)highlight.Stop();
            Invalidate();
        };
        Disposed+=(s,e)=>highlight.Dispose();
        Cursor = Cursors.Hand;
        DoubleBuffered = true;
        Deactivate += (s,e) => Close();
        Shown += (s,e) => Capture=true;
        FormClosing += (s,e) => Capture=false;
    }
    internal int Pick(Form parent, Point anchor)
    {
        Rectangle area = Screen.FromPoint(anchor).WorkingArea;
        Location = new Point(Math.Max(area.Left,Math.Min(anchor.X,area.Right-Width)),
            anchor.Y-Height-4>=area.Top ? anchor.Y-Height-4 : Math.Min(area.Bottom-Height,anchor.Y+(int)(48*scale)));
        if(!motion){ShowDialog(parent);return Index;}
        using (var fade=new Timer { Interval=16 })
        {
            int target=Top;
            int start=Environment.TickCount;
            int offset=Top<anchor.Y?6:-6;
            Top+=offset;
            fade.Tick+=(s,e)=>{
                float u=Math.Min(1, (Environment.TickCount-start)/165f);
                if(Capture && MouseButtons!=MouseButtons.None)u=1;
                Top=target+(int)(offset*(1-u)*(1-u));
                if (u>=1) fade.Stop();
            };
            fade.Start();
            ShowDialog(parent);
        }
        return Index;
    }
    private int At(Point p)
    {
        if (p.X<2 || p.Y<2 || p.X>=Width-2 || p.Y>=Height-2) return -1;
        int n=(p.Y-2)/cellHeight*columns+(p.X-2)/cellWidth;
        return n<labels.Length ? n : -1;
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        using (var font=new Font(SystemFonts.MessageBoxFont.FontFamily,16*scale,FontStyle.Regular,GraphicsUnit.Pixel))
        using (var outline=new Pen(WorkspaceView.Ink(WorkspaceView.Edge)))
        {
            e.Graphics.DrawRectangle(outline,0,0,Width-1,Height-1);
            float progress=highlight.Enabled?Math.Min(1,unchecked(Environment.TickCount-highlightAt)/110f):1;
            for (int i=0;i<labels.Length;i++)
            {
                Rectangle bounds=new Rectangle(2+cellWidth*(i%columns),2+cellHeight*(i/columns),cellWidth,cellHeight);
                float amount=i==focus?progress:i==prior?1-progress:0;
                bounds.Inflate(-2,-1);
                if(amount>0 || i==active)
                {
                    Color fill=DialogGlass.Tint(BackColor,WorkspaceView.Ink(primary),amount*.85f);
                    Color edge=DialogGlass.Tint(fill,WorkspaceView.Ink(accent),i==active?.58f:.21f);
                    DialogGlass.Surface(e.Graphics,bounds,fill,edge,8);
                }
                bounds.Inflate(-6,0);
                TextRenderer.DrawText(e.Graphics, labels[i], font, bounds, WorkspaceView.Ink(i==active && i!=focus ? accent : WorkspaceView.Text),
                    TextFormatFlags.Left|TextFormatFlags.VerticalCenter|TextFormatFlags.SingleLine|TextFormatFlags.EndEllipsis|TextFormatFlags.NoPrefix);
            }
        }
    }
    private void Highlight(int index)
    {
        if(focus==index)return;
        prior=focus;
        focus=index;
        highlightAt=Environment.TickCount;
        if(motion)highlight.Start();
        Invalidate();
    }
    protected override void OnMouseMove(MouseEventArgs e) { Highlight(At(e.Location)); }
    protected override void OnMouseDown(MouseEventArgs e) { Index=At(e.Location); Close(); }
    protected override bool ProcessCmdKey(ref Message msg, Keys key)
    {
        int next=focus;
        switch(key)
        {
            case Keys.Escape: Close(); return true;
            case Keys.Enter: Index=focus; Close(); return true;
            case Keys.Up: next-=columns; break;
            case Keys.Down: next+=columns; break;
            case Keys.Left: next--; break;
            case Keys.Right: next++; break;
            default: return base.ProcessCmdKey(ref msg,key);
        }
        Highlight(Math.Min(Math.Max(next,0),labels.Length-1));
        return true;
    }
}

// Only visible rows are drawn, even for very long documents.
internal sealed class PageGrid : Control
{
    internal bool[] Picked;
    internal Action Changed;
    private readonly VScrollBar scroll=new VScrollBar();
    private readonly int fill;
    private const int Columns=8;
    private int CellWidth { get { return (Width-21)/Columns; } }
    private const int CellHeight = 41;
    internal PageGrid(int total,int primary)
    {
        Picked=new bool[total];
        fill=primary;
        DoubleBuffered=true;
        BackColor=WorkspaceView.Ink(WorkspaceView.Canvas);
        scroll.Dock=DockStyle.Right;
        scroll.LargeChange=4;
        scroll.Maximum=(total+Columns-1)/Columns-1;
        scroll.Visible=scroll.Maximum>=4;
        scroll.ValueChanged+=(s,e)=>Invalidate();
        Controls.Add(scroll);
        Cursor=Cursors.Hand;
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        for (int cell=0;cell<(Height/CellHeight)*Columns;cell++)
        {
            int i=cell+scroll.Value*Columns;
            if (i>=Picked.Length) break;
            var bounds=new Rectangle((cell%Columns)*CellWidth+3,(cell/Columns)*CellHeight+3,CellWidth-6,CellHeight-6);
            Color tone=WorkspaceView.Ink(Picked[i]?fill:WorkspaceView.Raised);
            DialogGlass.Surface(e.Graphics,bounds,tone,DialogGlass.Tint(tone,Color.White,.15f),9);
            TextRenderer.DrawText(e.Graphics,(i+1).ToString(),Font,bounds,
                Picked[i]?Color.White:WorkspaceView.Ink(WorkspaceView.Quiet),
                TextFormatFlags.HorizontalCenter|TextFormatFlags.VerticalCenter|TextFormatFlags.SingleLine);
        }
    }
    protected override void OnMouseDown(MouseEventArgs e)
    {
        Focus();
        if (e.Button!=MouseButtons.Left || e.X>=CellWidth*Columns || e.Y>=CellHeight*4) return;
        int i=(scroll.Value+e.Y/CellHeight)*Columns+e.X/CellWidth;
        if (i>=Picked.Length) return;
        Picked[i]=!Picked[i];
        Invalidate();
        Changed();
    }
    protected override void OnMouseWheel(MouseEventArgs e)
    {
        if (scroll.Visible)
            scroll.Value=Math.Max(0, Math.Min(scroll.Maximum-3,scroll.Value-Math.Sign(e.Delta)*2));
    }
}

internal sealed class PageDialog : PrintDialog
{
    private readonly PageGrid grid;
    private readonly TextBox ranges;
    private readonly Label summary;
    private readonly Button apply,archive,one,several;
    private bool writing;
    internal int[] Pages;
    internal bool Split, Archive;
    internal PageDialog(Input file,int color,string note):base("Страницы "+file.Type,604,482,color)
    {
        bool pdf=file.Type=="PDF";
        int gap=(4-Math.Min(4,(file.TotalPages+7)/8))*41;
        ClientSize=new Size(604,(pdf?482:392)-gap);
        AddText(file.Name,21,12,351,32,true);
        summary=AddText("",370,12,214,32,false);
        summary.TextAlign=ContentAlignment.MiddleRight;
        AddText("Страницы или диапазон, например 1, 3–5",20,47,554,26,false);
        ranges=new TextBox {Left=24,Top=80,Width=326,BackColor=WorkspaceView.Ink(WorkspaceView.Raised),
            ForeColor=Color.White,BorderStyle=BorderStyle.FixedSingle};
        ranges.MaxLength=2000000;
        Controls.Add(ranges);
        ranges.TextChanged+=(s,e)=>ReadRanges();
        Make("Все",365,74,90,36).Click+=(s,e)=>SelectAllPages(true);
        Make("Снять все",465,74,115,36).Click+=(s,e)=>SelectAllPages(false);
        grid=new PageGrid(file.TotalPages,color) {Left=20,Top=122,Width=566,Height=164-gap,Changed=WriteRanges};
        Controls.Add(grid);
        int controlsStart=Controls.Count;
        AddText("В архиве RAR",20,299-gap,170,34,true);
        one=Make("Один PDF",199,297-gap,138,39);
        several=Make("По файлу на страницу",347,297-gap,233,39);
        one.Click+=(s,e)=>Mode(false);
        several.Click+=(s,e)=>Mode(true);
        Mode(false);
        AddText(note,20,343-gap,569,29,false);
        AddText("«Применить» меняет выбор страниц без сохранения архива.",20,371-gap,569,28,false);
        if(!pdf)
        {
            for(int i=controlsStart;i<Controls.Count;i++) Controls[i].Visible=false;
            AddText("В обработку попадут только выбранные страницы TIFF.",20,286-gap,569,29,false);
        }
        int buttons=(pdf?418:328)-gap;
        var cancel=Make("Отмена",23,buttons,122,42);
        cancel.DialogResult=DialogResult.Cancel;
        CancelButton=cancel;
        apply=Make("Применить",pdf?155:419,buttons,161,42);
        apply.Click+=(s,e)=>{ DialogResult=DialogResult.OK; };
        archive=Make("Сохранить RAR",326,418-gap,254,42);
        archive.Visible=pdf;
        (pdf?archive:apply).BackColor=WorkspaceView.Ink(Primary);
        archive.Click+=(s,e)=>{ Archive=true; DialogResult=DialogResult.OK; };
        AcceptButton=apply;
        foreach (var n in file.Pages) grid.Picked[n]=true;
        WriteRanges();
    }
    private void Mode(bool split)
    {
        Split=split;
        one.BackColor=WorkspaceView.Ink(split?WorkspaceView.Raised:Primary);
        several.BackColor=WorkspaceView.Ink(split?Primary:WorkspaceView.Raised);
    }
    private Label AddText(string text,int x,int y,int w,int h,bool bold)
    {
        var label=new Label {Left=x,Top=y,Width=w,Height=h,AutoEllipsis=true,Text=text,
           UseMnemonic=false, TextAlign=ContentAlignment.MiddleLeft, ForeColor=WorkspaceView.Ink(bold?WorkspaceView.Text:WorkspaceView.Quiet)};
        if (bold) label.Font=new Font(Font,FontStyle.Bold);
        Controls.Add(label);
        return label;
    }
    private Button Make(string text,int x,int y,int w,int h)
    {
        var button=new DialogAction {Left=x,Top=y,Width=w,Height=h,FlatStyle=FlatStyle.Flat,
            BackColor=WorkspaceView.Ink(WorkspaceView.Raised), ForeColor=Color.White,Text=text,Cursor=Cursors.Hand};
        button.FlatAppearance.BorderSize=0;
        Controls.Add(button);
        return button;
    }
    private void SelectAllPages(bool value)
    {
        for (int i=0;i<grid.Picked.Length;i++) grid.Picked[i]=value;
        WriteRanges();
    }
    private void UpdateChoice(bool valid)
    {
        Pages=Enumerable.Range(0,grid.Picked.Length).Where(i=>grid.Picked[i]).ToArray();
        summary.Text=valid?"Выбрано  "+Pages.Length+" из "+grid.Picked.Length:"Проверьте диапазон";
        apply.Enabled=archive.Enabled=valid && Pages.Length>0;
        grid.Invalidate();
    }
    private void WriteRanges()
    {
        var list=new List<string>();
        for (int i=0;i<grid.Picked.Length;i++)
        {
            if (!grid.Picked[i]) continue;
            int start=i;
            while (i+1<grid.Picked.Length && grid.Picked[i+1]) i++;
            list.Add((start+1).ToString()+(i==start?"":"–"+(i+1)));
        }
        writing=true;
        ranges.Text=string.Join(", ",list);
        writing=false;
        UpdateChoice(true);
    }
    private void ReadRanges()
    {
        if (writing) return;
        var flags=new bool[grid.Picked.Length];
        string value=ranges.Text.Trim().Replace('–','-').Replace('—','-');
        if (value.Length>0)
        {
            foreach (string part in value.Split(new[]{',',';'},StringSplitOptions.None))
            {
                string[] span=part.Split(new[]{'-'},StringSplitOptions.None);
                int start,end;
                if (span.Length>2 || !int.TryParse(span[0],out start) || !int.TryParse(span[span.Length-1],out end)
                    || start<1 || end<start || end>flags.Length)
                {
                    UpdateChoice(false);
                    return;
                }
                for (int n=start-1;n<end;n++) flags[n]=true;
            }
        }
        grid.Picked=flags;
        UpdateChoice(true);
    }
}
