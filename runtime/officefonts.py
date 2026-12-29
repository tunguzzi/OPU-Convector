"""Private, embedded Cyrillic fonts for the offline reader."""
from pathlib import Path
from functools import lru_cache

@lru_cache(maxsize=1)
def register():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    for suffix in ('','Bold','Italic','BoldItalic'):
        font = Path(__file__).parent / 'fonts' / ('NotoSans-' + (suffix or 'Regular') + '.ttf')
        pdfmetrics.registerFont(TTFont('Opu'+suffix, str(font)))
    pdfmetrics.registerFontFamily('Opu',normal='Opu',bold='OpuBold',italic='OpuItalic',boldItalic='OpuBoldItalic')
