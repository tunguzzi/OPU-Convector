using System;

// Keep the sheet orientation on ties, and never scale or rotate the artwork.
internal static class SheetFit
{
    private static int Count(decimal side,decimal item,decimal gap,decimal bleed,bool marks)
    {
        decimal pitch=item+2*bleed+gap;
        // production.grid centres the grid and requires a 2 mm border for marks.
        // The small unmarked tolerance matches its 0.01 mm per-edge rounding.
        decimal usable=side-(marks?4m:-.02m);
        if(usable<item+2*bleed)return 0;
        int n=marks && gap<4 ? 1 : (int)Math.Min(50m,decimal.Floor((usable+gap)/pitch));
        // The PDF planner works in doubles. Check the boundary in its units too.
        double step=(double)item+2*(double)bleed+(double)gap;
        if(((double)side-n*step+(double)gap)/2 < (marks?2:-.01))n--;
        return Math.Max(0,n);
    }

    internal static bool Best(decimal sheetW,decimal sheetH,decimal width,decimal height,
        decimal gap,decimal bleed,bool marks,out int cols,out int rows,out bool swap)
    {
        cols=rows=0;
        swap=false;
        if(Math.Min(sheetW,sheetH)<=0 || Math.Min(width,height)<=0 ||
            gap<0 || bleed<0 || bleed>Math.Min(width,height))return false;
        decimal shortSide=Math.Min(sheetW,sheetH),longSide=Math.Max(sheetW,sheetH);
        if(bleed>0 && !(shortSide==225 && longSide==320 || shortSide==320 && longSide==450))
            return false;
        int across=Count(sheetW,width,gap,bleed,marks),down=Count(sheetH,height,gap,bleed,marks);
        int turnedAcross=Count(sheetH,width,gap,bleed,marks),turnedDown=Count(sheetW,height,gap,bleed,marks);
        swap=turnedAcross*turnedDown>across*down;
        if(!swap && across*down==0)return false;
        cols=swap?turnedAcross:across;
        rows=swap?turnedDown:down;
        return true;
    }
}
