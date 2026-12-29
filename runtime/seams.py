"""Internal cut positions, before extending one side of each join."""
import math


def boundaries(length, count, step, overlap, encoded):
    # Ratios keep manual seams aligned when the artwork is resized. A second
    # page in the same file may require a different number of size-based tiles.
    # In that case calculate the nominal grid for that page only.
    manual = encoded.split(':') if encoded else ()
    if manual and len(manual) == count - 1:
        try:
            points = [length * float(v) for v in manual]
        except ValueError as exc:
            raise ValueError("Проверьте координаты стыков или сбросьте их.") from exc
    else:
        points = [step * i for i in range(1, count)]
    edges = [0.0, *points, length]
    widths = [b - a for a,b in zip(edges, edges[1:])]
    if any(not math.isfinite(w) or w <= 0 for w in widths):
        raise ValueError("Стыки должны идти по порядку внутри макета. Сбросьте их или измените координаты.")
    if not math.isfinite(overlap) or overlap < 0 or (count > 1 and min(widths) + 1e-8 < overlap):
        raise ValueError("Нахлёст шире части. Уменьшите нахлёст или измените деление.")
    return edges
