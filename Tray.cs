using System;
using System.Drawing;
using System.Linq;

internal sealed partial class WorkspaceView
{
    private void Artboard()
    {
        bool active=State.Current!=null;
        if(State.Wide)
        {
            float t=Transition("rollTab",State.Roll,165);
            Area("art",108,66,119,40);Area("roll",229,66,119,40);
            Box(106,64,244,44,Low,21,Edge);
            TabSlide(108,66,119,40,121,0,t,State.Roll,Primary);
            Label("Макет",108,86,119,16,Blend(White,Quiet,t),!State.Roll,true);
            Label("Рулон",229,86,119,16,Blend(Quiet,White,t),State.Roll,true);
            Label(Dimensions,362,86,245,16,Text,true,true);
            if(State.Roll)
                Label("Рабочая ширина  "+State.Usable.ToString("0.#")+" мм",616,86,389,15,Quiet);
            else if(!Original.IsEmpty)
                Label(string.Format("Исходник   {0:0.##} × {1:0.##} мм",Original.Width,Original.Height),616,86,394,15,Quiet);
        }
        if(!active)Area("canvasDrop",Viewport.X,Viewport.Y,Viewport.Width,Viewport.Height);
        if(Preview==null && PreviewMessage=="Подготовка…" && !State.Roll && proof!=null && priorMode==State.Wide && !priorRoll)
        {
            // Keep the last frame until the selected page is ready, with a busy indicator.
            g.DrawImage(proof,Viewport);
            Spinner(Viewport.Right-25,Viewport.Top+22);
        }
        else if(Preview==null || State.Wide)BoardImage();
        else DrawProof(DigitalArt);
        if(!active)return;
        int y=561+DrawerOffset;
        Button("minus","−",108,y,46);
        Button("center",Math.Round(DesiredZoom*100)+"%",160,y,92);
        Button("plus","+",258,y,46);
        if(State.Roll)
        {
            Button("auto","Авто",320,y,106);
            var target=ActiveTarget;
            string title=target==null?"Положение":string.Format("X   {0:0.##} мм   ·   Y   {1:0.##} мм",target.X,target.Y);
            Button("coords",title,436,y,390,false,target!=null && (decimal)target.W<=State.Usable);
            Button("rollqty","Копии",836,y,186);
        }
        else
        {
            Label(State.Wide?"Масштаб просмотра":Dimensions,312,y+22,239,15,Quiet,false,true);
            if(State.Current.Pages.Length>1)
            {
                Button("prev","‹",561,y,45,false,State.Page>0);
                Label((State.Current.Pages[State.Page]+1)+" / "+State.Current.TotalPages,610,y+22,117,15,Text,false,true);
                Button("next","›",731,y,45,false,State.Page+1<State.Current.Pages.Length);
                Button("deletePage","Убрать страницу",788,y,233);
            }
            else
            {
                string meta=State.Parts?"Нахлёст  "+State.Setup["overlap"]+" мм   ·   Частей  "+Targets.Count(a=>a.Key=="t"):
                    State.Wide && State.Setup.On("eyes") && !HideEye?"Люверсы    "+EyeCounts:
                    State.Current.Detail+(State.Current.Color=="—"?"":"   ·   "+State.Current.Color);
                Label(meta,571,y+22,450,15,Quiet,false,true);
            }
        }
    }

    private void Tray()
    {
        int y=620+DrawerOffset;
        Box(16,y,1408,794-y,Panel,18,0x5a5965);
        Area("drawer",583,y,274,24);
        float hover=Light("drawer");
        int c=Blend(0x91909f,Accent,hover);
        if(Folded)Label("Параметры макета",595,y+12,210,14,c,true,true);
        else Box(684,y+9,72,5,c,2.5f);
        int delta=Folded?-3:3;
        Line(c,1.8f,801,y+11-delta,807,y+11+delta,813,y+11-delta);
        string format=State.OutputFormat;
        if(DrawerOffset<78)
        {
            var save=g.Save();
            g.SetClip(new Rectangle(20,y+18,1400,724-y-18),System.Drawing.Drawing2D.CombineMode.Intersect);
            g.TranslateTransform(0,DrawerOffset);
            Choice("format","Формат",format,35,162,!State.PdfOnly);
            Choice("color","Цвет",format=="PNG"?"RGB":Job.Colors[State.Color],213,167,format!="PNG");
            Choice("size","Размер",State.PaperName,396,174);
            DimensionRow(583,667,292,43);
            Choice("fit","Размещение",Job.Placement[State.Paper==0?0:State.Fit],888,241,State.Paper!=0);
            string quality=format=="PNG"?"Без потерь":format=="JPEG" && State.Quality==0?"Минимальное":Job.Compression[State.Quality];
            Choice("quality","Сжатие",quality,1142,262,format!="PNG");
            g.Restore(save);
            if(DrawerMoving)
                foreach(string id in new[]{"format","color","size","width","height","lock","swap","original","fit","quality"})Areas.Remove(id);
        }
        if(!Folded)Line(Edge,1,36,724,1404,724);
        bool enabled=State.Multi;
        if(!State.Roll)
        {
            Area("merge",34,733,317,52,enabled);
            float knob=Transition("merge",State.Merge && enabled,185);
            Box(36,746,50,26,Blend(Edge,Primary,knob),13,Blend(Edge,Accent,Light("merge",enabled)));
            ToggleThumb(38,748,22,24,knob,enabled);
            Label(State.Separate?"Части в отдельных PDF":"Объединить в один файл",97,759,253,16,enabled?Text:Dim);
        }
        else Button("material","Рулон   "+State.Setup["rollW"]+" мм",35,737,275);
        int age=unchecked(clock-statusTime);
        bool recent=!string.IsNullOrEmpty(Status) && age>=0 && age<(State.Wide?4200:3900);
        string note=recent?Status:State.Roll && Preview!=null?string.Format("Расход   {0:0.###} м   ·   {1:0.##} м²",PaperHeight/1000,PaperHeight*PaperWidth/1e6):
            State.Mixed?"Разные форматы   ·   "+State.OutputCount+" файлов":State.RasterPDF?"Страницы PDF станут изображениями":
            State.Wide && State.Parts?"Карта сборки при делении с нахлёстом":
            State.Current!=null?"На выходе файлов   ·   "+State.OutputCount:"";
        if(recent && !Busy && !Still && StatusDelay<=0)Wake(36);
        Label(note,352,759,423,15,recent?Accent:Quiet);
        if(!State.Wide)Button("split",State.Current!=null && State.Current.Type=="TIFF"?"Страницы TIFF":"Страницы PDF",790,737,182,false,State.Current!=null && State.Current.PageChoice);
        else if(!State.Roll)Button("stock","Рулон  "+State.Setup["rollW"]+" мм",790,737,182);
        Button("reset","Сбросить",985,737,133);
        string label=State.Roll?"Сохранить рулон в PDF":State.Separate?"Сохранить в папку":State.Mixed || State.OutputCount>1?"Сохранить все":"Сохранить "+format;
        Button("save",label,1131,737,273,true,State.Current!=null && !Busy);
    }
}
