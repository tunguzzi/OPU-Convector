"""One-sided gang runs. Work in mm, retaining each File's original PDF or pixels."""
from bisect import bisect_left, insort
from dataclasses import replace
import io
import math

import engine as e
import production as p
import quality

EPS = 1e-7


def _bins(rectangles, width, gap):
    """Best-fit strips. Each tuple is (span, depth, payload), deepest first."""
    free, strips = [], []
    for index, (span, depth, item) in enumerate(rectangles):
        if not index % 256:
            e.checkpoint()
        pos = bisect_left(free, (span - EPS,))
        if pos == len(free):
            space, row = width, len(strips)
            strips.append((depth, []))
        else:
            space, row = free.pop(pos)
        strips[row][1].append((width - space, item))
        if space > span + gap + EPS:
            insort(free, (space - span - gap, row))
    return [(depth, width, contents) for depth, contents in strips]


def _pack(items, sw, sh, margin, gap, bleed, vertical):
    # Compare horizontal vs vertical strips without rotating the printed art.
    width, height = (sh, sw) if vertical else (sw, sh)
    width -= 2 * margin
    height -= 2 * margin
    rects = []
    for item, number in items:
        w, h = (item.height, item.width) if vertical else (item.width, item.height)
        rects.extend([(w + 2 * bleed, h + 2 * bleed, item)] * number)
    rects.sort(key=lambda t: (-t[1], -t[0]))
    strips = _bins(rects, width, gap)
    pages = _bins(strips, height, gap)
    out = []
    for _, _, rows in pages:
        packed = []
        for v, contents in rows:
            packed.extend((item, u, v) if not vertical else (item, v, u) for u, item in contents)
        out.append(packed)
    return out


def _cost(pages):
    # Never round up the print run. Break ties in favour of less fragmented offcuts.
    footprint = sum(max(x + item.width for item, x, y in row) *
                    max(y + item.height for item, x, y in row) for row in pages)
    return len(pages), footprint


def layout(sources, opt, preview=False, checking=False):
    c = opt.cfg
    sw, sh = float(c['sheetW']), float(c['sheetH'])
    gap, bleed, field = map(float, (c['gap'], c['bleed'], c.get('margin', 0)))
    if not all(math.isfinite(v) and v >= 0 for v in (sw, sh, gap, bleed, field)):
        raise ValueError('Проверьте размер листа, поля, вылеты и зазор.')
    if bleed and sorted((sw, sh)) not in ([225, 320], [320, 450]):
        raise ValueError('Для вылетов выберите бумагу SRA3 или SRA4.')
    marks = c.get('marks') == '1'
    margin = field + (2 if marks else 0)
    if min(sw, sh) <= 2 * margin:
        raise ValueError('Поля занимают весь лист.')
    items, warnings, counts = [], [], []
    copies = 0
    for i, original in enumerate(sources):
        n, w, h, fit, color = c['item' + str(i)].split(':')
        n, w, h = int(n), float(w), float(h)
        copies += n * len(original.pages)
        if not 1 <= n <= 10000 or copies > 10000:
            raise ValueError('Укажите тираж от 1 до 10 000. Всего на листах должно быть до 10 000 изделий.')
        if (w == 0) != (h == 0) or not all(math.isfinite(v) and v >= 0 for v in (w, h)):
            raise ValueError('Укажите обе стороны изделия или верните размер по файлу.')
        local = replace(opt, width=w, height=h, fit=fit, color=color)
        src = replace(original, settings=local)
        counts.append(n)
        for page in src.pages:
            e.checkpoint(src if checking else None)
            item = p.piece(src, page, local)
            label = f'{src.path.name} · стр. {page + 1}'
            if item.width + 2 * (margin + bleed) > sw + EPS or item.height + 2 * (margin + bleed) > sh + EPS:
                raise ValueError(f'Файл № {i+1}, стр. {page+1} ({p.mm(item.width, item.height)}) не помещается. Измените размер, поля или ориентацию.')
            if bleed > min(item.width, item.height):
                raise ValueError('Уменьшите вылеты до размера самого маленького изделия.')
            if item.dpi and item.dpi < float(c['threshold']) - .5:
                warnings.append(f'{label} · {item.dpi:.0f} DPI при печати')
            if local.width and fit in ('fill', 'actual'):
                ow, oh = item.original
                a, b, dw, dh = local.geometry(*((oh, ow) if src.angle(page) % 180 else (ow, oh)))
                if dw > a + EPS or dh > b + EPS:
                    warnings.append(label + ' · края будут обрезаны')
            items.append((item, n))
            if checking:
                e.checkpoint(src, True)
    if not items:
        raise ValueError('Добавьте макеты для раскладки.')
    if copies > 1 and marks and gap < 4:
        raise ValueError('Оставьте зазор от 4 мм между вылетами или отключите метки.')
    pages = min((_pack(items, sw, sh, margin, gap, bleed, axis) for axis in (False, True)), key=_cost)
    index = min(max(int(c.get('proofSide', 0)), 0), len(pages) - 1)
    sheets = []
    for row in ([pages[index]] if preview else pages):
        x0 = (sw - max(x + item.width for item, x, y in row)) / 2
        y0 = (sh - max(y + item.height for item, x, y in row)) / 2
        pieces = [replace(item, x=x + x0, y=y + y0) for item, x, y in row]
        sheets.append(p.Sheet(sw, sh, pieces, bleed))
    coverage = sum(item.width * item.height * n for item, n in items) / (len(pages) * sw * sh)
    return sheets, [item for item, n in items], warnings, (index, len(pages), copies, coverage, counts)


def report(action, sources, opt):
    c = opt.cfg
    proof = action == 'preview'
    sheets, items, warnings, (index, total, copies, coverage, counts) = layout(sources, opt, proof, not proof)
    sheet = sheets[0]
    summary = f'Листов {total}   ·   Изделий {copies}   ·   Заполнение {coverage:.1%}'
    if proof:
        import zoomview
        stream = io.BytesIO()
        zoomview.render(sheet, opt).save(stream, format='JPEG', quality=94)
        return [e.pack(stream.getvalue()), str(total), summary,
                f'Лист {index+1} из {total}   ·   Изделий на листе {len(sheet.pieces)}']
    rows = ['Разные макеты на листе', summary, f'Бумага    {p.mm(sheet.width,sheet.height)}   ·   Поля от {c["margin"]} мм',
            f'Вылеты    {c["bleed"]} мм    ·    Зазор    {c["gap"]} мм', 'Тираж каждой выбранной страницы']
    for i, src in enumerate(sources):
        rows.append(f'{src.path.name}    {len(src.pages)} стр. × {counts[i]} шт.')
    for item in items:
        local = item.source.settings
        rows.append(f'{item.source.path.name} · стр. {item.index+1}    {p.mm(item.width,item.height)}    ' +
                    {'auto': 'Исходный', 'RGB': 'RGB', 'CMYK': 'CMYK'}[local.color])
    quality.inspect(rows, warnings, items, sheets, opt)
    return ['1', '\n'.join(rows), '\n'.join(dict.fromkeys(warnings))]

