#!/usr/bin/env python3
"""
site_plan.py — 在路網上挑選工程機具的位置與卡車行駛路線。

規則：
  · 機具必須緊鄰道路（距路緣 3–12 m），且周圍留有淨空（不壓到建築）
  · 兩台機具彼此至少相距 400 m，分屬不同工區
  · 卡車路線取範圍內最長且夠直的一條道路
  · 若該路是單行道，依 OSM 的單行方向建有向路網，找最短的合法回程，
    讓卡車順向開完再繞回起點，形成不需要迴轉的封閉環線；
    雙向道路則維持端點折返

輸出 data/site.json 供 3D 檢視器讀取。
"""

import argparse
import heapq
import json
import math
import os

from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from ground import LANE_W, SHOULDER, build_worksites, road_width

CLEAR = 26.0          # 機具周圍需要的淨空半徑（公尺）
OFFSET = 9.0          # 距道路中心線的側向距離
MIN_SEP = 400.0       # 兩台機具最小間距

# 環線規劃
LOOP_CLS = {"primary", "secondary", "tertiary", "primary_link", "secondary_link",
            "tertiary_link", "unclassified", "residential"}   # 砂石車可走的道路
FILLET_R = 9.0        # 路口轉彎半徑（大型車約 9 m）
EDGE_MARGIN = 15.0    # 環線離圖框至少這麼遠，避免開出資料範圍


def main():
    global CLEAR, OFFSET, MIN_SEP
    p = argparse.ArgumentParser(description="工程機具選址與卡車路線規劃")
    p.add_argument("--in", dest="src", default="data/ncku_osm.json")
    p.add_argument("--out", default="data/site.json")
    p.add_argument("--clear", type=float, default=CLEAR, help="機具周圍淨空半徑 m")
    p.add_argument("--offset", type=float, default=OFFSET, help="距路中心線側向距離 m")
    p.add_argument("--min-sep", type=float, default=MIN_SEP, help="兩機最小間距 m")
    p.add_argument("--buildings", default=None,
                   help="改用另一份建物外框（city3d / lod1_import 的輸出格式，r = 外框），"
                        "例如 data/ncku_city_lod1.json；道路仍取自 --in")
    p.add_argument("--ground-osm", default="data/ncku_ground_osm.json",
                   help="含單行標籤的路網（osm_fetch.py 輸出）；用來規劃單行道環線")
    p.add_argument("--no-loop", action="store_true", help="不規劃環線，一律端點折返")
    p.add_argument("--route-clear", type=float, default=22.0,
                   help="機具與卡車路線中心線的最小距離 m")
    args = p.parse_args()
    CLEAR, OFFSET, MIN_SEP = args.clear, args.offset, args.min_sep

    d = json.load(open(args.src))
    W2, H2 = d["meta"]["width"] / 2, d["meta"]["height"] / 2
    box = Polygon([(-W2, -H2), (W2, -H2), (W2, H2), (-W2, H2)]).buffer(-60)

    # 建築佔用區（含 8 m 緩衝，避免機具貼牆）
    polys = []
    blds = d["buildings"]
    if args.buildings:
        blds = [{"ring": b["r"]} for b in json.load(open(args.buildings, encoding="utf-8"))["buildings"]]
    for b in blds:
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
    if not args.no_loop and os.path.exists(args.ground_osm):
        loop = plan_loop(json.load(open(args.ground_osm, encoding="utf-8")), route, out)
        if loop:
            out["route"].update(loop)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    json.dump(out, open(args.out, "w"), separators=(",", ":"))
    print(f"輸出       : {args.out}")


# ---------------------------------------------------------------------------
# 單行道環線
# ---------------------------------------------------------------------------

def lane_offset(r):
    """靠右行駛時，車輛中心離道路中心線的距離（往行進方向右側）。"""
    w = road_width(r)
    if r["oneway"]:                    # 單行道走最右側車道；車道切分與 ground.py 畫標線的方式一致
        sh = SHOULDER if w >= 9 else 0.5
        n = max(1, r["lanes"] or round((w - 2 * sh) / LANE_W))
        off = w / 2 - sh - (w - 2 * sh) / n / 2
    else:                              # 雙向道走自己那半邊的中間
        off = w / 4 + 0.3
    return max(0.0, min(off, w / 2 - 1.5))


def plan_loop(g, route, site):
    """route 若是單行道，回傳 {loop, line, length, out_len}；否則回傳 None。

    作法：
      1. 依 OSM 的 oneway（1 順、-1 逆、0 雙向）建有向路網，
         排除圖框邊緣、以及穿過工區的路段
      2. 找出路線所屬的單行 way，依合法方向排好節點
      3. 在路線上挑起點 A、終點 B 兩個路口，用 Dijkstra 找 B→A 的最短合法回程，
         權衡「單行段越長越好」與「回程越短越好」
      4. 各路段依自己的路寬往右偏移到車道上，路口以圓弧倒角
    """
    W2, H2 = g["meta"]["width"] / 2, g["meta"]["height"] / 2
    inner = box(-W2 + EDGE_MARGIN, -H2 + EDGE_MARGIN, W2 - EDGE_MARGIN, H2 - EDGE_MARGIN)
    sites = [w.buffer(3) for w in build_worksites(site)]

    key = lambda p: (round(p[0], 2), round(p[1], 2))
    G = {}                                 # 節點 → [(鄰點, 長度, 偏移量)]
    for r in g["roads"]:
        if r["cls"] not in LOOP_CLS or r.get("service"):
            continue
        off = lane_offset(r)
        for a, b in zip(r["line"], r["line"][1:]):
            if not (inner.contains(Point(a)) and inner.contains(Point(b))):
                continue
            seg = LineString([a, b])
            if any(seg.intersects(s) for s in sites):
                continue
            L = math.dist(a, b)
            if r["oneway"] >= 0:
                G.setdefault(key(a), []).append((key(b), L, off))
            if r["oneway"] <= 0:
                G.setdefault(key(b), []).append((key(a), L, off))

    # 2. 路線所屬的單行 way
    way = None
    rb = route.buffer(3)
    for r in g["roads"]:
        if r["oneway"] and rb.intersection(LineString(r["line"])).length > 0.8 * route.length:
            way = r
            break
    if way is None:
        print("卡車路線   : 雙向道路，維持端點折返")
        return None
    nodes = way["line"] if way["oneway"] == 1 else way["line"][::-1]
    nodes = [p for p in nodes if inner.contains(Point(p))]

    deg = {}
    for a, es in G.items():
        deg[a] = deg.get(a, 0) + len(es)
        for b, *_ in es:
            deg[b] = deg.get(b, 0) + 1
    junc = [p for p in nodes if deg.get(key(p), 0) >= 3]   # 有其他路接進來的節點
    if len(junc) < 2:
        print("卡車路線   : 單行道上找不到可轉出的路口，維持端點折返")
        return None

    def dijkstra(src, dst):
        dist, prev, pq = {src: 0.0}, {}, [(0.0, src)]
        while pq:
            d, u = heapq.heappop(pq)
            if u == dst:
                break
            if d > dist[u]:
                continue
            for v, L, _ in G.get(u, []):
                if d + L < dist.get(v, 1e18):
                    dist[v], prev[v] = d + L, u
                    heapq.heappush(pq, (d + L, v))
        if dst not in dist:
            return None, None
        path = [dst]
        while path[-1] != src:
            path.append(prev[path[-1]])
        return dist[dst], path[::-1]

    # 3. 起訖路口：單行段越長越好；回程每多 1 m 扣 0.15 m，
    #    每轉 1 弧度扣 25 m——否則遇到有分隔島的雙幅道路，會為了多開 10 m
    #    而繞著分隔島兜一圈才轉進對向車道
    axis = LineString(nodes)
    best = None
    for i in range(min(4, len(junc))):
        for j in range(len(junc) - 1, max(i, len(junc) - 5), -1):
            d, path = dijkstra(key(junc[j]), key(junc[i]))
            if d is None:
                continue
            out_len = axis.project(Point(junc[j])) - axis.project(Point(junc[i]))
            ib0 = next(k for k, p in enumerate(nodes) if key(p) == key(junc[j]))
            ia0 = next(k for k, p in enumerate(nodes) if key(p) == key(junc[i]))
            seq = [nodes[max(0, ib0 - 1)]] + path + [nodes[min(len(nodes) - 1, ia0 + 1)]]
            score = out_len - 0.15 * d - 25.0 * turning(seq)
            if best is None or score > best[0]:
                best = (score, i, j, out_len, d, path)
    if best is None:
        print("卡車路線   : 單行道沒有合法的回程，維持端點折返")
        return None
    _, i, j, out_len, ret_len, path = best

    ia = next(k for k, p in enumerate(nodes) if key(p) == key(junc[i]))
    ib = next(k for k, p in enumerate(nodes) if key(p) == key(junc[j]))
    way_off = lane_offset(way)
    ring = [key(p) for p in nodes[ia:ib + 1]]
    offs = [way_off] * (len(ring) - 1)
    for a, b in zip(path, path[1:]):
        ring.append(b)
        offs.append(next(o for v, _, o in G[a] if v == b))
    ring.pop()                              # 最後一點回到 A，與第一點重複
    # 去掉共線的中間點，倒角才不會被很短的線段卡住
    pts, po = [], []
    n = len(ring)
    for k in range(n):
        p0, p1, p2 = ring[k - 1], ring[k], ring[(k + 1) % n]
        a1 = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
        a2 = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
        turn = abs((a2 - a1 + math.pi) % (2 * math.pi) - math.pi)
        if turn > math.radians(2) or offs[k - 1] != offs[k]:
            pts.append(p1)
            po.append(offs[k])
    # 偏移後再以 1 m 容差簡化，把路口附近零碎的短線段併掉，倒角才有足夠長度
    ring_o = offset_ring(pts, po)
    simp = LineString(ring_o + [ring_o[0]]).simplify(1.0).coords[:-1]
    line = smooth_ring(fillet(list(simp), FILLET_R))
    total = sum(math.dist(line[k - 1], line[k]) for k in range(len(line)))

    print(f"卡車環線   : 單行道順向 {out_len:.0f} m → 合法回程 {ret_len:.0f} m"
          f"，整圈 {total:.0f} m（{len(line)} 個點）")
    return {
        "loop": True,
        "line": [[round(x, 2), round(y, 2)] for x, y in line],
        "length": round(total, 1),
        "out_len": round(out_len, 1),
    }


def turning(seq, min_seg=4.0):
    """折線的總轉角（弧度）。短於 min_seg 的線段先併掉，避免節點雜訊。"""
    pts = [seq[0]]
    for p in seq[1:]:
        if math.dist(p, pts[-1]) >= min_seg:
            pts.append(p)
    tot = 0.0
    for a, b, c in zip(pts, pts[1:], pts[2:]):
        a1 = math.atan2(b[1] - a[1], b[0] - a[0])
        a2 = math.atan2(c[1] - b[1], c[0] - b[0])
        tot += abs((a2 - a1 + math.pi) % (2 * math.pi) - math.pi)
    return tot


def offset_ring(pts, offs):
    """封閉折線各段往行進方向右側偏移 offs[k]（第 k 段 = pts[k] → pts[k+1]）。"""
    n = len(pts)
    seg = []
    for k in range(n):
        (x0, y0), (x1, y1) = pts[k], pts[(k + 1) % n]
        L = math.hypot(x1 - x0, y1 - y0) or 1.0
        ux, uy = (x1 - x0) / L, (y1 - y0) / L
        rx, ry = uy, -ux                    # 右手邊
        o = offs[k]
        seg.append(((x0 + rx * o, y0 + ry * o), (ux, uy)))
    out = []
    for k in range(n):
        (p, u), (q, v) = seg[k - 1], seg[k]
        cross = u[0] * v[1] - u[1] * v[0]
        if abs(cross) < 1e-3:               # 幾乎共線：取兩條偏移線在頂點處的中點
            bx, by = pts[k]
            ox = (p[0] + u[0] * math.dist(pts[k - 1], pts[k]) + q[0]) / 2
            oy = (p[1] + u[1] * math.dist(pts[k - 1], pts[k]) + q[1]) / 2
            out.append((ox, oy))
            continue
        t = ((q[0] - p[0]) * v[1] - (q[1] - p[1]) * v[0]) / cross
        out.append((p[0] + u[0] * t, p[1] + u[1] * t))
    return out


def smooth_ring(pts, half=6, passes=2):
    """每 1 m 重新取樣後做環狀移動平均，補救路口太近、倒角放不下的急彎。
    直線段不受影響；轉角會被往內收，等效轉彎半徑約放大到 half 公尺以上。"""
    ring = LineString(list(pts) + [pts[0]])
    n = max(8, int(ring.length))
    q = [ring.interpolate(ring.length * k / n) for k in range(n)]
    xs, ys = [p.x for p in q], [p.y for p in q]
    for _ in range(passes):
        w = 2 * half + 1
        xs = [sum(xs[(k + d) % n] for d in range(-half, half + 1)) / w for k in range(n)]
        ys = [sum(ys[(k + d) % n] for d in range(-half, half + 1)) / w for k in range(n)]
    out = LineString(list(zip(xs, ys)) + [(xs[0], ys[0])]).simplify(0.05)
    return list(out.coords)[:-1]


def fillet(pts, r, step=1.5):
    """封閉折線的每個轉角以半徑 r 的圓弧倒角（受相鄰線段長度限制）。"""
    n = len(pts)
    out = []
    for k in range(n):
        p0, p1, p2 = pts[k - 1], pts[k], pts[(k + 1) % n]
        l1, l2 = math.dist(p0, p1), math.dist(p1, p2)
        if l1 < 1e-6 or l2 < 1e-6:
            continue
        u = ((p1[0] - p0[0]) / l1, (p1[1] - p0[1]) / l1)
        v = ((p2[0] - p1[0]) / l2, (p2[1] - p1[1]) / l2)
        turn = math.acos(max(-1.0, min(1.0, u[0] * v[0] + u[1] * v[1])))
        if turn < math.radians(4):
            out.append(p1)
            continue
        cut = min(r * math.tan(turn / 2), l1 * 0.5, l2 * 0.5)
        a = (p1[0] - u[0] * cut, p1[1] - u[1] * cut)
        b = (p1[0] + v[0] * cut, p1[1] + v[1] * cut)
        m = max(2, int(math.ceil(cut * turn / step)))
        for s in range(m + 1):              # 二次貝茲曲線近似圓弧
            t = s / m
            out.append(((1 - t) ** 2 * a[0] + 2 * t * (1 - t) * p1[0] + t * t * b[0],
                        (1 - t) ** 2 * a[1] + 2 * t * (1 - t) * p1[1] + t * t * b[1]))
    return out


if __name__ == "__main__":
    main()
