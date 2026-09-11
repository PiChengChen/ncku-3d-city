#!/usr/bin/env python3
"""
city3d.py — 把 OSM footprint 擠出成 3D 城市量體。

高度來源（--height-mode）：
  mixed   OSM 有標 height / building:levels 就用實測值，其餘用機率模型抽樣（預設）
  random  全部用機率模型抽樣
  osm     只保留 OSM 有標註的建築

機率模型（--pdf）：
  lognormal  截斷對數常態（預設，符合都市建築「多為低層、少數高層」的長尾）
  uniform    3–30 m 均勻分布
  normal     截斷常態

用法：
  python3 src/city3d.py --out out/ncku --json-out data/ncku_city.json
  python3 src/city3d.py --pdf lognormal --median 10 --sigma 0.55 --seed 42
"""

import argparse
import json
import os

import numpy as np
import trimesh
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

HMIN, HMAX = 3.0, 30.0

_STOPS = np.array([
    [ 68,   1,  84], [ 59,  82, 139], [ 33, 145, 140],
    [ 94, 201,  98], [253, 231,  37],
], dtype=float)


def colormap(t):
    t = np.clip(np.atleast_1d(t), 0, 1)
    pos = t * (len(_STOPS) - 1)
    i = np.clip(pos.astype(int), 0, len(_STOPS) - 2)
    f = (pos - i)[:, None]
    rgb = _STOPS[i] * (1 - f) + _STOPS[i + 1] * f
    return np.hstack([rgb, np.full((len(t), 1), 255.0)]).astype(np.uint8)


# --------------------------------------------------------------------------
# 高度機率模型：全部截斷在 [3, 30] m
# --------------------------------------------------------------------------

def sample_heights(n, rng, pdf="lognormal", median=10.0, sigma=0.55,
                   mean=11.0, sd=6.0, floor=None):
    """以拒絕抽樣產生 n 個落在 [HMIN, HMAX] 的高度。"""
    out = np.empty(0)
    while len(out) < n:
        m = (n - len(out)) * 3 + 32
        if pdf == "lognormal":
            v = rng.lognormal(np.log(median), sigma, m)
        elif pdf == "uniform":
            v = rng.uniform(HMIN, HMAX, m)
        elif pdf == "normal":
            v = rng.normal(mean, sd, m)
        else:
            raise ValueError(pdf)
        out = np.concatenate([out, v[(v >= HMIN) & (v <= HMAX)]])
    h = out[:n]
    if floor:                      # 對齊樓層高（例如 3.2 m 一層）
        h = np.clip(np.round(h / floor) * floor, HMIN, HMAX)
    return h


# --------------------------------------------------------------------------
# 幾何
# --------------------------------------------------------------------------

def extrude(ring, h):
    """把一圈平面座標擠出成實體；幾何無效時用 buffer(0) 修補。"""
    poly = Polygon(ring)
    if not poly.is_valid:
        poly = poly.buffer(0)
    if poly.is_empty:
        return None
    if poly.geom_type == "MultiPolygon":
        poly = max(poly.geoms, key=lambda g: g.area)
    if poly.area < 4:
        return None
    try:
        return trimesh.creation.extrude_polygon(poly, float(h))
    except Exception:
        return None


def road_slab(roads, thick=0.18):
    """所有道路中心線依等級 buffer 後聯集，擠出成一片薄板。"""
    bufs = []
    for r in roads:
        if len(r["line"]) < 2:
            continue
        try:
            bufs.append(LineString(r["line"]).buffer(r["w"] / 2, cap_style=2,
                                                     join_style=2))
        except Exception:
            pass
    if not bufs:
        return None
    merged = unary_union(bufs)
    geoms = merged.geoms if merged.geom_type == "MultiPolygon" else [merged]
    parts = []
    for g in geoms:
        if g.area < 5:
            continue
        try:
            parts.append(trimesh.creation.extrude_polygon(g, thick))
        except Exception:
            pass
    return trimesh.util.concatenate(parts) if parts else None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--in", dest="src", default="data/ncku_osm.json")
    p.add_argument("--out", default="out/ncku")
    p.add_argument("--height-mode", choices=("mixed", "random", "osm"),
                   default="mixed")
    p.add_argument("--pdf", choices=("lognormal", "uniform", "normal"),
                   default="lognormal")
    p.add_argument("--median", type=float, default=10.0, help="lognormal 中位數 (m)")
    p.add_argument("--sigma", type=float, default=0.55, help="lognormal 對數標準差")
    p.add_argument("--mean", type=float, default=11.0, help="normal 平均 (m)")
    p.add_argument("--sd", type=float, default=6.0, help="normal 標準差 (m)")
    p.add_argument("--floor", type=float, default=0.0,
                   help="對齊樓層高，例如 3.2；0 表不對齊")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--no-roads", action="store_true")
    p.add_argument("--json-out", default="", help="另存含高度的 JSON 供網頁用")
    a = p.parse_args()

    data = json.load(open(a.src))
    blds, roads = data["buildings"], data["roads"]
    rng = np.random.default_rng(a.seed)

    # ---- 裁切到設定範圍（OSM 的路徑會延伸出框外）----
    W2 = data["meta"]["width"] / 2
    H2 = data["meta"]["height"] / 2
    n0, r0 = len(blds), len(roads)
    blds = [b for b in blds
            if abs(np.mean([p[0] for p in b["ring"]])) <= W2
            and abs(np.mean([p[1] for p in b["ring"]])) <= H2]
    box = Polygon([(-W2, -H2), (W2, -H2), (W2, H2), (-W2, H2)])
    clipped = []
    for r in roads:
        if len(r["line"]) < 2:
            continue
        g = LineString(r["line"]).intersection(box)
        if g.is_empty:
            continue
        segs = g.geoms if g.geom_type == "MultiLineString" else [g]
        for s in segs:
            if s.geom_type != "LineString" or s.length < 1:
                continue
            clipped.append({"line": [[round(x, 2), round(y, 2)]
                                     for x, y in s.coords], "w": r["w"]})
    roads = clipped
    print(f"裁切範圍   : {2*W2:.0f} × {2*H2:.0f} m"
          f"（建築 {n0:,}→{len(blds):,}，道路 {r0:,}→{len(roads):,} 段）")

    # ---- 指派高度 ----
    if a.height_mode == "osm":
        blds = [b for b in blds if b["osm_h"]]
    sampled = sample_heights(len(blds), rng, a.pdf, a.median, a.sigma,
                             a.mean, a.sd, a.floor or None)
    n_osm = 0
    for b, hs in zip(blds, sampled):
        if a.height_mode in ("mixed", "osm") and b["osm_h"]:
            b["h"] = float(np.clip(b["osm_h"], HMIN, HMAX)); n_osm += 1
        else:
            b["h"] = float(hs)

    hs = np.array([b["h"] for b in blds])
    print(f"建築       : {len(blds):,} 棟"
          f"（OSM 實測 {n_osm:,}／模型抽樣 {len(blds)-n_osm:,}）")
    print(f"高度分布   : 中位數 {np.median(hs):.1f} m ·"
          f" 平均 {hs.mean():.1f} m · 範圍 {hs.min():.1f}–{hs.max():.1f} m")
    q = np.percentile(hs, [10, 25, 50, 75, 90])
    print(f"分位數     : P10 {q[0]:.1f} · P25 {q[1]:.1f} · P50 {q[2]:.1f}"
          f" · P75 {q[3]:.1f} · P90 {q[4]:.1f} m")

    # ---- 擠出 ----
    tnorm = np.clip((hs - HMIN) / (HMAX - HMIN), 0, 1)
    cols = colormap(tnorm)
    parts, ok, floor_area, volume = [], 0, 0.0, 0.0
    for b, c in zip(blds, cols):
        m = extrude(b["ring"], b["h"])
        if m is None:
            continue
        m.visual.face_colors = c
        parts.append(m)
        ok += 1
        floor_area += b["area"]
        volume += b["area"] * b["h"]
    print(f"成功擠出   : {ok:,} 棟（跳過 {len(blds)-ok} 棟幾何異常）")
    print(f"總基底面積 : {floor_area/10000:.2f} 公頃 ·"
          f" 總量體 {volume/1e6:.2f} 百萬 m³")

    if not a.no_roads:
        rs = road_slab(roads)
        if rs is not None:
            rs.visual.face_colors = [96, 104, 118, 255]
            parts.append(rs)
            print(f"道路       : {len(roads):,} 段 → 路面板 {len(rs.faces):,} 面")

    w, h = data["meta"]["width"], data["meta"]["height"]
    ground = trimesh.creation.box(extents=(w, h, 0.4))
    ground.apply_translation((0, 0, -0.2))
    ground.visual.face_colors = [30, 34, 42, 255]
    parts.append(ground)

    city = trimesh.util.concatenate(parts)
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    for ext in ("glb", "obj", "stl"):
        f = f"{a.out}.{ext}"
        city.export(f)
        print(f"輸出       : {f}  ({os.path.getsize(f)/1048576:.2f} MB)")
    print(f"總頂點/面數: {len(city.vertices):,} / {len(city.faces):,}")

    if a.json_out:
        slim = {
            "meta": {**data["meta"], "pdf": a.pdf, "seed": a.seed,
                     "height_mode": a.height_mode},
            "buildings": [{"r": b["ring"], "h": round(b["h"], 1),
                           "o": bool(b["osm_h"])} for b in blds],
            "roads": [{"l": r["line"], "w": r["w"]} for r in roads],
        }
        with open(a.json_out, "w") as f:
            json.dump(slim, f, separators=(",", ":"))
        print(f"網頁資料   : {a.json_out}"
              f"  ({os.path.getsize(a.json_out)/1048576:.2f} MB)")


if __name__ == "__main__":
    main()
