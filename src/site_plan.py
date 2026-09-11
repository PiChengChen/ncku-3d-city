#!/usr/bin/env python3
"""
site_plan.py — 在路網上挑選工程機具的位置與卡車行駛路線。

規則：
  · 機具必須緊鄰道路（距路緣 3–12 m），且周圍留有淨空（不壓到建築）
  · 兩台機具彼此至少相距 400 m，分屬不同工區
  · 卡車路線取範圍內最長且夠直的一條道路，來回行駛

輸出 data/site.json 供 3D 檢視器讀取。
"""

import argparse
import json
import math

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

CLEAR = 26.0          # 機具周圍需要的淨空半徑（公尺）
OFFSET = 9.0          # 距道路中心線的側向距離
MIN_SEP = 400.0       # 兩台機具最小間距


def main():
    global CLEAR, OFFSET, MIN_SEP
    p = argparse.ArgumentParser(description="工程機具選址與卡車路線規劃")
    p.add_argument("--in", dest="src", default="data/ncku_osm.json")
    p.add_argument("--out", default="data/site.json")
    p.add_argument("--clear", type=float, default=CLEAR, help="機具周圍淨空半徑 m")
    p.add_argument("--offset", type=float, default=OFFSET, help="距路中心線側向距離 m")
    p.add_argument("--min-sep", type=float, default=MIN_SEP, help="兩機最小間距 m")
    p.add_argument("--route-clear", type=float, default=22.0,
                   help="機具與卡車路線中心線的最小距離 m")
    args = p.parse_args()
    CLEAR, OFFSET, MIN_SEP = args.clear, args.offset, args.min_sep

    d = json.load(open(args.src))
    W2, H2 = d["meta"]["width"] / 2, d["meta"]["height"] / 2
    box = Polygon([(-W2, -H2), (W2, -H2), (W2, H2), (-W2, H2)]).buffer(-60)

    # 建築佔用區（含 8 m 緩衝，避免機具貼牆）
    polys = []
    for b in d["buildings"]:
        try:
            p = Polygon(b["ring"])
            if not p.is_valid:
                p = p.buffer(0)
            if p.area > 8:
                polys.append(p)
        except Exception:
            pass
    built = unary_union([p.buffer(8) for p in polys])
    print(f"建築佔用區 : {len(polys):,} 棟")

    # 道路
    roads = []
    for r in d["roads"]:
        if r["cls"] in ("footway", "path", "steps", "cycleway"):
            continue
        try:
            g = LineString(r["line"])
        except Exception:
            continue
        if g.length > 60:
            roads.append((g, r["cls"], r["w"]))

    # ---- 卡車路線：最長且直的一條 ----
    best = None
    for g, cls, w in roads:
        if cls not in ("primary", "secondary", "tertiary"):
            continue
        s = g.intersection(box.buffer(50))
        for part in (s.geoms if s.geom_type == "MultiLineString" else [s]):
            if part.geom_type != "LineString" or part.length < 300:
                continue
            a, b = part.coords[0], part.coords[-1]
            straight = math.hypot(b[0] - a[0], b[1] - a[1]) / part.length
            score = part.length * straight
            if best is None or score > best[0]:
                best = (score, part, cls, w)
    route = best[1]
    print(f"卡車路線   : {best[2]} · 長 {route.length:.0f} m · 路寬 {best[3]:.0f} m"
          f" · {len(route.coords)} 個節點")

    # ---- 機具位置：沿道路取樣，找淨空足夠的點 ----
    spots = []
    for g, cls, w in roads:
        if cls in ("service",):
            continue
        n = max(2, int(g.length // 40))
        for k in range(1, n):
            p = g.interpolate(k / n, normalized=True)
            if not box.contains(p):
                continue
            # 路的法向量
            q = g.interpolate(min(1.0, k / n + 0.02), normalized=True)
            dx, dy = q.x - p.x, q.y - p.y
            L = math.hypot(dx, dy)
            if L < 1e-6:
                continue
            dx, dy = dx / L, dy / L
            for side in (1, -1):
                off = OFFSET + w / 2
                c = Point(p.x - dy * off * side, p.y + dx * off * side)
                if built.contains(c) or built.distance(c) < CLEAR:
                    continue
                clearance = built.distance(c)
                spots.append({
                    "x": round(c.x, 1), "y": round(c.y, 1),
                    "heading": round(math.degrees(math.atan2(dy, dx)), 1),
                    "clear": round(clearance, 1), "road": cls,
                    "dist_route": round(route.distance(c), 1),
                })
    spots.sort(key=lambda s: -s["clear"])
    print(f"候選工區   : {len(spots):,} 處（最大淨空 {spots[0]['clear']:.0f} m）")

    # 機具不能站在卡車行經的車道上
    ok = [s for s in spots if s["dist_route"] >= args.route_clear]
    print(f"避開卡車路線後剩 {len(ok):,} 處")

    exc = ok[0]
    bull = None
    for s in ok[1:]:
        if math.hypot(s["x"] - exc["x"], s["y"] - exc["y"]) >= MIN_SEP:
            bull = s
            break
    sep = math.hypot(bull["x"] - exc["x"], bull["y"] - exc["y"])
    print(f"挖土機     : ({exc['x']:.0f}, {exc['y']:.0f}) "
          f"淨空 {exc['clear']:.0f} m · 臨 {exc['road']} 路")
    print(f"推土機     : ({bull['x']:.0f}, {bull['y']:.0f}) "
          f"淨空 {bull['clear']:.0f} m · 臨 {bull['road']} 路")
    print(f"兩機間距   : {sep:.0f} m")

    out = {
        "excavator": exc,
        "bulldozer": bull,
        "route": {
            "line": [[round(x, 1), round(y, 1)] for x, y in route.coords],
            "length": round(route.length, 1),
            "width": best[3],
            "cls": best[2],
        },
    }
    import os
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    json.dump(out, open(args.out, "w"), separators=(",", ":"))
    print(f"輸出       : {args.out}")


if __name__ == "__main__":
    main()
