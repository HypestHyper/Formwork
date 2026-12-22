"""Group ruled lines into tables and work out their cells, including cells that span several rows or columns."""

from __future__ import annotations

from dataclasses import dataclass, field

from .lines import Seg

TOL = 7           # px: how far apart two rules can be and still count as one line / touching
EDGE_COVER = 0.6  # fraction of a cell edge that must be ruled for the edge to exist
MIN_CELLS = 2


@dataclass
class GridCell:
    r1: int
    c1: int
    r2: int  # inclusive
    c2: int
    box: tuple[int, int, int, int]  # x1, y1, x2, y2 in pixels

    @property
    def rows(self) -> int:
        return self.r2 - self.r1 + 1

    @property
    def cols(self) -> int:
        return self.c2 - self.c1 + 1


@dataclass
class Grid:
    xs: list[int]
    ys: list[int]
    cells: list[GridCell] = field(default_factory=list)

    @property
    def box(self) -> tuple[int, int, int, int]:
        return (self.xs[0], self.ys[0], self.xs[-1], self.ys[-1])

    @property
    def nrows(self) -> int:
        return len(self.ys) - 1

    @property
    def ncols(self) -> int:
        return len(self.xs) - 1


def _cluster(values: list[float], tol: float = TOL) -> list[int]:
    out: list[list[float]] = []
    for v in sorted(values):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [round(sum(g) / len(g)) for g in out]


def _covered(segs: list[Seg], pos: int, a: int, b: int) -> bool:
    """Is the stretch a..b of the line at `pos` mostly ruled?"""
    spans = sorted((max(s.a, a), min(s.b, b)) for s in segs if abs(s.pos - pos) <= TOL and s.b > a and s.a < b)
    total, end = 0, a
    for s, e in spans:
        s = max(s, end)
        if e > s:
            total += e - s
            end = e
    return total >= EDGE_COVER * (b - a)


def find_tables(h: list[Seg], v: list[Seg]) -> list[Grid]:
    parent = list(range(len(h) + len(v)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, hs in enumerate(h):
        for j, vs in enumerate(v):
            if hs.a - TOL <= vs.pos <= hs.b + TOL and vs.a - TOL <= hs.pos <= vs.b + TOL:
                parent[find(i)] = find(len(h) + j)
    groups: dict[int, tuple[list[Seg], list[Seg]]] = {}
    for i, s in enumerate(h):
        groups.setdefault(find(i), ([], []))[0].append(s)
    for j, s in enumerate(v):
        groups.setdefault(find(len(h) + j), ([], []))[1].append(s)

    grids = []
    for hs, vs in groups.values():
        if len(hs) < 2 or len(vs) < 2:
            continue
        ys, xs = _cluster([s.pos for s in hs]), _cluster([s.pos for s in vs])
        if len(ys) < 2 or len(xs) < 2:
            continue
        # A border that is too faint to detect: the horizontal rules still show where the table really ends.
        left, right = min(s.a for s in hs), max(s.b for s in hs)
        if right - xs[-1] > 40 and len(hs) >= 3:
            xs.append(right)
        if xs[0] - left > 40 and len(hs) >= 3:
            xs.insert(0, left)
        grid = _build(xs, ys, hs, vs)
        if len(grid.cells) >= MIN_CELLS:
            grids.append(grid)
    return sorted(grids, key=lambda g: (g.ys[0], g.xs[0]))


def _build(xs: list[int], ys: list[int], hs: list[Seg], vs: list[Seg]) -> Grid:
    nr, nc = len(ys) - 1, len(xs) - 1
    group = {(i, j): (i, j) for i in range(nr) for j in range(nc)}

    def root(k):
        while group[k] != k:
            group[k] = group[group[k]]
            k = group[k]
        return k

    def union(a, b):
        group[root(a)] = root(b)

    for i in range(nr):
        for j in range(nc):
            if j + 1 < nc and not _covered(vs, xs[j + 1], ys[i], ys[i + 1]):
                union((i, j), (i, j + 1))        # no rule between these two cells: they are one
            if i + 1 < nr and not _covered(hs, ys[i + 1], xs[j], xs[j + 1]):
                union((i, j), (i + 1, j))

    members: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for k in group:
        members.setdefault(root(k), []).append(k)
    cells = []
    for ms in members.values():
        r1, r2 = min(m[0] for m in ms), max(m[0] for m in ms)
        c1, c2 = min(m[1] for m in ms), max(m[1] for m in ms)
        if len(ms) != (r2 - r1 + 1) * (c2 - c1 + 1):  # not a rectangle (a stray gap): keep the cells separate
            for (i, j) in ms:
                cells.append(GridCell(i, j, i, j, (xs[j], ys[i], xs[j + 1], ys[i + 1])))
            continue
        cells.append(GridCell(r1, c1, r2, c2, (xs[c1], ys[r1], xs[c2 + 1], ys[r2 + 1])))
    cells.sort(key=lambda c: (c.r1, c.c1))
    return Grid(xs, ys, cells)
