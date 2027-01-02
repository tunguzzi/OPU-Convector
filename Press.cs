using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Drawing;
using System.Drawing.Imaging;
using System.Windows.Forms;
using System.Globalization;
using System.Threading.Tasks;
using System.Collections.Generic;

internal sealed partial class MainWindow
{
    private readonly Dictionary<string,decimal> stackMemory=new Dictionary<string,decimal>();
    private void OpenPress(bool book,bool stack=false)
    {
        if(State.Wide || State.Current==null || ui.Busy)return;
        using(var form=new PressDialog(State,book,previewProcessor,ui.Primary,stack?stackMemory:State.PressMemory[book?1:0],stack))
        {
            if(form.ShowDialog(this)!=DialogResult.OK || form.Output==null)return;
            Save(null,false,form.Output);
        }
    }
}

internal sealed class PressDialog:PrintDialog
{
    internal Job Output;
    readonly Job job;
    readonly Processor worker;
    readonly bool book,stack;
    readonly Dictionary<string,decimal> memory;
    readonly Dictionary<string,Func<decimal>> values=new Dictionary<string,Func<decimal>>();
    readonly Timer timer=new Timer{Interval=80};
    readonly List<Input> pages=new List<Input>();
    ComboBox front,back,mode,sheet,orient,trim,view;
    NumericUpDown w,h,nx,ny,gap,bleed;
    CheckBox marks;
    Button previous,next,save;
    Label count,caption,note,line,issue;
    SheetProof proof;
    bool ready,loading,animateSheet=true;
    int revision,side,total;
    decimal Value(string key,decimal fallback){decimal n;return memory.TryGetValue(key,out n)?n:fallback;}
    ComboBox Choice(string key,string title,string[] items,int selected,int x,int y,int wide)
    {
        Caption(title,x,y,wide);
        var b=new ComboBox{Left=x,Top=y+27,Width=wide,DropDownStyle=ComboBoxStyle.DropDownList,
            FlatStyle=FlatStyle.Flat,BackColor=WorkspaceView.Ink(WorkspaceView.Raised),ForeColor=Color.White,
            DropDownWidth=Math.Max(wide,key=="front"||key=="back"?430:wide)};
        b.Items.AddRange(items);
        b.SelectedIndex=Math.Min(items.Length-1,Math.Max(0,(int)Value(key,selected)));
        Controls.Add(b);
        values[key]=()=>b.SelectedIndex;
        b.SelectedIndexChanged+=(s,e)=>UpdateProof(key);
        return b;
    }
    NumericUpDown Num(string key,string title,int x,int y,int width,decimal val,decimal min,decimal max,int places)
    {
        Caption(title,x,y,width);
        var n=new LiveNumber{Left=x,Top=y+27,Width=width,Minimum=min,Maximum=max,DecimalPlaces=places,
            BackColor=WorkspaceView.Ink(WorkspaceView.Raised),ForeColor=Color.White,Value=Math.Max(min,Math.Min(max,Value(key,val)))};
        values[key]=()=>n.Value;
        Controls.Add(n);
        n.ValueChanged+=(s,e)=>UpdateProof(key);
        n.Enter+=(s,e)=>n.Select(0,n.Text.Length);
        return n;
    }
    internal PressDialog(Job state,bool isBook,Processor processor,int color,Dictionary<string,decimal> last,bool isStack=false)
        :base(isBook?"Спуск полос для брошюры":isStack?"Печать стопками под резку":"Двусторонняя печать",1000,isBook?626:671,color)
    {
        stack=isStack;book=isBook;job=state.Copy();worker=processor;memory=last;
        var area=Screen.FromPoint(Cursor.Position).WorkingArea;
        AutoScroll=true;AutoScrollMinSize=ClientSize;
        ClientSize=new Size(Math.Min(1000,area.Width-20),Math.Min(isBook?626:671,area.Height-58));
        Caption(Text,20,13,440,true);
        count=Caption("",495,13,481,true);
        sheet=Choice("sheet","Бумага",new[]{"SRA3   ·   320 × 450","SRA4   ·   225 × 320","A3   ·   297 × 420","A4   ·   210 × 297"},book?3:0,22,55,219);
        orient=Choice("orient","Ориентация листа",new[]{"Книжная","Альбомная"},book?1:0,252,55,214);
        trim=Choice("trim",book?"Страница":"Изделие",new[]{"Свой размер","А6","А5","А4","90 × 50","85 × 55"},book?2:0,22,120,143);
        w=Num("w","Ширина, мм",175,120,140,book?148:state.Width>0?state.Width:90,1,5000,2);
        h=Num("h","Высота, мм",326,120,140,book?210:state.Height>0?state.Height:50,1,5000,2);
        Choice("fit","Размещение",new[]{"Вписать целиком","Заполнить с обрезкой","Растянуть"},0,22,185,219);
        Choice("color","Цвет",Job.Colors,state.Color,252,185,214);
        if(book)
        {
            Caption("Компенсация у сгиба",22,259,440,true);
            Num("caliper","Толщина листа, мм",22,298,183,0,0,2,3).Increment=.01m;
            Caption("0 — без компенсации",221,324,245);
            Caption("Внутренние страницы сдвигаются к сгибу.",22,363,444);
            Caption("Обрез — красный, сгиб — фиолетовый.",22,392,444);
            Caption("Пустые страницы добавятся в конце книги.",22,421,444);
            Caption("Печатайте развороты в масштабе 100%.",22,450,444);
        }
        else
        {
            if(stack)
            {
                Caption("Печать в одну сторону",22,256,430,true);
                Caption("До резки положите первый лист сверху.",22,290,445);
                Caption("После резки соберите стопки слева направо.",22,320,445);
                Caption("Идите сверху вниз, пропуская пустые места.",22,348,445);
            }
            else
            {
                var labels=new List<string>();
                foreach(var file in job.Files)foreach(int number in file.Pages)
                {
                    labels.Add((labels.Count+1)+"  ·  "+file.Name+"  /  "+(number+1));
                    pages.Add(file.WithPages(new[]{number}));
                }
                mode=Choice("pair","Порядок",new[]{"Выбрать пару","Попарно 1–2, 3–4…","Сначала все лица"},pages.Count>2 && pages.Count%2==0?1:0,22,250,219);
                Choice("flip","Переворот",new[]{"По длинной стороне","По короткой стороне"},0,252,250,214);
                front=Choice("front","Лицо",labels.ToArray(),0,22,315,219);
                back=Choice("back","Оборот",labels.ToArray(),1,252,315,214);
            }
            nx=Num("nx","Столбцы",22,380,98,2,1,50,0);
            ny=Num("ny","Ряды",130,380,94,3,1,50,0);
            gap=Num("gap","Зазор, мм",235,380,108,5,0,200,1);
            bleed=Num("bleed","Вылет, мм",354,380,112,0,0,30,1);
            marks=new CheckBox{Left=22,Top=456,Width=205,Height=37,Text="Метки реза",Checked=Value("marks",1)==1,FlatStyle=FlatStyle.Flat};
            Controls.Add(marks);
            values["marks"]=()=>marks.Checked?1:0;
            marks.CheckedChanged+=(s,e)=>UpdateProof("");
            ActionButton("Заполнить лист",252,453,214,DialogResult.None).Click+=(s,e)=>AutoGrid();
            if(!stack)
            {
                Num("backX","Оборот X, мм",22,504,137,0,-20,20,2).Increment=.1m;
                Num("backY","Оборот Y, мм",172,504,137,0,-20,20,2).Increment=.1m;
                view=Choice("view","Просмотр",new[]{"Переворот","Рядом","На просвет"},0,322,504,144);
            }
        }
        proof=new SheetProof{Left=494,Top=55,Width=482,Height=356,BackColor=WorkspaceView.Ink(WorkspaceView.Low)};
        Controls.Add(proof);
        caption=Caption("",495,422,481,true);
        line=Caption("",495,453,481);
        note=Caption("",495,486,481);note.ForeColor=Color.FromArgb(202,180,255);
        issue=Caption("",22,book?502:555,444);issue.Height=52;issue.ForeColor=Color.FromArgb(255,185,164);issue.AutoEllipsis=false;
        previous=ActionButton("‹ Назад",495,528,133,DialogResult.None);
        next=ActionButton("Вперёд ›",639,528,135,DialogResult.None);
        previous.Click+=(s,e)=>MovePage(-1);
        next.Click+=(s,e)=>MovePage(1);
        save=ActionButton("К проверке",789,528,187,DialogResult.OK);
        AcceptButton=save;CancelButton=ActionButton("Закрыть",22,book?565:609,171,DialogResult.Cancel);
        Caption("Экспорт в PDF",789,578,188);
        Caption("Колесо — масштаб",495,578,275);
        if(!book && !stack)
        {
            Caption("Сдвиг в PDF    +X вправо, +Y вниз. Проверьте пробный лист.",220,615,750);
        }
        timer.Tick+=(s,e)=>{timer.Stop();ShowProof();};
        FormClosing+=(s,e)=>{
            if(DialogResult==DialogResult.OK)
            {
                if(Output==null || !save.Enabled){e.Cancel=true;return;}
                foreach(var k in values)memory[k.Key]=k.Value();
            }
        };
        FormClosed+=(s,e)=>{ready=false;timer.Dispose();};
        ready=true;UpdateProof("");
    }
    int SW {get{return new[]{320,225,297,210}[sheet.SelectedIndex];}}
    int SH {get{return new[]{450,320,420,297}[sheet.SelectedIndex];}}
    int PaperW {get{return orient.SelectedIndex==0?SW:SH;}}
    int PaperH {get{return orient.SelectedIndex==0?SH:SW;}}
    bool Both {get{return !book && !stack && view.SelectedIndex!=0;}}
    void RefreshPair(bool turn)
    {
        int leaf=side/2;
        string title=Both?(view.SelectedIndex==1?"Лицо   |   Оборот":"Лицо + зеркальный оборот"):(side%2==0?"Лицо":"Оборот");
        caption.Text="Лист "+(1+leaf)+" из "+(total/2)+"   ·   "+title;
        previous.Enabled=Both?leaf>0:side>0;
        next.Enabled=Both?leaf+1<total/2:side+1<total;
        proof.ShowSide(view.SelectedIndex,side%2,(PaperH>=PaperW)==(values["flip"]()==0),turn);
    }
    void MovePage(int direction)
    {
        int target=side+direction*(Both?2:1);
        if(target<0 || target>=total || Output==null)return;
        bool flip=!book && !stack && target/2==side/2;
        side=target;
        if(flip)RefreshPair(true);
        else UpdateProof("page");
    }
    void AutoGrid()
    {
        int across,down;bool swap;
        if(!SheetFit.Best(PaperW,PaperH,w.Value,h.Value,gap.Value,bleed.Value,marks.Checked,out across,out down,out swap))
        {issue.Text="Проверьте размер листа. Для вылетов выберите SRA3 или SRA4.";return;}
        ready=false;
        if(swap)orient.SelectedIndex=1-orient.SelectedIndex;
        nx.Value=across;ny.Value=down;
        ready=true;UpdateProof("");
    }
    void UpdateProof(string key)
    {
        if(!ready)return;
        if(key=="view"){if(Output!=null)RefreshPair(false);return;}
        ready=false;
        if(key=="trim" && trim.SelectedIndex>0)
        {
            int k=trim.SelectedIndex;
            w.Value=new[]{0,105,148,210,90,85}[k];h.Value=new[]{0,148,210,297,50,55}[k];
            if(book){sheet.SelectedIndex=k==3?2:3;orient.SelectedIndex=1;}
        }
        if(key=="w" || key=="h") trim.SelectedIndex=0;
        if(!book && !stack)front.Enabled=back.Enabled=mode.SelectedIndex==0;
        ready=true;
        // Keep the selected inner spread while tuning creep. The cover has zero shift.
        if(key!="page" && key!="caliper" && key!="backX" && key!="backY")side=0;
        animateSheet=key=="" || key=="page" || key=="nx" || key=="ny" || key=="trim" || key=="sheet" || key=="orient";
        save.Enabled=previous.Enabled=next.Enabled=false;
        Output=null;issue.Text="";caption.Text="Готовлю предпросмотр…";
        revision++;timer.Stop();if(!loading)timer.Start();
    }
    Job Prepare()
    {
        var output=job.Copy();
        output.Format="PDF";output.Merge=true;
        if(!book && !stack && mode.SelectedIndex==0)
            output.Files=new List<Input>{pages[front.SelectedIndex],pages[back.SelectedIndex]};
        output.Selected=output.Page=0;
        int color=(int)values["color"]();
        output.PressOptions=string.Format(CultureInfo.InvariantCulture,
        "PDF,{0},{1},{2},{3},0,0,0,0;mode=grid;press={4};sheetW={5};sheetH={6};cols={7};rows={8};gap={9};bleed={10};marks={11};flip={12};pairMode={13};threshold={14}",
        color==0?"auto":Job.Colors[color],w.Value,h.Value,new[]{"fit","fill","stretch"}[(int)values["fit"]()],
        book?"book":stack?"stack":"duplex",PaperW,PaperH,book?2:nx.Value,book?1:ny.Value,book?0:gap.Value,book?0:bleed.Value,
        !book && marks.Checked?1:0,book||stack?1:values["flip"](),book||stack?0:mode.SelectedIndex,output.Setup["dpiDigital"]);
        if(book)output.PressOptions+=";caliper="+values["caliper"]().ToString(CultureInfo.InvariantCulture);
        if(!book && !stack)output.PressOptions+=string.Format(CultureInfo.InvariantCulture,
            ";backX={0};backY={1}",values["backX"](),values["backY"]());
        return output;
    }
    async void ShowProof()
    {
        if(!ready || loading)return;
        int token=revision;loading=true;
        try
        {
            var output=Prepare();
            var args=new[]{"preview",output.Options+";proofSide="+side+(book||stack?"":";pairProof=1")}.Concat(output.Sources()).ToArray();
            var data=await Task.Run(()=>worker.Request(args));
            if(!ready || token!=revision)return;
            proof.LoadSides(data[0],book||stack?null:data[6],side%2);
            total=int.Parse(data[1]);side=Math.Min(total-1,side);
            caption.Text=data[2];line.Text=data[3];count.Text=data[4];note.Text=data[5];
            previous.Enabled=side>0;next.Enabled=side+1<total;
            if(!book && !stack)RefreshPair(false);
            if(animateSheet)
            {
                if(book)proof.Unfold();
                else if(stack || !Both)
                    proof.RevealGrid((int)nx.Value,(int)ny.Value,
                        (float)((w.Value+bleed.Value*2+gap.Value)/PaperW),
                        (float)((h.Value+bleed.Value*2+gap.Value)/PaperH));
            }
            Output=output;save.Enabled=true;
        }
        catch(Exception ex)
        {
            if(!ready || token!=revision)return;
            proof.Clear();
            caption.Text="Проверьте параметры";line.Text=note.Text=count.Text="";
            issue.Text=ex.Message;
        }
        finally{loading=false;if(ready && token!=revision)timer.Start();}
    }
}

// Keep just one sheet pair. Navigation within a pair never calls the worker.
internal sealed class SheetProof:Control
{
    readonly Bitmap[] images=new Bitmap[2];
    readonly Timer turn=new Timer{Interval=16};
    Bitmap translucency;
    bool vertical;
    enum Transition { Flip, Fold, Cells }
    Transition effect;
    int side,mode,start,duration;
    int cols,rows;
    float pitchX,pitchY;
    float zoom=1,shiftX,shiftY;
    internal SheetProof()
    {
        DoubleBuffered=true;
        turn.Tick+=(s,e)=>{if(unchecked(Environment.TickCount-start)>=duration)turn.Stop();Invalidate();};
    }
    static Bitmap Decode(string data)
    {
        using(var stream=new MemoryStream(Convert.FromBase64String(data)))
        using(var img=Image.FromStream(stream))return new Bitmap(img);
    }
    internal void Clear()
    {
        turn.Stop();
        for(int i=0;i<2;i++)
        {
            if(images[i]!=null)images[i].Dispose();
            images[i]=null;
        }
        if(translucency!=null)translucency.Dispose();
        translucency=null;
        Invalidate();
    }
    internal void LoadSides(string data,string second,int pos)
    {
        Clear();
        images[second==null?0:pos]=Decode(data);
        if(second!=null)images[1-pos]=Decode(second);
        else side=mode=0;
        Invalidate();
    }
    internal void ShowSide(int layout,int pos,bool leftRight,bool flip)
    {
        turn.Stop();
        if(layout!=mode) ResetView();
        vertical=leftRight;side=pos;mode=layout;
        if(flip && images[1]!=null)Animate(Transition.Flip,220);
        Invalidate();
    }
    void Animate(Transition transition,int ms)
    {
        turn.Stop();
        if(mode!=0 || zoom!=1 || !WorkspaceView.MotionAllowed())return;
        effect=transition;
        duration=ms;
        start=Environment.TickCount;
        turn.Start();
    }
    internal void Unfold(){Animate(Transition.Fold,240);}
    internal void RevealGrid(int across,int down,float dx,float dy)
    {
        if(across*down<2)return;
        cols=across;rows=down;pitchX=dx;pitchY=dy;
        Animate(Transition.Cells,210);
    }
    void ResetView(){turn.Stop();zoom=1;shiftX=shiftY=0;Invalidate();}
    protected override void OnMouseEnter(EventArgs e)
    {
        base.OnMouseEnter(e);
        if(images[0]!=null && !Focused)Focus();
    }
    protected override void OnMouseDoubleClick(MouseEventArgs e)
    {
        base.OnMouseDoubleClick(e);ResetView();
    }
    protected override void OnMouseWheel(MouseEventArgs e)
    {
        if(images[0]==null)return;
        turn.Stop();
        float old=zoom;
        zoom=Math.Max(1f,Math.Min(6f,zoom*(float)Math.Pow(1.25,e.Delta/120d)));
        float factor=zoom/old;
        shiftX=shiftX*factor+e.X*(1-factor);
        shiftY=shiftY*factor+e.Y*(1-factor);
        shiftX=Math.Max(Width*(1-zoom),Math.Min(0,shiftX));
        shiftY=Math.Max(Height*(1-zoom),Math.Min(0,shiftY));
        Invalidate();
    }
    Bitmap Overlay()
    {
        if(translucency!=null)return translucency;
        translucency=new Bitmap(images[0]);
        using(var flipped=new Bitmap(images[1]))
        using(var g=Graphics.FromImage(translucency))
        using(var attr=new ImageAttributes())
        {
            flipped.RotateFlip(vertical?RotateFlipType.RotateNoneFlipX:RotateFlipType.RotateNoneFlipY);
            attr.SetColorMatrix(new ColorMatrix { Matrix33=.5f });
            g.DrawImage(flipped,new Rectangle(0,0,flipped.Width,flipped.Height),0,0,flipped.Width,flipped.Height,GraphicsUnit.Pixel,attr);
        }
        return translucency;
    }
    protected override void OnPaint(PaintEventArgs e)
    {
        base.OnPaint(e);
        if(images[0]==null || mode>0 && images[1]==null)return;
        var g=e.Graphics;
        g.TranslateTransform(shiftX,shiftY);
        g.ScaleTransform(zoom,zoom);
        int slots=mode==1?2:1;
        float colWidth=Width/(float)slots;
        float scale=Math.Min((colWidth-8)/images[0].Width,(Height-8f)/images[0].Height);
        for(int slot=0;slot<slots;slot++)
        {
            var image=mode==2?Overlay():mode==1?images[slot]:images[side];
            float w=image.Width*scale,h=image.Height*scale;
            float phase=turn.Enabled ? Math.Min(1f,unchecked(Environment.TickCount-start)/(float)duration) : 1f;
            if(phase<1 && effect==Transition.Fold)
            {
                DrawFold(g,image,w,h,phase);
                return;
            }
            if(phase<1 && effect==Transition.Flip)
            {
                float factor=(float)Math.Cos(phase*Math.PI);
                if(factor>0)image=images[1-side];
                if(vertical)w*=Math.Abs(factor);else h*=Math.Abs(factor);
            }
            var page=new RectangleF((slot+.5f)*colWidth-w/2,(Height-h)/2,w,h);
            if(w>0 && h>0)g.DrawImage(image,page);
            if(phase<1 && effect==Transition.Cells)RevealCells(g,page,phase);
        }
    }
    void DrawFold(Graphics g,Bitmap image,float w,float h,float phase)
    {
        // The fold stays at the same x coordinate as the PDF spine.
        float t=(1-phase)*(1-phase);
        float cx=Width/2f,top=(Height-h)/2,half=w*(.5f-.085f*t),lift=h*.04f*t;
        for(int i=0;i<2;i++)
        {
            float x=i==0?cx-half:cx;
            float y=i==0?top+lift:top-lift;
            PointF[] edges={new PointF(x,y),new PointF(x+half,i==0?top-lift:top+lift),new PointF(x,y+h)};
            var part=new RectangleF(i*image.Width*.5f,0,image.Width*.5f,image.Height);
            g.DrawImage(image,edges,part,GraphicsUnit.Pixel);
        }
    }
    void RevealCells(Graphics g,RectangleF page,float phase)
    {
        // Reuse the composed preview. Large grids reveal by row to cap work
        // per frame at 64 fills, regardless of the number of source pages.
        int across=cols*rows>64?1:cols;
        float dx=page.Width*pitchX*(cols/across),dy=page.Height*pitchY;
        float left=page.X+(page.Width-dx*across)/2,top=page.Y+(page.Height-dy*rows)/2;
        using(var veil=new SolidBrush(Color.White))
        for(int i=0;i<across*rows;i++)
        {
            float delay=.54f*i/Math.Max(1,across*rows-1);
            float remaining=Math.Min(1,1-(phase-delay)/.46f);
            if(remaining<=0)continue;
            veil.Color=Color.FromArgb((int)(220*remaining*remaining),Color.White);
            var cell=new RectangleF(left+i%across*dx,top+i/across*dy,dx,dy);
            g.FillRectangle(veil,RectangleF.Intersect(page,cell));
        }
    }
    protected override void Dispose(bool disposing)
    {
        if(disposing){Clear();turn.Dispose();}
        base.Dispose(disposing);
    }
}
