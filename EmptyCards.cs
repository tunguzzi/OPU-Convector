using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;

internal sealed partial class WorkspaceView
{
    // Three sheets per palette. Only their transforms change during playback.
    private readonly Bitmap[] cardImages = new Bitmap[6];
    private Rectangle dotArea;
    private RectangleF[] cardDots;
    private int cardStart;
    private bool cardsPending = true;

    internal void RestartCards()
    {
        cardsPending = true;
        levels.Remove("liftCards");
        advancing.Remove("liftCards");
    }

    internal void DisposeCards()
    {
        foreach (var sheet in cardImages)
            if (sheet != null) sheet.Dispose();
    }

    private Bitmap CardImage(int layer)
    {
        int index = (State.Wide ? 3 : 0) + layer;
        if (cardImages[index] != null) return cardImages[index];

        var image = new Bitmap(236, 348, PixelFormat.Format32bppPArgb);
        using (var ctx = Graphics.FromImage(image))
        using (var outline = new GraphicsPath())
        {
            ctx.SmoothingMode = SmoothingMode.AntiAlias;
            ctx.ScaleTransform(2, 2);
            ctx.TranslateTransform(59, 83);
            outline.AddArc(-55,-80,14,14,180,90);
            outline.AddArc(41,-80,14,14,270,90);
            outline.AddArc(41,62,14,14,0,90);
            outline.AddArc(-55,62,14,14,90,90);
            outline.CloseFigure();
            ctx.TranslateTransform(1,8);
            using (var shade = new SolidBrush(Color.FromArgb(49, 0, 0, 0)))
                ctx.FillPath(shade,outline);
            ctx.TranslateTransform(-1,-8);
            int a = State.Wide ? 0xff6484 : 0xd9caff;
            int b = State.Wide ? 0xb9103b : 0x8054f1;
            using (var fill = new LinearGradientBrush(new Rectangle(-56,-81,112,158),
                Ink(Blend(a,Low,layer*.24f)), Ink(Blend(b,Low,layer*.20f)), 14f))
                ctx.FillPath(fill, outline);
            if (layer == 0)
            {
                ctx.SetClip(outline);
                using (var curve = new Pen(Color.FromArgb(217,33,20,50), 1.4f))
                    for (int n=0; n<27; n++)
                    {
                        float v = n*4;
                        ctx.DrawBezier(curve,-68,12-v*.7f,-3,75-v*1.8f,15,-69+v*1.85f,68,-45+v);
                    }
                using (var white = new SolidBrush(Color.FromArgb(232,Color.White)))
                {
                    ctx.FillRectangle(white,-42,52,36,3);
                    ctx.FillRectangle(white,31,55,12,1.3f);
                    ctx.FillRectangle(white,36.4f,50,1.3f,12);
                    white.Color = Color.FromArgb(138,Color.White);
                    ctx.FillRectangle(white,-42,59,23,2);
                }
            }
        }
        return cardImages[index] = image;
    }

    private void EmptyCards(Rectangle area)
    {
        if (cardsPending)
        {
            cardStart = clock;
            cardsPending = false;
        }
        float u=Phase(cardStart,0,610);
        float rest = 1-u;
        float fan = 1 + rest*rest*(1.9f - 2.9f*rest);
        float lift = Transition("liftCards", Dragging || Hover=="add" || Hover=="drop",175);
        int cx = area.Left+area.Width/2, cy = area.Top+area.Height/2;
        var saved = g.Save();
        g.SetClip(area,CombineMode.Intersect);
        if (cardDots == null || dotArea != area)
        {
            dotArea = area;
            int cols = area.Width/21, rows = area.Height/21;
            cardDots = new RectangleF[rows*cols];
            for (int i=0; i<cols; i++)
                for (int j=0; j<rows; j++)
                    cardDots[i*rows+j] = new RectangleF(cx+(i-(cols-1)*.5f)*21,cy+(j-(rows-1)*.5f)*21,1.45f,1.45f);
        }
        using (var dot = new SolidBrush(Color.FromArgb(27,202,193,235)))
            g.FillRectangles(dot,cardDots);

        g.TranslateTransform(cx,cy-30-8*lift+32*rest*rest+5*DragImpulse());
        // Tiny registration marks echo the print layout and settle out of view.
        float flash=Math.Max(0,(float)Math.Sin(u*Math.PI));
        float marks=Math.Max(flash,lift);
        if(marks>.01f)
        {
            using(var mark=new Pen(Color.FromArgb((int)(185*marks),Ink(Accent)),1.6f))
            {
                mark.StartCap=mark.EndCap=LineCap.Round;
                for(int n=0;n<4;n++)
                {
                    float dx=(n&1)==0?-1:1,dy=n<2?-1:1;
                    float x=dx*(State.Wide?169:145)*(1.08f-.08f*marks);
                    float markY=dy*(State.Wide?118:107)*(1.08f-.08f*marks);
                    g.DrawLine(mark,x,markY,x-dx*14*marks,markY);
                    g.DrawLine(mark,x,markY,x,markY-dy*14*marks);
                }
            }
        }
        float scale = (State.Wide ? 1.13f : 1f) * (1-.08f*rest*rest);
        g.ScaleTransform(scale,scale);
        for (int i=2; i>=0; i--)
        {
            var layer = g.Save();
            int side = i==2 ? 1 : i==1 ? -1 : 0;
            float spread=side>0 ? fan : 1+(fan-1)*(1-.8f*u);
            float bounce=(float)Math.Sin(Math.PI*u*2)*rest;
            g.TranslateTransform(side*(43*spread+12*lift),i==0?-12*bounce:8+side*7*bounce);
            g.RotateTransform(side*(18*spread+5*lift)-5*lift-10*rest*rest+(i==0?6*bounce:0));
            g.DrawImage(CardImage(i),-59,-83,118,174);
            if(i==0)
            {
                if(u<1)Sweep(-55,-80,110,158,Math.Max(0,(u-.32f)/.68f),74);
                else if(Hover=="add" || Hover=="drop")Sweep(-55,-80,110,158,Phase(hoverAt,0,350),64);
            }
            g.Restore(layer);
        }
        g.Restore(saved);
        int y = cy+104+(int)(9*rest*rest);
        int background = State.Wide ? Low : Panel;
        float visible = 1-rest*rest*rest;
        Label(State.Roll ? "Рулон готов к раскладке" : "Здесь появится макет",
              area.Left,y,area.Width,17,Blend(background,Quiet,visible),true,true);
        Label("Перетащите файл или нажмите Ctrl+O",area.Left,y+28,area.Width,14,
              Blend(background,Dim,visible),false,true);
    }
}
