#!/usr/bin/env python3
"""
city_brick.py — 把 OSM 量體擠出成「紅磚外牆」的 3D 城市模型。

與 city3d.py 的差別：牆面帶 UV 並貼上真實紅磚材質（PBR），屋頂另外用
水泥灰材質，輸出成內嵌貼圖的 GLB（單檔即可在任何軟體開啟）。

材質來源：ambientCG.com，CC0 公眾領域，可商用、免標示。
  Bricks051 — 清水紅磚，實體尺寸 1.25 × 1.25 m
  Bricks042 — 風化舊磚

用法：
  python3 src/fetch_textures.py          # 先取得 1K 貼圖
  python3 src/city_brick.py --tex Bricks051 --out out/ncku_brick
"""

import argparse
import json
import os

import numpy as np
import trimesh
from PIL import Image
from mapbox_earcut import triangulate_float32
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union
from trimesh.visual.material import PBRMaterial
from trimesh.visual import TextureVisuals

HMIN, HMAX = 3.0, 30.0
TEX_SIZE = {"Bricks051": 1.25, "Bricks042": 1.50}   # 貼圖實體邊長（公尺）


# --------------------------------------------------------------------------
# 高度模型（與 city3d.py 相同）
# --------------------------------------------------------------------------

def sample_heights(n, rng, pdf="lognormal", median=10.0, sigma=0.55,
                   mean=11.0, sd=6.0, floor=None):
    out = np.empty(0)
    while len(out) < n:
        m = (n - len(out)) * 3 + 32
        if pdf == "lognormal":
            v = rng.lognormal(np.log(median), sigma, m)
        elif pdf == "uniform":
            v = rng.uniform(HMIN, HMAX, m)
        else:
            v = rng.normal(mean, sd, m)
        out = np.concatenate([out, v[(v >= HMIN) & (v <= HMAX)]])
    h = out[:n]
    if floor:
        h = np.clip(np.round(h / floor) * floor, HMIN, HMAX)
    return h


# --------------------------------------------------------------------------
# 帶 UV 的擠出
# --------------------------------------------------------------------------

def clean_ring(ring):
    """去掉重複點並確保逆時針。"""
    pts = [ring[0]]
    for p in ring[1:]:
        if abs(p[0] - pts[-1][0]) > 1e-6 or abs(p[1] - pts[-1][1]) > 1e-6:
            pts.append(p)
    if len(pts) > 1 and abs(pts[0][0] - pts[-1][0]) < 1e-6 \
            and abs(pts[0][1] - pts[-1][1]) < 1e-6:
        pts.pop()
    if len(pts) < 3:
        return None
    a = 0.0
    for i in range(len(pts)):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % len(pts)]
        a += x0 * y1 - x1 * y0
    if a < 0:
        pts.reverse()
    return np.asarray(pts, dtype=np.float64)


def build_walls(blds, heights, tile):
    """所有建築的側牆：四邊形 + 依實際公尺換算的 UV。"""
    V, F, UV = [], [], []
    n = 0
    for b, h in zip(blds, heights):
        ring = clean_ring(b["ring"])
        if ring is None:
            continue
        u = 0.0
        for i in range(len(ring)):
            x0, y0 = ring[i]
            x1, y1 = ring[(i + 1) % len(ring)]
            seg = float(np.hypot(x1 - x0, y1 - y0))
            if seg < 1e-4:
                continue
            u0, u1 = u / tile, (u + seg) / tile
            v1 = h / tile
            V += [[x0, y0, 0.0], [x1, y1, 0.0], [x1, y1, h], [x0, y0, h]]
            UV += [[u0, 0.0], [u1, 0.0], [u1, v1], [u0, v1]]
            F += [[n, n + 1, n + 2], [n, n + 2, n + 3]]
            n += 4
            u += seg
    return (np.asarray(V, np.float64), np.asarray(F, np.int64),
            np.asarray(UV, np.float64))


def build_roofs(blds, heights):
    """屋頂平面（earcut 三角化）。"""
    V, F = [], []
    n = 0
    for b, h in zip(blds, heights):
        ring = clean_ring(b["ring"])
        if ring is None:
            continue
        try:
            tri = triangulate_float32(ring.astype(np.float32),
                                      np.array([len(ring)], dtype=np.uint32))
        except Exception:
            continue
        if len(tri) < 3:
            continue
        V += [[p[0], p[1], h] for p in ring]
        F += (np.asarray(tri, np.int64).reshape(-1, 3) + n).tolist()
        n += len(ring)
    return np.asarray(V, np.float64), np.asarray(F, np.int64)


def road_slab(roads, thick=0.18):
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
    parts = [trimesh.creation.extrude_polygon(g, thick)
             for g in geoms if g.area >= 5]
    return trimesh.util.concatenate(parts) if parts else None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--in", dest="src", default="data/ncku_osm.json")
    p.add_argument("--out", default="out/ncku_brick")
    p.add_argument("--tex", default="Bricks051", choices=list(TEX_SIZE))
    p.add_argument("--tex-dir", default="textures/full")
    p.add_argument("--tile", type=float, default=0.0,
                   help="貼圖實體邊長 m（0 = 用材質的實測尺寸）")
    p.add_argument("--pdf", default="lognormal",
                   choices=("lognormal", "uniform", "normal"))
    p.add_argument("--median", type=float, default=10.0)
    p.add_argument("--sigma", type=float, default=0.55)
    p.add_argument("--floor", type=float, default=0.0)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--no-roads", action="store_true")
    a = p.parse_args()

    tile = a.tile or TEX_SIZE[a.tex]
    data = json.load(open(a.src))
    blds, roads = data["buildings"], data["roads"]

    # 裁切到設定範圍
    W2, H2 = data["meta"]["width"] / 2, data["meta"]["height"] / 2
    blds = [b for b in blds
            if abs(np.mean([q[0] for q in b["ring"]])) <= W2
            and abs(np.mean([q[1] for q in b["ring"]])) <= H2]
    box = Polygon([(-W2, -H2), (W2, -H2), (W2, H2), (-W2, H2)])
    cl = []
    for r in roads:
        if len(r["line"]) < 2:
            continue
        g = LineString(r["line"]).intersection(box)
        if g.is_empty:
            continue
        for s in (g.geoms if g.geom_type == "MultiLineString" else [g]):
            if s.geom_type == "LineString" and s.length >= 1:
                cl.append({"line": list(s.coords), "w": r["w"]})
    roads = cl

    # 高度
    rng = np.random.default_rng(a.seed)
    smp = sample_heights(len(blds), rng, a.pdf, a.median, a.sigma,
                         floor=a.floor or None)
    heights, n_osm = [], 0
    for b, s in zip(blds, smp):
        if b["osm_h"]:
            heights.append(float(np.clip(b["osm_h"], HMIN, HMAX))); n_osm += 1
        else:
            heights.append(float(s))
    heights = np.array(heights)
    print(f"建築       : {len(blds):,} 棟（OSM 實測 {n_osm:,}）")
    print(f"高度       : 中位 {np.median(heights):.1f} m ·"
          f" P90 {np.percentile(heights,90):.1f} m")

    # ---- 牆面（貼紅磚） ----
    V, F, UV = build_walls(blds, heights, tile)
    walls = trimesh.Trimesh(vertices=V, faces=F, process=False)
    d = os.path.join(a.tex_dir, a.tex)
    color = Image.open(f"{d}/{a.tex}_1K-JPG_Color.jpg").convert("RGB")
    try:
        normal = Image.open(f"{d}/{a.tex}_1K-JPG_NormalGL.jpg").convert("RGB")
    except Exception:
        normal = None
    mat = PBRMaterial(name=f"brick_{a.tex}", baseColorTexture=color,
                      normalTexture=normal, metallicFactor=0.0,
                      roughnessFactor=0.92)
    walls.visual = TextureVisuals(uv=UV, material=mat)
    print(f"牆面       : {len(F):,} 面 · 貼圖 {a.tex}"
          f" {color.size[0]}×{color.size[1]}，實體 {tile:.2f} m/tile")

    # ---- 屋頂 / 道路 / 地面 ----
    rv, rf = build_roofs(blds, heights)
    roofs = trimesh.Trimesh(vertices=rv, faces=rf, process=False)
    roofs.visual.face_colors = [104, 99, 92, 255]        # 水泥屋頂
    print(f"屋頂       : {len(rf):,} 面")

    scene = trimesh.Scene()
    scene.add_geometry(walls, geom_name="walls_brick")
    scene.add_geometry(roofs, geom_name="roofs")

    if not a.no_roads:
        rs = road_slab(roads)
        if rs is not None:
            rs.visual.face_colors = [104, 110, 122, 255]
            scene.add_geometry(rs, geom_name="roads")
            print(f"道路       : {len(roads):,} 段 → {len(rs.faces):,} 面")

    g = trimesh.creation.box(extents=(2 * W2, 2 * H2, 0.4))
    g.apply_translation((0, 0, -0.2))
    g.visual.face_colors = [58, 62, 70, 255]
    scene.add_geometry(g, geom_name="ground")

    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    glb = f"{a.out}.glb"
    scene.export(glb)
    print(f"輸出       : {glb}  ({os.path.getsize(glb)/1048576:.2f} MB，含內嵌貼圖)")

    obj = f"{a.out}.obj"
    try:
        scene.export(obj)
        print(f"輸出       : {obj}  (+ .mtl + 貼圖檔)")
    except Exception as exc:
        print(f"OBJ 略過   : {type(exc).__name__}")


if __name__ == "__main__":
    main()
