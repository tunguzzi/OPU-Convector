"""Axis-aligned roll layouts, in mm. Positions stay indexed by input page."""
from collections import deque
from functools import lru_cache
from heapq import heappop, heappush


def _rows(sizes, width, gap, order, start):
    """Include the original left-to-right layout as a guaranteed upper bound."""
    coords = {}
    x, y, bottom = 0, start, start
    for i in order:
        w, h = sizes[i]
        if x+w > width+.000001:
            x, y = 0, bottom+gap
        coords[i] = (x, y)
        x += w+gap
        bottom = max(bottom, y+h)
    return bottom, coords


def _profile(sizes, pinned, gap):
    """Maximum occupied height over each horizontal segment of the roll."""
    events = [(0, 0, 0)]
    for i, (x, y) in pinned.items():
        w, h = sizes[i]
        events.extend(((x, -y-h-gap, x+w+gap), (x+w+gap, 0, 0)))
    active, profile = [], []
    for x, neg_height, end in sorted(events):
        if end:
            heappush(active, (neg_height, end))
        while active and active[0][1] <= x:
            heappop(active)
        height = -active[0][0] if active else 0
        if not profile or profile[-1][1] != height:
            profile.append((x, height))
    return profile


def _skyline(sizes, width, gap, order, profile, limit):
    """Slide each rectangle across the exposed edge and take its lowest fit."""
    coords = {}
    bottom = 0
    # Bound work for batches of thousands of exceptionally thin pieces.
    budget = 100000
    for i in order:
        w, h = sizes[i]
        budget -= len(profile)
        if budget < 0:
            return None
        best_y = float('inf')
        # A monotonic queue finds the highest obstacle in each candidate
        # interval, scanning the profile just once per piece.
        high = deque()
        j = 0
        for k, (x, _) in enumerate(profile):
            if x+w > width+.000001:
                break
            right = x+w+gap
            while j < len(profile) and profile[j][0] < right:
                while high and profile[high[-1]][1] <= profile[j][1]:
                    high.pop()
                high.append(j)
                j += 1
            while high[0] < k:
                high.popleft()
            y = profile[high[0]][1]
            if y < best_y:
                best_y, left, end, stop = y, k, j, right
                if y == 0:
                    break
        bottom = max(bottom, best_y+h)
        if bottom >= limit:
            return None
        x = profile[left][0]
        coords[i] = (x, best_y)
        updated = [(x, best_y+h+gap)]
        if end == len(profile) or profile[end][0] > stop:
            updated.append((stop, profile[end-1][1]))
        profile[left:end] = updated
    return bottom, coords


@lru_cache(maxsize=8)
def pack(sizes, width, gap, fixed):
    """Compare several placements. Keep the existing order on a length tie."""
    pinned = dict(fixed)
    order = [i for i in range(len(sizes)) if i not in pinned]
    if not order:
        return tuple(pinned[i] for i in range(len(sizes)))
    start = max((y+sizes[i][1]+gap for i, (_, y) in fixed), default=0)
    length, best = _rows(sizes, width, gap, order, start)
    if pinned or len(set(sizes)) > 1:
        profile = _profile(sizes, pinned, gap)
        variants = [order,
                    sorted(order, key=lambda i: sizes[i][::-1], reverse=True),
                    sorted(order, key=sizes.__getitem__, reverse=True),
                    sorted(order, key=lambda i: sizes[i][0]*sizes[i][1], reverse=True)]
        for variant in variants:
            if variant is not order:
                height, coords = _rows(sizes, width, gap, variant, start)
                if height < length:
                    length, best = height, coords
            result = _skyline(sizes, width, gap, variant, profile.copy(), length)
            if result:
                length, best = result
    best.update(pinned)
    return tuple(best[i] for i in range(len(sizes)))
