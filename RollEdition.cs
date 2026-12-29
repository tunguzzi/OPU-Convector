using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Linq;
using System.Windows.Forms;

internal sealed partial class WorkspaceView
{
    internal static void DarkenMargins(Graphics graphics,float x,float y,float scale,float length,PrintSetup setup)
    {
        float left=scale*(float)setup["rollL"], right=scale*(float)setup["rollR"];
        float w=scale*(float)setup["rollW"],h=scale*length;
        if(left+right<=0 || left+right>=w || h<=0)return;
        using(var hatch=new HatchBrush(HatchStyle.ForwardDiagonal,Color.FromArgb(154,31,26,30),Color.FromArgb(72,29,25,30)))
        using(var edge=new Pen(Color.FromArgb(230,232,69,75),1.35f))
        {
            if(left>0)
            {
                graphics.FillRectangle(hatch,x,y,left,h);
                graphics.DrawLine(edge,x+left,y,x+left,y+h);
            }
            if(right>0)
            {
                graphics.FillRectangle(hatch,x+w-right,y,right,h);
                graphics.DrawLine(edge,x+w-right,y,x+w-right,y+h);
            }
        }
    }

    private void QuantityBadge(int index,Input f,int y,int bg)
    {
        string action="qty"+index;
        Area(action,214,y-25,74,51);
        float hover=Light(action);
        Box(218,y-16,65,32,Blend(bg,Primary,hover*.8f),7,Blend(0x70696b,Accent,hover));
        Label("× "+State.RollQuantity(f),217,y,66,14,White,true,true);
    }
    private void RollProblem(RectangleF r,float x)
    {
        float left=x+(float)State.Setup["rollL"]*PixelsPerMM;
        float right=left+(float)State.Usable*PixelsPerMM;
        if(r.Left>=left-.01f && r.Right<=right+.01f)return;
        using(var b=new SolidBrush(Color.FromArgb(162,244,45,63)))
        using(var edge=new Pen(Ink(0xff3044),2))
        {
            if(r.Left<left)g.FillRectangle(b,r.Left,r.Top,Math.Min(r.Width,left-r.Left),r.Height);
            if(r.Right>right)g.FillRectangle(b,Math.Max(right,r.Left),r.Top,Math.Min(r.Width,r.Right-right),r.Height);
            g.DrawRectangle(edge,r.X,r.Y,r.Width,r.Height);
        }
    }
}

internal sealed class RollQuantityDialog:PrintDialog
{
    internal NumericUpDown Count;
    internal RollQuantityDialog(Job state,int primary):base("Копии на рулоне",505,262,primary)
    {
        Caption("Копии на рулоне",22,13,456,true);
        Caption(state.Selection.Count>1?"Выбрано файлов   ·   "+state.Selection.Count:state.Current.Name,22,47,456);
        Caption("Каждой выбранной страницы",22,88,280);
        Count=new NumericUpDown { Left=325,Top=88,Width=155,Minimum=1,Maximum=5000,Value=state.Setup["rollQty"],
            BackColor=WorkspaceView.Ink(WorkspaceView.Raised),ForeColor=Color.White };
        Controls.Add(Count);
        var summary=Caption("",22,135,463);
        Action update=()=>{
            int total=state.Files.Sum(f=>f.Pages.Length*(state.Selection.Contains(f.Id)?(int)Count.Value:state.RollQuantity(f)));
            summary.Text=total>10000?"Больше 10 000 макетов. Уменьшите число копий.":"Макетов на рулоне   ·   "+total;
            ((Button)AcceptButton).Enabled=total<=10000;
        };
        Caption("Копии можно перемещать по отдельности.",22,161,460);
        CancelButton=ActionButton("Отмена",22,202,157,DialogResult.Cancel);
        AcceptButton=ActionButton("Применить",288,202,193,DialogResult.OK);
        Count.ValueChanged+=(s,e)=>update();
        Shown+=(s,e)=>{Count.Focus();Count.Select(0,Count.Text.Length);};
        update();
    }
}

internal sealed partial class MainWindow
{
    private void SetRollQuantity(int index)
    {
        if(!State.Roll || index<0 || index>=State.Files.Count)return;
        if(!State.Selection.Contains(State.Files[index].Id)) State.Select(index);
        using(var dialog=new RollQuantityDialog(State,ui.Primary))
        {
            if(dialog.ShowDialog(this)!=DialogResult.OK) {Invalidate();return;}
            Remember();
            State.Setup["rollQty"]=dialog.Count.Value;
            State.Commit("rollQty");
            foreach(var id in State.Selection)
            {
                string prefix="p"+id+"_";
                foreach(var k in State.Setup.Positions.Keys.Where(k=>k.StartsWith(prefix,StringComparison.Ordinal)).ToArray())
                {
                    var fields=k.Split('_');
                    int n;
                    if(fields.Length>2 && int.TryParse(fields[2],out n) && n>=dialog.Count.Value)State.Setup.Positions.Remove(k);
                }
            }
            ui.SelectedObject="p"+State.Current.Id+"_"+State.Current.Pages[State.Page];
            RefreshPreview();
        }
    }
}
