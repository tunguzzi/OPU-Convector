using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Globalization;
using System.Linq;
using System.Windows.Forms;

internal sealed partial class SetupDialog
{
    // One edge array per axis, including zero and the exact physical extent.
    // The preview bitmap stays fixed. Dragging touches just these guides and
    // the visible rows of the parts list, never the source image.
    private double[] xEdges, yEdges, pendingEdges;
    private ComboBox seamChoice;
    private TextBox seamInput;
    private Button seamReset;
    private Label seamOrigin, seamHelp, tooWide;
    private ListBox partSizes;
    private bool writingSeam, seamDragging;
    private bool badSpacing;
    private double grabOffset;
    private int seamIndex, hoveredSeam=-1;
    private static readonly Color SeamWarning=Color.FromArgb(255,154,149);
    private static readonly Color OverlapInk=Color.FromArgb(255,200,86);
    private const double Epsilon=1e-8;
    private const double MarginTolerance=.001;

    private int DivisionWidth()
    {
        return Math.Max(928, Math.Min(1084,Screen.FromPoint(Cursor.Position).WorkingArea.Width-36));
    }
    private double WorkingWidth {get{return (double)sample.Usable;}}
    private double JoinWidth {get{return (double)Result["overlap"];}}
    private int XJoins {get{return xEdges==null?0:xEdges.Length-2;}}
    private int YJoins {get{return yEdges==null?0:yEdges.Length-2;}}
    private bool HasManual {get{return Result.Positions.ContainsKey("seamX") || Result.Positions.ContainsKey("seamY");}}
    private double[] SelectedAxis {get{return seamIndex<XJoins?xEdges:yEdges;}}
    private int EdgeIndex {get{return seamIndex<XJoins?seamIndex+1:seamIndex-XJoins+1;}}

    private void AddSeamControls()
    {
        Caption("Стык",22,top,160);
        seamOrigin=Caption("От левого края, мм",205,top,175);
        seamChoice=new ComboBox {Left=22,Top=top+31,Width=170,DropDownStyle=ComboBoxStyle.DropDownList,
            FlatStyle=FlatStyle.Flat,BackColor=WorkspaceView.Ink(WorkspaceView.Raised),ForeColor=Color.White};
        seamInput=new TextBox {Left=205,Top=top+31,Width=167,MaxLength=16,
            BackColor=WorkspaceView.Ink(WorkspaceView.Raised),ForeColor=Color.White};
        Controls.Add(seamChoice);
        Controls.Add(seamInput);
        seamReset=ActionButton("Сбросить стыки",386,top+24,182,DialogResult.None);
        seamHelp=Caption("",22,top+62,548);
        seamChoice.SelectedIndexChanged+=(s,e)=>{
            if(writingSeam || seamChoice.SelectedIndex<0) return;
            seamIndex=seamChoice.SelectedIndex;
            SelectSeam();
        };
        seamInput.Enter+=(s,e)=>seamInput.SelectAll();
        seamInput.TextChanged+=(s,e)=>{
            if(writingSeam || !seamInput.Enabled)return;
            double v;
            bool valid=double.TryParse(seamInput.Text.Trim().Replace(',','.'),NumberStyles.AllowDecimalPoint,
                CultureInfo.InvariantCulture,out v) && v>=MinimumJoin && v<=MaximumJoin && v==Math.Round(v,2);
            if(valid)MoveSeam(v,false);
            else ShowJoinRange(false);
        };
        seamInput.KeyDown+=(s,e)=>{
            if(e.KeyCode!=Keys.Up && e.KeyCode!=Keys.Down)return;
            double delta=(e.Shift ? 10 : e.Control ? .1 : 1)*(e.KeyCode==Keys.Up?1:-1);
            MoveSeam(SelectedAxis[EdgeIndex]+delta,true);
            e.SuppressKeyPress=true;
        };
        seamReset.Click+=(s,e)=>Changed("resetSeams");
        top+=95;
    }

    private void AddSeamPreview()
    {
        int width=DivisionWidth()-614;
        proof.Width=width;proof.Height=308;
        proof.MouseDown+=(s,e)=>{if(revealTimer.Enabled)EndReveal();};
        proof.MouseDown+=StartSeamDrag;
        proof.MouseMove+=MoveSeamDrag;
        proof.MouseUp+=(s,e)=>{if(e.Button==MouseButtons.Left)proof.Capture=false;};
        proof.MouseCaptureChanged+=(s,e)=>{if(!proof.Capture){seamDragging=false;CommitSeam();}};
        FormClosing+=(s,e)=>CommitSeam();
        proof.MouseLeave+=(s,e)=>{if(!seamDragging){hoveredSeam=-1;proof.Invalidate();}};
        var working=Caption("Рабочая ширина "+WorkingWidth.ToString("0.##")+" мм",726,21,width-134);
        working.TextAlign=ContentAlignment.MiddleRight;
        if(width<385)working.Text="Доступно "+WorkingWidth.ToString("0.##")+" мм";
        size.SetBounds(592,383,width-159,27);
        tooWide=Caption("",592+width-159,378,159);
        tooWide.ForeColor=SeamWarning;
        tooWide.TextAlign=ContentAlignment.MiddleRight;
        partsList=new TextBox { Left=592,Top=414,Width=width,Height=top-372,
            ReadOnly=true,Multiline=true,WordWrap=true,ScrollBars=ScrollBars.None,
            BackColor=BackColor,BorderStyle=BorderStyle.None,ForeColor=Color.White,TabStop=false };
        Controls.Add(partsList);
        partSizes=new ListBox {Left=592,Top=411,Width=width,Height=top-368,Visible=false,
            BackColor=WorkspaceView.Ink(WorkspaceView.Low),BorderStyle=BorderStyle.None,TabStop=false,
            DrawMode=DrawMode.OwnerDrawFixed,ItemHeight=26,IntegralHeight=false,SelectionMode=SelectionMode.None};
        partSizes.DrawItem+=PaintSize;
        Controls.Add(partSizes);
    }

    private bool UpdateSeamOverlay(string key)
    {
        // Neither the output mode nor the extra strip changes the base grid.
        if(key=="separate")
        {
            Result[key]=read[key]();
            return true;
        }
        if(key!="overlap" || xEdges==null)return false;
        Result[key]=read[key]();
        UpdateWidths();
        if(seamIndex>=0)SelectSeam();
        return true;
    }

    private void PrepareSeams(string key)
    {
        // Reset only the affected axis. Changing overlap keeps the chosen joins.
        CommitSeam();
        if(key=="byCount" || key=="resetSeams")Result.Forget("seam");
        if(key=="tileW" || key=="tileCols" || (key=="axis" && lists["axis"].SelectedIndex==2))Result.Positions.Remove("seamX");
        if(key=="tileH" || key=="tileRows" || (key=="axis" && lists["axis"].SelectedIndex==1))Result.Positions.Remove("seamY");
        if(partsList==null)return;
        xEdges=yEdges=null;badSpacing=false;
        seamDragging=false;hoveredSeam=-1;
        seamChoice.Enabled=seamInput.Enabled=false;
        seamChoice.Items.Clear();
        seamInput.Clear();
        seamReset.Enabled=HasManual;
        seamHelp.Text="";
        proof.Cursor=Cursors.Default;
        partSizes.Visible=false;
        partsList.Visible=true;
        tooWide.Text="";
        tooWide.Visible=false;
        size.Width=proof.Width;
    }

    private void ShowSeams(string[] rows)
    {
        // The worker is authoritative for the nominal partition, DPI tolerance
        // and saved seam positions. Keep its doubles for all physical dimensions.
        int cols=0;
        var xs=new double[rows.Length+1];
        var ys=new double[rows.Length+1];
        int rowCount=0;
        foreach(var row in rows)
        {
            var fields=row.Split(',');
            var x=double.Parse(fields[1],CultureInfo.InvariantCulture);
            var y=double.Parse(fields[2],CultureInfo.InvariantCulture);
            if(y==0)xs[cols++]=x;
            if(x==0)ys[rowCount++]=y;
        }
        xs[cols]=double.Parse(exactW,CultureInfo.InvariantCulture);
        ys[rowCount]=double.Parse(exactH,CultureInfo.InvariantCulture);
        xEdges=xs.Take(cols+1).ToArray();
        yEdges=ys.Take(rowCount+1).ToArray();
        writingSeam=true;
        seamChoice.BeginUpdate();
        for(int i=1;i<=XJoins;i++)seamChoice.Items.Add("По ширине   "+i);
        for(int i=1;i<=YJoins;i++)seamChoice.Items.Add("По высоте   "+i);
        seamChoice.EndUpdate();
        seamChoice.Enabled=XJoins+YJoins>0;
        seamChoice.SelectedIndex=seamIndex=Math.Min(Math.Max(seamIndex,0),XJoins+YJoins-1);
        writingSeam=false;
        partsList.Visible=false;
        partSizes.BeginUpdate();
        partSizes.Items.Clear();
        for(int i=0;i<rows.Length;i++)partSizes.Items.Add(i+1);
        partSizes.EndUpdate();
        partSizes.Visible=true;
        size.Text=proof.Width<390?"Частей   ·   "+rows.Length:"Готовые части   ·   "+rows.Length+" шт.";
        UpdateWidths();
        if(seamIndex>=0)
        {
            SelectSeam();
            if(JoinWidth>0)RevealMarks();
        }
        else
        {
            ((Button)AcceptButton).Enabled=true;
            seamHelp.Text="Для перемещения стыка нужны хотя бы две части.";
        }
        proof.Invalidate();
    }

    private double MinimumJoin {get{
        return Math.Ceiling((SelectedAxis[EdgeIndex-1]+Math.Max(JoinWidth,.01)-Epsilon)*100)/100;
    }}
    private double MaximumJoin {get{
        return Math.Floor((SelectedAxis[EdgeIndex+1]-Math.Max(JoinWidth,.01)+Epsilon)*100)/100;
    }}
    private void SelectSeam()
    {
        seamOrigin.Text=seamIndex<XJoins?"От левого края, мм":"От верхнего края, мм";
        seamInput.Enabled=MinimumJoin<=MaximumJoin;
        WriteSeamValue();
        ShowJoinRange(true);
        proof.Invalidate();
    }
    private void WriteSeamValue()
    {
        writingSeam=true;
        seamInput.Text=SelectedAxis[EdgeIndex].ToString("0.00");
        writingSeam=false;
    }
    private void ShowJoinRange(bool valid)
    {
        ((Button)AcceptButton).Enabled=valid && !badSpacing;
        seamInput.ForeColor=valid?Color.White:SeamWarning;
        seamHelp.ForeColor=valid && !badSpacing?WorkspaceView.Ink(WorkspaceView.Quiet):SeamWarning;
        seamHelp.Text=!valid?string.Format("Введите от {0:0.##} до {1:0.##} мм с точностью до 0,01 мм.",MinimumJoin,MaximumJoin):
            badSpacing?"Нахлёст шире части. Сдвиньте стык или уменьшите нахлёст.":
            MinimumJoin>MaximumJoin?"Стык зажат соседними частями. Уменьшите нахлёст.":
            string.Format("От {0:0.##} до {1:0.##} мм   ·   ↑ ↓  шаг 1 мм",MinimumJoin,MaximumJoin);
    }
    private void CommitSeam()
    {
        // Even with thousands of pieces, encode once per drag instead of
        // rebuilding the full positions string on every pointer movement.
        if(pendingEdges==null)return;
        var edges=pendingEdges;
        pendingEdges=null;
        double extent=edges[edges.Length-1];
        string id=edges==xEdges?"seamX":"seamY";
        Result.Positions[id]=string.Join(":",edges.Skip(1).Take(edges.Length-2)
            .Select(p=>(p/extent).ToString("R",CultureInfo.InvariantCulture)));
    }
    private void MoveSeam(double value,bool show)
    {
        if(!seamInput.Enabled)return;
        var edges=SelectedAxis;
        value=Math.Min(MaximumJoin,Math.Max(MinimumJoin,Math.Round(value,2,MidpointRounding.AwayFromZero)));
        if(edges[EdgeIndex]!=value)
        {
            double old=edges[EdgeIndex];
            edges[EdgeIndex]=value;
            pendingEdges=edges;
            if(!seamDragging)CommitSeam();
            seamReset.Enabled=true;
            UpdateWidths();
            var f=SeamFrame();
            bool vertical=edges==xEdges;
            double scale=vertical?f.Width/paperW:f.Height/paperH;
            int begin=(int)Math.Floor(Math.Min(old,value)*scale)-13;
            int end=(int)Math.Ceiling((Math.Max(old,value)+JoinWidth)*scale)+13;
            proof.Invalidate(vertical?new Rectangle((int)f.X+begin,0,end-begin,proof.Height):
                new Rectangle(0,(int)f.Y+begin,proof.Width,end-begin));
        }
        if(show)WriteSeamValue();
        ShowJoinRange(true);
    }

    private double PartWidth(int i) {return xEdges[i+1]-xEdges[i]+(i<XJoins?JoinWidth:0);}
    private double PartHeight(int j) {return yEdges[j+1]-yEdges[j]+(j<YJoins?JoinWidth:0);}
    private void UpdateWidths()
    {
        int count=0;
        badSpacing=false;
        for(int i=0;i<=XJoins;i++)
        {
            if(PartWidth(i)>WorkingWidth+MarginTolerance)count+=YJoins+1;
            if(XJoins>0 && xEdges[i+1]-xEdges[i]+Epsilon<JoinWidth)badSpacing=true;
        }
        for(int i=0;i<=YJoins;i++)
            if(YJoins>0 && yEdges[i+1]-yEdges[i]+Epsilon<JoinWidth)badSpacing=true;
        tooWide.Text="Шире поля   ·   "+count;
        tooWide.Visible=count>0;
        size.Width=proof.Width-(count>0?159:0);
        partSizes.Invalidate();
    }
    private void PaintSize(object sender,DrawItemEventArgs e)
    {
        if(xEdges==null || e.Index<0 || e.Index>=(XJoins+1)*(YJoins+1))return;
        int col=e.Index%(XJoins+1),row=e.Index/(XJoins+1);
        double width=PartWidth(col),height=PartHeight(row);
        bool over=width>WorkingWidth+MarginTolerance;
        var r=e.Bounds;
        using(var fill=new SolidBrush(over?Color.FromArgb(79,45,46):partSizes.BackColor))
            e.Graphics.FillRectangle(fill,r);
        var flags=TextFormatFlags.NoPadding|TextFormatFlags.VerticalCenter|TextFormatFlags.SingleLine|TextFormatFlags.EndEllipsis;
        TextRenderer.DrawText(e.Graphics,(e.Index+1).ToString(),Font,new Rectangle(7,r.Top,41,r.Height),
            over?SeamWarning:WorkspaceView.Ink(WorkspaceView.Dim),flags);
        TextRenderer.DrawText(e.Graphics,string.Format("{0:0.##} × {1:0.##} мм",width,height),Font,
            new Rectangle(47,r.Top,r.Width-(over?134:55),r.Height),over?SeamWarning:Color.White,flags);
        if(over)TextRenderer.DrawText(e.Graphics,"+"+Math.Ceiling((width-WorkingWidth-Epsilon)*100)/100+" мм",Font,
            new Rectangle(r.Right-95,r.Top,89,r.Height),SeamWarning,flags|TextFormatFlags.Right);
    }
    private RectangleF SeamFrame()
    {
        float s=Math.Min(proof.Width/paperW,proof.Height/paperH);
        return new RectangleF((proof.Width-paperW*s)/2,(proof.Height-paperH*s)/2,paperW*s,paperH*s);
    }
    private int HitSeam(Point pt)
    {
        if(xEdges==null)return -1;
        var frame=SeamFrame();
        if(!frame.Contains(pt))return -1;
        double distance=9;
        int hit=-1;
        for(int i=0;i<XJoins+YJoins;i++)
        {
            double d=i<XJoins?Math.Abs(pt.X-frame.Left-xEdges[i+1]*frame.Width/paperW):
                Math.Abs(pt.Y-frame.Top-yEdges[i-XJoins+1]*frame.Height/paperH);
            if(d<distance){distance=d;hit=i;}
        }
        return hit;
    }
    private double MouseMM(Point pt)
    {
        var f=SeamFrame();
        return seamIndex<XJoins?(pt.X-f.X)*paperW/f.Width:(pt.Y-f.Y)*paperH/f.Height;
    }
    private void StartSeamDrag(object sender,MouseEventArgs e)
    {
        if(e.Button!=MouseButtons.Left)return;
        int hit=HitSeam(e.Location);
        if(hit<0)return;
        if(seamChoice.SelectedIndex==hit)SelectSeam();
        else seamChoice.SelectedIndex=hit;
        if(!seamInput.Enabled)return;
        grabOffset=SelectedAxis[EdgeIndex]-MouseMM(e.Location);
        seamDragging=proof.Capture=true;
    }
    private void MoveSeamDrag(object sender,MouseEventArgs e)
    {
        if(seamDragging)
        {
            MoveSeam(MouseMM(e.Location)+grabOffset,true);
            return;
        }
        int hit=HitSeam(e.Location);
        if(hit==hoveredSeam)return;
        hoveredSeam=hit;
        proof.Cursor=hit<0?Cursors.Default:hit<XJoins?Cursors.SizeWE:Cursors.SizeNS;
        proof.Invalidate();
    }
    private void DrawSeams(Graphics g)
    {
        if(xEdges==null)return;
        var f=SeamFrame();
        var state=g.Save();
        g.SetClip(f,CombineMode.Intersect);
        g.SmoothingMode=SmoothingMode.AntiAlias;
        using(var stripe=new SolidBrush(Color.FromArgb((int)(38+110*reveal),OverlapInk)))
        using(var shadow=new Pen(Color.FromArgb(170,0,0,0),3.6f))
        using(var edge=new Pen(Color.White,1.5f))
        using(var handle=new SolidBrush(Color.White))
        using(var ink=new Pen(Color.White,1.4f))
        {
            for(int i=0;i<XJoins+YJoins;i++)
            {
                bool vertical=i<XJoins;
                double mm=vertical?xEdges[i+1]:yEdges[i-XJoins+1];
                float scale=vertical?f.Width/paperW:f.Height/paperH;
                float pos=(vertical?f.X:f.Y)+(float)mm*scale;
                float width=Math.Max(2,(float)JoinWidth*scale);
                var a=vertical?new PointF(pos,f.Top):new PointF(f.Left,pos);
                var b=vertical?new PointF(pos,f.Bottom):new PointF(f.Right,pos);
                if(JoinWidth>0)g.FillRectangle(stripe,a.X,a.Y,vertical?width:f.Width,vertical?f.Height:width);
                bool highlight=i==seamIndex || i==hoveredSeam;
                g.DrawLine(shadow,a,b);
                edge.Color=highlight?Color.White:Color.FromArgb(185,Color.White);
                edge.DashStyle=highlight?DashStyle.Solid:DashStyle.Dash;
                g.DrawLine(edge,a,b);
                if(!highlight && (vertical?f.Width/(XJoins+1):f.Height/(YJoins+1))<25)continue;
                float cx=vertical?pos:f.Left+f.Width*.22f;
                float cy=vertical?f.Top+f.Height*.22f:pos;
                handle.Color=highlight?WorkspaceView.Ink(Primary):Color.FromArgb(170,41,38,43);
                g.FillEllipse(handle,cx-9,cy-9,18,18);
                g.DrawEllipse(ink,cx-9,cy-9,18,18);
                for(int sign=-1;sign<=1;sign+=2)
                {
                    if(vertical)g.DrawLines(ink,new[]{new PointF(cx+sign*2,cy-3),new PointF(cx+sign*5,cy),new PointF(cx+sign*2,cy+3)});
                    else g.DrawLines(ink,new[]{new PointF(cx-3,cy+sign*2),new PointF(cx,cy+sign*5),new PointF(cx+3,cy+sign*2)});
                }
            }
        }
        g.Restore(state);
    }
}
