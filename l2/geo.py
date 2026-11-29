"""L2J geodata (.l2j) and pathfinding — a port of the public Mobius GeoEngine logic.

Format (geoengine/geodata/*): a region is 256×256 blocks, a block is 8×8 cells of 16 units.
Block type (byte): 0 — flat (short height, all sides open), 1 — complex
(64 shorts: height = (v & 0xFFF0) >> 1, NSWE flags = v & 0xF), 2 — multilayer
(per cell: a byte with the layer count, then layers as shorts in the same encoding).
File XX_YY.l2j: XX = (worldX + 655360) // 32768, YY = (worldY + 589824) // 32768.
Sides: E = x+1, W = x−1, S = y+1, N = y−1.

Why our own: the server's A* is capped at 7000 iterations and gives up near houses and cliffs,
so we compute the full path up front and lead the server along short segments.
"""

from __future__ import annotations

import heapq
import math
import struct
from array import array
from pathlib import Path

WORLD_MIN_X = -655360
WORLD_MIN_Y = -589824
CELL = 16
REGION_CELLS = 2048
BLOCKS = 256
E, W, S, N = 1, 2, 4, 8
ALL = E | W | S | N
Z_STEP = 48  # height difference between adjacent cells; more — wall/cliff


def geo_xy(x: float, y: float) -> tuple[int, int]:
    return (int(x) - WORLD_MIN_X) // CELL, (int(y) - WORLD_MIN_Y) // CELL


def world_xy(gx: int, gy: int) -> tuple[int, int]:
    return gx * CELL + WORLD_MIN_X + CELL // 2, gy * CELL + WORLD_MIN_Y + CELL // 2


class Region:
    __slots__ = ("data", "types", "offsets", "_ml")

    def __init__(self, data: bytes) -> None:
        self.data = data
        n = BLOCKS * BLOCKS
        self.types = bytearray(n)
        self.offsets = array("I", bytes(4 * n))  # not list[int]: 65536 int objects ≈ 2.4 MB per region
        self._ml: dict[int, array] = {}
        pos = 0
        for b in range(n):
            t = data[pos]
            self.types[b] = t
            self.offsets[b] = pos + 1
            if t == 0:
                pos += 3
            elif t == 1:
                pos += 1 + 128
            elif t == 2:
                p = pos + 1
                for _ in range(64):
                    p += 1 + data[p] * 2
                pos = p
            else:
                raise ValueError(f"unknown block type {t} at offset {pos}")

    def _ml_offsets(self, block: int) -> array:
        offs = self._ml.get(block)
        if offs is None:
            offs = array("I")
            p = self.offsets[block]
            for _ in range(64):
                offs.append(p)
                p += 1 + self.data[p] * 2
            self._ml[block] = offs
        return offs

    def cell(self, cx: int, cy: int, z: int) -> tuple[int, int]:
        """(height, NSWE) of the cell layer closest to z (cx, cy — inside the region)."""
        block = (cx // 8) * BLOCKS + (cy // 8)
        t = self.types[block]
        off = self.offsets[block]
        if t == 0:
            return struct.unpack_from("<h", self.data, off)[0], ALL
        local = (cx % 8) * 8 + (cy % 8)
        if t == 1:
            v = struct.unpack_from("<h", self.data, off + local * 2)[0]
            return (v & 0xFFF0) >> 1 if v >= 0 else ((v & 0xFFF0) - 0x10000) >> 1, v & 0xF
        p = self._ml_offsets(block)[local]
        layers = self.data[p]
        best_h, best_n, best_d = 0, 0, None
        for i in range(layers):
            v = struct.unpack_from("<h", self.data, p + 1 + i * 2)[0]
            h = ((v & 0xFFF0) - (0x10000 if v < 0 else 0)) >> 1
            d = abs(h - z)
            if best_d is None or d < best_d:
                best_h, best_n, best_d = h, v & 0xF, d
        return best_h, best_n


class GeoData:
    _shared: dict[str, "GeoData"] = {}

    @classmethod
    def shared(cls, root: str | Path) -> "GeoData":
        """One instance per path: 20 bots in a process share loaded regions."""
        key = str(Path(root).resolve())
        if key not in cls._shared:
            cls._shared[key] = cls(root)
        return cls._shared[key]

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.regions: dict[tuple[int, int], Region | None] = {}

    def available(self) -> bool:
        return self.root.is_dir() and any(self.root.glob("*.l2j"))

    def _region(self, gx: int, gy: int) -> Region | None:
        key = (gx // REGION_CELLS + 0, gy // REGION_CELLS + 0)
        if key not in self.regions:
            f = self.root / f"{key[0]}_{key[1]}.l2j"
            self.regions[key] = Region(f.read_bytes()) if f.exists() else None
        return self.regions[key]

    def cell(self, gx: int, gy: int, z: int) -> tuple[int, int] | None:
        r = self._region(gx, gy)
        if r is None:
            return None
        return r.cell(gx % REGION_CELLS, gy % REGION_CELLS, z)

    def height(self, x: float, y: float, z: float) -> int:
        gx, gy = geo_xy(x, y)
        c = self.cell(gx, gy, int(z))
        return c[0] if c else int(z)

    # --- passability ---------------------------------------------------------------

    def step_ok(self, gx: int, gy: int, z: int, dx: int, dy: int) -> int | None:
        """Whether one can step from (gx, gy, z) to the neighboring cell; returns its height."""
        c = self.cell(gx, gy, z)
        if c is None:
            return None
        nswe = c[1]
        if dx and dy:
            need = (E if dx > 0 else W) | (S if dy > 0 else N)
            if nswe & need != need:
                return None
            # Diagonal: both intermediate steps must be passable as well.
            za = self.step_ok(gx, gy, z, dx, 0)
            zb = self.step_ok(gx, gy, z, 0, dy)
            if za is None or zb is None:
                return None
            if self.step_ok(gx + dx, gy, za, 0, dy) is None or self.step_ok(gx, gy + dy, zb, dx, 0) is None:
                return None
        else:
            need = E if dx > 0 else W if dx < 0 else S if dy > 0 else N
            if not nswe & need:
                return None
        n = self.cell(gx + dx, gy + dy, z)
        if n is None or abs(n[0] - z) > Z_STEP:
            return None
        return n[0]

    def line_ok(self, a, b) -> bool:
        """Straight passage between world points cell by cell (like GridLineIterator2D + NSWE)."""
        gx, gy = geo_xy(a[0], a[1])
        tx, ty = geo_xy(b[0], b[1])
        z = self.height(a[0], a[1], a[2])
        dx, dy = abs(tx - gx), abs(ty - gy)
        sx, sy = (1 if tx > gx else -1), (1 if ty > gy else -1)
        err = dx - dy
        while (gx, gy) != (tx, ty):
            e2 = 2 * err
            mx = my = 0
            if e2 > -dy:
                err -= dy
                mx = sx
            if e2 < dx:
                err += dx
                my = sy
            nz = self.step_ok(gx, gy, z, mx, my)
            if nz is None:
                return False
            gx, gy, z = gx + mx, gy + my, nz
        return True

    # --- pathfinding -------------------------------------------------------------------

    def find_path(self, a, b, max_nodes: int = 250_000, weight: float = 1.6,
                  goal_radius: int = 6) -> list[tuple[int, int, int]] | None:
        """Weighted A* over cells (8 directions, walls cost more). Path in world points, smoothed.

        The goal counts within goal_radius cells: NPCs often stand on a blocked cell
        (a counter, a wall), and one only needs to get within talking distance."""
        sx, sy = geo_xy(a[0], a[1])
        tx, ty = geo_xy(b[0], b[1])
        sz = self.height(a[0], a[1], a[2])
        tz = self.height(b[0], b[1], b[2])
        if self.cell(sx, sy, sz) is None:
            return None
        sx, sy, sz = self._free_start(sx, sy, int(a[2]))

        def h(x, y):
            dx, dy = abs(x - tx), abs(y - ty)
            return (max(dx, dy) * 10 + min(dx, dy) * 4) * weight

        start = (sx, sy)
        openq = [(h(sx, sy), 0, sx, sy, sz)]
        g = {start: 0}
        came: dict[tuple[int, int], tuple[int, int]] = {}
        zs = {start: sz}
        dirs = ((1, 0, 10), (-1, 0, 10), (0, 1, 10), (0, -1, 10), (1, 1, 14), (1, -1, 14), (-1, 1, 14), (-1, -1, 14))
        expanded = 0
        extra = getattr(self, "cell_cost", None)  # extra cost of stepping into a cell (e.g. water, set by bot logic)
        best = (h(sx, sy), start)
        while openq:
            _, gc, x, y, z = heapq.heappop(openq)
            if gc > g.get((x, y), 1 << 60):
                continue
            hx = h(x, y)
            if hx < best[0]:
                best = (hx, (x, y))
            if abs(x - tx) <= goal_radius and abs(y - ty) <= goal_radius:
                return self._finish(came, zs, (x, y), b if abs(x - tx) <= 1 and abs(y - ty) <= 1 else None)
            expanded += 1
            if expanded > max_nodes:
                return None
            c = self.cell(x, y, z)
            wall = c is not None and c[1] != ALL
            for dx, dy, cost in dirs:
                nz = self.step_ok(x, y, z, dx, dy)
                if nz is None:
                    continue
                nk = (x + dx, y + dy)
                ng = gc + cost + (8 if wall else 0)
                if extra is not None:
                    ng += extra(nk[0], nk[1], nz)
                if ng < g.get(nk, 1 << 60):
                    g[nk] = ng
                    came[nk] = (x, y)
                    zs[nk] = nz
                    heapq.heappush(openq, (ng + h(*nk), ng, nk[0], nk[1], nz))
        return None

    def _free_start(self, gx: int, gy: int, z: int, radius: int = 16):
        """If no step is possible from the start cell (the bot is pressed against a counter/wall),
        start from the nearest cell at the same height that has steps available."""
        dirs = ((1, 0), (-1, 0), (0, 1), (0, -1))
        c0 = self.cell(gx, gy, z)
        if c0 is not None and abs(c0[0] - z) <= Z_STEP and                 any(self.step_ok(gx, gy, c0[0], dx, dy) is not None for dx, dy in dirs):
            return gx, gy, c0[0]
        for r in range(1, radius + 1):
            for dx in range(-r, r + 1):
                for dy in (-r, r) if abs(dx) != r else range(-r, r + 1):
                    c = self.cell(gx + dx, gy + dy, z)
                    if c is None or abs(c[0] - z) > Z_STEP:
                        continue
                    if any(self.step_ok(gx + dx, gy + dy, c[0], ex, ey) is not None for ex, ey in dirs):
                        return gx + dx, gy + dy, c[0]
        return gx, gy, (c0[0] if c0 else z)

    def _finish(self, came, zs, end, goal) -> list[tuple[int, int, int]]:
        cells = [end]
        while cells[-1] in came:
            cells.append(came[cells[-1]])
        cells.reverse()
        pts = [(*world_xy(cx, cy), zs[(cx, cy)]) for cx, cy in cells]
        if goal is not None:
            pts.append((int(goal[0]), int(goal[1]), self.height(goal[0], goal[1], goal[2])))
        return self.smooth(pts)

    def smooth(self, pts: list, max_leg: float = 1800) -> list:
        """Keep only turning points: from the current one, go to the farthest visible one."""
        if len(pts) <= 2:
            return pts
        out = [pts[0]]
        i = 0
        while i < len(pts) - 1:
            j = len(pts) - 1
            # Cap the leg length and look for the farthest point with a straight passage.
            while j > i + 1 and (math.hypot(pts[j][0] - pts[i][0], pts[j][1] - pts[i][1]) > max_leg
                                 or not self.line_ok(pts[i], pts[j])):
                j -= 1
            out.append(pts[j])
            i = j
        return out
