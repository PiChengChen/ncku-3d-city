#!/usr/bin/env python3
"""
ground.py — 把 OSM 地表要素轉成檢視器可直接繪製的程序化地表。

輸入  data/ncku_ground_osm.json（osm_fetch.py --ground-out 產生）
輸出  data/ground.json

產生的圖層：
  road    柏油路面（中心線＋路寬，網頁端以帶狀面＋圓角接頭鋪成連續路面）
  pave    人行道、步道、徒步區（地磚）
  area    土地使用面：草地、公園、廣場、停車場、運動場地、水域
  mark    標線，依台灣慣例：
            雙黃實線（分向限制線）  雙向 ≥4 車道
            黃虛線（行車分向線）    雙向 2–3 車道
            白虛線（車道線）4 m 實 6 m 空
            白實線（路面邊線）      路寬 ≥ 9 m 時，留慢車／機車空間
            紅實線（禁止臨時停車）  路口前後 10 m 的路緣
            停止線、機車停等區      號誌路口的進入方向
            停車格線、球場邊線
  zebra   斑馬紋行人穿越道：位置取自 OSM 的 crossing 標記，不自行虛構
  tree    行道樹與公園樹木
  工區    讀 site.json，在挖土機、推土機周圍鋪裸土工區，蓋過路面與標線，工區內不種樹

標線在路口、斑馬線範圍內會被裁掉，跟真實路面一樣停在停止線前。

用法：
  python3 src/ground.py
"""

import argparse
import json
import math
import os
import random

from shapely.geometry import LineString, MultiLineString, Point, Polygon, box
from shapely.ops import unary_union
from shapely.strtree import STRtree

MAIN = {"motorway", "trunk", "primary", "secondary", "tertiary",
        "motorway_link", "trunk_link", "primary_link", "secondary_link",
        "tertiary_link"}
MINOR = {"unclassified", "residential", "living_street"}
CLASS_W = {"motorway": 20, "trunk": 18, "primary": 16, "secondary": 13,
           "tertiary": 10, "unclassified": 7, "residential": 7,
           "living_street": 5, "service": 4.5,
           "motorway_link": 8, "trunk_link": 8, "primary_link": 8,
           "secondary_link": 7, "tertiary_link": 6}
DEF_LANES = {"motorway": 4, "trunk": 4, "primary": 4, "secondary": 4,
             "tertiary": 2}
FOOT_W = {"footway": 2.0, "path": 1.6, "pedestrian": 4.0, "steps": 2.0,
          "cycleway": 2.0, "track": 3.0}

LANE_W = 3.2        # 標準車道寬
SHOULDER = 1.4      # 路面邊線外側留給慢車／機車
DASH = (4.0, 6.0)   # 台灣車道線：4 m 實線、6 m 間隔
ZEBRA_D = 4.0       # 行人穿越道寬度（沿道路方向）


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------

def flat(geom, nd=1):
    """LineString／Polygon 外框 → 扁平座標陣列（0.1 m 精度，省 JSON 空間）。"""
    # shapely 2 的 Polygon 有 coords 屬性但存取會丟例外，不能用 hasattr 判斷
    cs = geom.exterior.coords if geom.geom_type == "Polygon" else geom.coords
    out = []
    for x, y in cs:
        out += [round(x, nd), round(y, nd)]
    return out


def lines_of(g):
    """把各種幾何結果攤平成 LineString 清單。"""
    if g is None or g.is_empty:
        return []
    if g.geom_type == "LineString":
        return [g]
    if g.geom_type in ("MultiLineString", "GeometryCollection"):
        out = []
        for p in g.geoms:
            out += lines_of(p)
        return out
    return []


def polys_of(g):
    if g is None or g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g]
    if g.geom_type in ("MultiPolygon", "GeometryCollection"):
        return [p for p in g.geoms if p.geom_type == "Polygon"]
    return []


def tangent(line, d):
    """在線上弧長 d 處的單位切向量。"""
    L = line.length
    a = line.interpolate(max(0.0, d - 1.0))
    b = line.interpolate(min(L, d + 1.0))
    dx, dy = b.x - a.x, b.y - a.y
    n = math.hypot(dx, dy) or 1.0
    return dx / n, dy / n


def road_width(r):
    if r["width"] and 2.5 <= r["width"] <= 40:
        return r["width"]
    if r["cls"] in MAIN and r["lanes"]:
        sh = SHOULDER if not r["oneway"] else 0.8
        return r["lanes"] * LANE_W + 2 * sh
    return CLASS_W.get(r["cls"], 6)


# ---------------------------------------------------------------------------
# 主程序
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in", dest="src", default="data/ncku_ground_osm.json")
    ap.add_argument("--out", default="data/ground.json")
    ap.add_argument("--site", default="data/site.json",
                    help="工區規劃；存在時在機具周圍鋪裸土工區")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--buildings", default=None,
                    help="建物外框（city3d / lod1_import 輸出，r = 外框）；落在建物內的樹木會移除。"
                         "OSM 的建物比實測少，換成 LOD1 這類完整資料時才需要")
    a = ap.parse_args()
    rng = random.Random(a.seed)

    g = json.load(open(a.src, encoding="utf-8"))
    W2, H2 = g["meta"]["width"] / 2, g["meta"]["height"] / 2
    frame = box(-W2, -H2, W2, H2)

    # ---- 道路 ----
    roads = []
    for r in g["roads"]:
        ln = LineString(r["line"])
        if ln.length < 1 or not ln.intersects(frame.buffer(30)):
            continue
        w = road_width(r)
        lanes = r["lanes"] or DEF_LANES.get(r["cls"], 2)
        roads.append({"line": ln, "w": w, "cls": r["cls"], "lanes": int(lanes),
                      "oneway": r["oneway"],
                      "marked": r["cls"] in MAIN and w >= 6})
    tree = STRtree([r["line"] for r in roads])
    asphalt = unary_union([r["line"].buffer(r["w"] / 2, cap_style=2)
                           for r in roads]).intersection(frame)
    print(f"道路       : {len(roads):,} 段（有標線 {sum(r['marked'] for r in roads):,}）")

    # ---- 路口：至少三個非服務道路的分支才算 ----
    sig_pts = [Point(p) for p in g["signals"]]
    sig_tree = STRtree(sig_pts) if sig_pts else None
    junctions = []
    for jx, jy in g["junctions"]:
        jp = Point(jx, jy)
        if not frame.buffer(20).contains(jp):
            continue
        arms = []
        for i in tree.query(jp.buffer(0.6)):
            r = roads[i]
            if r["cls"] == "service" or r["line"].distance(jp) > 0.6:
                continue
            d0 = r["line"].project(jp)
            for sgn in (1, -1):              # 往線的兩端各一個分支
                d1 = d0 + sgn * 6
                if 0 <= d1 <= r["line"].length:
                    q = r["line"].interpolate(d1)
                    ang = math.atan2(q.y - jy, q.x - jx)
                    if all(abs(math.remainder(ang - b[1], 2 * math.pi)) > 0.45
                           for b in arms):
                        arms.append((i, ang, sgn, d0))
        if len(arms) < 3:
            continue
        signal = bool(sig_tree is not None and any(
            sig_pts[k].distance(jp) < 25 for k in sig_tree.query(jp.buffer(25))))
        junctions.append({"p": jp, "arms": arms, "signal": signal})
    print(f"路口       : {len(junctions):,} 個（號誌 {sum(j['signal'] for j in junctions):,}）")

    # ---- 行人穿越道：只用 OSM 有標的位置 ----
    zebras = []
    zebra_shapes = []

    def add_zebra(cx, cy, ux, uy, L, D=ZEBRA_D):
        """u 為行人行走方向（橫越道路）。"""
        zebras.append([round(cx, 1), round(cy, 1),
                       round(math.atan2(uy, ux), 3), round(L, 1), D])
        vx, vy = -uy, ux                      # 沿道路方向
        hl, hd = L / 2, D / 2
        zebra_shapes.append(Polygon([
            (cx - ux * hl - vx * hd, cy - uy * hl - vy * hd),
            (cx + ux * hl - vx * hd, cy + uy * hl - vy * hd),
            (cx + ux * hl + vx * hd, cy + uy * hl + vy * hd),
            (cx - ux * hl + vx * hd, cy - uy * hl + vy * hd)]))

    cw_lines = []
    for c in g["crossing_ways"]:
        ln = LineString(c)
        cw_lines.append(ln)
        for seg in lines_of(ln.intersection(asphalt)):
            if seg.length < 2.5:
                continue
            (x0, y0), (x1, y1) = seg.coords[0], seg.coords[-1]
            n = seg.length
            add_zebra((x0 + x1) / 2, (y0 + y1) / 2,
                      (x1 - x0) / n, (y1 - y0) / n, n)
    n_way = len(zebras)
    cw_tree = STRtree(cw_lines) if cw_lines else None
    for x, y, kind in g["crossings"]:
        if kind in ("unmarked", "no", "informal"):
            continue
        p = Point(x, y)
        if not frame.contains(p):
            continue
        if cw_tree is not None and any(cw_lines[k].distance(p) < 4
                                       for k in cw_tree.query(p.buffer(4))):
            continue                          # 已經由 crossing way 畫過
        best = None
        for i in tree.query(p.buffer(2.5)):
            dd = roads[i]["line"].distance(p)
            if dd < 2.5 and (best is None or dd < best[0]):
                best = (dd, i)
        if best is None:
            continue
        r = roads[best[1]]
        tx, ty = tangent(r["line"], r["line"].project(p))
        q = r["line"].interpolate(r["line"].project(p))
        add_zebra(q.x, q.y, -ty, tx, r["w"] - 0.4,
                  ZEBRA_D if r["cls"] in MAIN else 3.0)
    print(f"斑馬線     : {len(zebras):,} 處（crossing way {n_way}、crossing 節點 {len(zebras) - n_way}）")
    zebra_tree = STRtree(zebra_shapes) if zebra_shapes else None

    # ---- 每條道路的標線裁切區：路口範圍＋斑馬線＋停止線之前 ----
    clip = [[] for _ in roads]
    red_zone = [[] for _ in roads]
    marks = {k: [] for k in ("wd", "ws", "yd", "ys", "rs", "wt", "st")}

    for j in junctions:
        jp = j["p"]
        widths = {i: roads[i]["w"] for i, *_ in j["arms"]}
        for i, ang, sgn, d0 in j["arms"]:
            r = roads[i]
            other = max([w for k, w in widths.items() if k != i] or [r["w"]])
            R = other / 2 + 0.5
            # 這個分支上最外側的斑馬線
            ux, uy = math.cos(ang), math.sin(ang)
            far = None
            if zebra_tree is not None:
                for k in zebra_tree.query(jp.buffer(R + 14)):
                    cx, cy, _, _, D = zebras[k]
                    along = (cx - jp.x) * ux + (cy - jp.y) * uy
                    if along > 0 and r["line"].distance(Point(cx, cy)) < 2.5:
                        e = along + D / 2
                        far = e if far is None else max(far, e)
            stop_d = None
            if j["signal"] and r["cls"] != "service":
                base = far if far is not None else R
                big = r["marked"] and not r["oneway"] and r["lanes"] >= 4
                box_d = 3.0 if big else 0.0          # 機車停等區深度
                stop_d = base + 0.8 + box_d
                emit_stop(r, d0, sgn, stop_d, box_d, ux, uy, marks)
            cut = stop_d if stop_d else (far + 0.6 if far else R + 0.3)
            clip[i].append(jp.buffer(cut + 0.2))
            red_zone[i].append(jp.buffer(cut + 10))

    # ---- 車道標線與路緣紅線 ----
    for i, r in enumerate(roads):
        ln, w = r["line"], r["w"]
        cut = unary_union(clip[i]) if clip[i] else None
        zcut = None
        if zebra_tree is not None:
            zs = [zebra_shapes[k].buffer(0.6) for k in zebra_tree.query(ln.buffer(w / 2))]
            zcut = unary_union(zs) if zs else None

        def put(kind, off):
            try:
                g_ = ln.offset_curve(off, join_style=2, mitre_limit=3) if off else ln
            except Exception:
                return
            if cut is not None:
                g_ = g_.difference(cut)
            if zcut is not None:
                g_ = g_.difference(zcut)
            g_ = g_.intersection(frame)
            for s in lines_of(g_):
                if s.length >= (2.0 if kind in ("wd", "yd") else 0.8):
                    marks[kind].append(flat(s))

        if r["marked"]:
            half = w / 2
            sh = SHOULDER if w >= 9 else 0.5
            if r["oneway"]:
                n = max(1, r["lanes"])
                lw = (w - 2 * sh) / n
                for k in range(1, n):
                    put("wd", -half + sh + k * lw)
                if sh >= 1.0:
                    put("ws", half - sh)
                    put("ws", -half + sh)
            else:
                n = max(1, r["lanes"] // 2)
                if r["lanes"] >= 4:
                    put("ys", 0.12)
                    put("ys", -0.12)
                else:
                    put("yd", 0)
                lw = (half - sh) / n
                for k in range(1, n):
                    put("wd", k * lw)
                    put("wd", -k * lw)
                if sh >= 1.0:
                    put("ws", half - sh)
                    put("ws", -(half - sh))

        if r["cls"] != "service" and red_zone[i]:
            rz = unary_union(red_zone[i])
            for off in (w / 2 - 0.15, -(w / 2 - 0.15)):
                try:
                    c_ = ln.offset_curve(off, join_style=2, mitre_limit=3)
                except Exception:
                    continue
                c_ = c_.intersection(rz)
                if cut is not None:
                    c_ = c_.difference(cut)
                for s in lines_of(c_.intersection(frame)):
                    if s.length > 1.5:
                        marks["rs"].append(flat(s))

    # ---- 人行道、步道 ----
    pave = []
    for sw in g["sidewalks"]:
        ln = LineString(sw)
        if ln.length > 1 and ln.intersects(frame):
            pave.append([2.4, flat(ln)])
    for f in g["foot"]:
        ln = LineString(f["line"])
        if ln.length > 1 and ln.intersects(frame):
            pave.append([FOOT_W.get(f["cls"], 1.8), flat(ln)])

    # ---- 面要素 ----
    areas, n_stall = [], 0
    park_polys, block_polys = [], []
    for ar in g["areas"]:
        if len(ar["ring"]) < 3:
            continue
        poly = Polygon(ar["ring"])
        if not poly.is_valid:
            poly = poly.buffer(0)
        for p in polys_of(poly.intersection(frame)):
            if p.area < 15:
                continue
            p = p.simplify(0.15)
            kind = ar["kind"]
            style = kind
            if kind == "pitch":
                style = pitch_style(ar.get("sport"), ar.get("surface"))
            areas.append([style, flat(p)])
            if kind == "pitch":
                pitch_lines(p, style, marks)
            elif kind == "track":
                track_lines(p, marks)
            elif kind == "parking":
                n_stall += parking_stalls(p, marks)
            if kind in ("park", "grass"):
                park_polys.append(p)
            if kind in ("pitch", "track", "water", "parking", "plaza"):
                block_polys.append(p)
    print(f"面要素     : {len(areas):,} 個（停車格 {n_stall:,} 格）")

    # ---- 工區：機具作業範圍與土方堆，畫在路面與標線之上 ----
    worksites = build_worksites(a.site)
    for ws in worksites:
        for p in polys_of(ws.intersection(frame)):
            areas.append(["worksite", flat(p.simplify(0.2))])
    if worksites:
        print(f"工區       : {len(worksites)} 處（{sum(w.area for w in worksites):,.0f} m²）")

    # ---- 樹木 ----
    trees = []
    for row in g["tree_rows"]:
        ln = LineString(row)
        if ln.length < 2:
            continue
        n = max(1, int(ln.length // 7))
        for k in range(n + 1):
            q = ln.interpolate(k / n, normalized=True)
            if frame.contains(q):
                trees.append([round(q.x + rng.uniform(-.4, .4), 1),
                              round(q.y + rng.uniform(-.4, .4), 1),
                              round(rng.uniform(0.8, 1.25), 2)])
    for x, y in g["trees"]:
        if frame.contains(Point(x, y)):
            trees.append([x, y, round(rng.uniform(0.9, 1.4), 2)])
    n_osm_tree = len(trees)
    # 公園補植的樹要避開步道、道路與其他場地
    path_zone = unary_union([
        LineString(list(zip(p[1][0::2], p[1][1::2]))).buffer(p[0] / 2 + 1.2)
        for p in pave if len(p[1]) >= 4])
    avoid = unary_union([asphalt, path_zone] + [b.buffer(1) for b in block_polys]
                        + [w.buffer(3) for w in worksites])
    for p in park_polys:
        inner = p.buffer(-1.8)
        if inner.is_empty:
            continue
        x0, y0, x1, y1 = inner.bounds
        step = 9.0
        y = y0
        while y <= y1:
            x = x0
            while x <= x1:
                if rng.random() < 0.55:
                    q = Point(x + rng.uniform(-3, 3), y + rng.uniform(-3, 3))
                    if inner.contains(q) and not avoid.contains(q):
                        trees.append([round(q.x, 1), round(q.y, 1),
                                      round(rng.uniform(0.75, 1.3), 2)])
                x += step
            y += step
    if worksites:                             # 工區已整地，原有樹木也移除
        clear = unary_union([w.buffer(2) for w in worksites])
        before = len(trees)
        keep = [t for t in trees[:n_osm_tree] if not clear.contains(Point(t[0], t[1]))]
        n_cut = n_osm_tree - len(keep)
        trees = keep + trees[n_osm_tree:]
        n_osm_tree = len(keep)
        if n_cut:
            print(f"           : 工區內移除 OSM 樹木 {n_cut} 棵")
    if a.buildings:                           # 樹不可以長在屋子裡（會從低矮屋頂穿出來）
        bl = [Polygon(b["r"], b.get("k", [])).buffer(0)
              for b in json.load(open(a.buildings, encoding="utf-8"))["buildings"]]
        btree = STRtree(bl)
        def inside(t):
            q = Point(t[0], t[1])
            return any(bl[k].distance(q) < 0.8 for k in btree.query(q.buffer(0.8)))
        osm_keep = [t for t in trees[:n_osm_tree] if not inside(t)]
        new_keep = [t for t in trees[n_osm_tree:] if not inside(t)]
        print(f"建物內樹木 : 移除 {len(trees) - len(osm_keep) - len(new_keep):,} 棵")
        trees = osm_keep + new_keep
        n_osm_tree = len(osm_keep)
    print(f"樹木       : {len(trees):,} 棵（OSM 行道樹與單株 {n_osm_tree}、公園內補植 {len(trees) - n_osm_tree}）")

    out = {
        "road": [[round(r["w"], 1), flat(s)]
                 for r in roads for s in lines_of(r["line"].intersection(frame.buffer(r["w"])))],
        "pave": pave,
        "area": areas,
        "mark": marks,
        "zebra": zebras,
        "tree": trees,
    }
    json.dump(out, open(a.out, "w", encoding="utf-8"), separators=(",", ":"))
    seg = {k: len(v) for k, v in marks.items()}
    print("標線       : " + " · ".join(f"{k} {v:,}" for k, v in seg.items()))
    import os
    print(f"輸出       : {a.out}  ({os.path.getsize(a.out) / 1024:.0f} KB)")


# ---------------------------------------------------------------------------
# 工區
# ---------------------------------------------------------------------------

# 與檢視器裡土方堆的擺放一致：世界座標 (dx, dz) → 資料座標 (x + dx, y − dz)
HEAPS = {"excavator": [(-7, 5), (-10, -3), (5, 8)],
         "bulldozer": [(9, 4), (11, -5)]}


def build_worksites(path):
    """path 可以是 site.json 的路徑，或已讀入的 dict。"""
    if isinstance(path, dict):
        site = path
    elif not path or not os.path.exists(path):
        return []
    else:
        site = json.load(open(path, encoding="utf-8"))
    out = []
    for key, heaps in HEAPS.items():
        m = site.get(key)
        if not m:
            continue
        x, y = m["x"], m["y"]
        parts = [Point(x, y).buffer(11)]               # 機身與挖掘臂作業半徑
        parts += [Point(x + dx, y - dz).buffer(5.5) for dx, dz in heaps]
        if key == "bulldozer":                         # 推土行程 14 m，沿機身正前方
            a = math.radians(m["heading"]) + math.pi / 2
            parts.append(LineString([(x, y), (x + math.cos(a) * 17,
                                              y + math.sin(a) * 17)]).buffer(6))
        out.append(unary_union(parts).convex_hull.buffer(2.5))
    return out


# ---------------------------------------------------------------------------
# 號誌路口：停止線與機車停等區
# ---------------------------------------------------------------------------

def emit_stop(r, d0, sgn, dist, box_d, ux, uy, marks):
    """在分支上距路口 dist 處畫停止線；車流從遠處駛向路口，停在行進方向右側。"""
    ln, w = r["line"], r["w"]
    d = d0 + sgn * dist
    if not (0 <= d <= ln.length):
        return
    q = ln.interpolate(d)
    vx, vy = -ux, -uy                         # 駛向路口的方向
    rx, ry = vy, -vx                          # 行進方向右手邊（右駕）
    if r["oneway"]:
        tx, ty = tangent(ln, d)
        if r["oneway"] == -1:                 # oneway=-1：車流逆著節點順序
            tx, ty = -tx, -ty
        if tx * vx + ty * vy < 0:             # 單行道且車流往外，沒有進入方向
            return
        a, b = -w / 2 + 0.3, w / 2 - 0.3
    else:
        a, b = 0.25, w / 2 - 0.3
    p0 = (q.x + rx * a, q.y + ry * a)
    p1 = (q.x + rx * b, q.y + ry * b)
    marks["st"].append([round(p0[0], 1), round(p0[1], 1), round(p1[0], 1), round(p1[1], 1)])
    if box_d > 0:                             # 機車停等區：停止線前方的框
        sh = SHOULDER
        a2, b2 = 0.25, w / 2 - sh
        fx, fy = vx * box_d, vy * box_d       # 往路口方向
        c = [(q.x + rx * a2, q.y + ry * a2), (q.x + rx * b2, q.y + ry * b2),
             (q.x + rx * b2 + fx, q.y + ry * b2 + fy),
             (q.x + rx * a2 + fx, q.y + ry * a2 + fy)]
        ring = c + [c[0]]
        marks["wt"].append([round(v, 1) for pt in ring for v in pt])


# ---------------------------------------------------------------------------
# 運動場地、跑道、停車場
# ---------------------------------------------------------------------------

def pitch_style(sport, surface):
    s = (sport or "").split(";")[0]
    if s == "tennis":
        return "tennis"
    if s in ("basketball", "volleyball", "badminton"):
        return "court"
    if s in ("soccer", "rugby_union", "american_football", "rugby", "football"):
        return "field"
    if s in ("baseball", "softball"):
        return "baseball"
    if s == "athletics":
        return "track"
    return "pitch"


def axes(p):
    """最小外接矩形的長軸、短軸方向與長度。"""
    r = p.minimum_rotated_rectangle
    c = list(r.exterior.coords)[:4]
    e1 = (c[1][0] - c[0][0], c[1][1] - c[0][1])
    e2 = (c[2][0] - c[1][0], c[2][1] - c[1][1])
    l1, l2 = math.hypot(*e1), math.hypot(*e2)
    if l1 < l2:
        e1, e2, l1, l2 = e2, e1, l2, l1
    u = (e1[0] / l1, e1[1] / l1) if l1 else (1, 0)
    v = (e2[0] / l2, e2[1] / l2) if l2 else (0, 1)
    ctr = r.centroid
    return ctr, u, v, l1, l2


def pitch_lines(p, style, marks):
    inner = p.buffer(-1.2 if style != "tennis" else -3.0)
    for q in polys_of(inner):
        if q.area > 30:
            marks["wt"].append(flat(q))
    ctr, u, v, L, Wd = axes(p)
    if L < 12:
        return
    hw = Wd / 2 - (1.2 if style != "tennis" else 3.0)
    if hw <= 1:
        return
    # 中線（網子或半場線）橫越短軸
    a = (ctr.x - v[0] * hw, ctr.y - v[1] * hw)
    b = (ctr.x + v[0] * hw, ctr.y + v[1] * hw)
    marks["wt"].append([round(a[0], 1), round(a[1], 1), round(b[0], 1), round(b[1], 1)])
    if style in ("field", "court") and Wd > 8:
        rad = 9.15 if style == "field" else 1.8
        rad = min(rad, hw * 0.6)
        marks["wt"].append(flat(ctr.buffer(rad, 16).exterior))


def track_lines(p, marks):
    for k in range(1, 7):
        for q in polys_of(p.buffer(-1.22 * k)):
            if q.area > 50:
                marks["wt"].append(flat(q))


def parking_stalls(p, marks):
    """在停車場面內畫雙排停車格：格 2.5 × 5 m，車道 6 m。"""
    if p.area < 120 or p.area > 60000:
        return 0
    ctr, u, v, L, Wd = axes(p)
    if Wd < 5.5:
        return 0
    inner = p.buffer(-0.8)
    if inner.is_empty:
        return 0
    rows, y = [], -Wd / 2 + 0.8
    pattern = [("s", 5), ("a", 6), ("s", 5)]
    k = 0
    while True:
        kind, dep = pattern[k % 3]
        if y + dep > Wd / 2 - 0.5:
            break
        if kind == "s":
            rows.append((y, y + dep))
        y += dep
        k += 1
    n = 0
    for y0, y1 in rows:
        x = -L / 2 + 0.8
        while x <= L / 2 - 0.8:
            a = (ctr.x + u[0] * x + v[0] * y0, ctr.y + u[1] * x + v[1] * y0)
            b = (ctr.x + u[0] * x + v[0] * y1, ctr.y + u[1] * x + v[1] * y1)
            seg = LineString([a, b]).intersection(inner)
            for s in lines_of(seg):
                if s.length > 3.5:
                    marks["wt"].append(flat(s))
                    n += 1
            x += 2.5
    return n


if __name__ == "__main__":
    main()
