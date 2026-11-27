#!/usr/bin/env python3
"""
lod1_import.py — 把內政部國土測繪中心「三維建物模型（LOD1）」換進檢視器。

LOD1 模型每棟都是「平屋頂 + 從地面 0 m 拉到屋頂的直牆」，也就是一個稜柱，
所以只要取出屋頂多邊形（＝建物外框）與高度，就能無損地用現有的擠出流程重建，
磚牆貼圖、垂直誇張、高度配色等功能都照樣能用。

輸入  lod1_extract.py 在本機產生的 ncku_lod1_raw.json
      （每棟：模型原點的本地座標、屋頂三角面、高度與屬性）
輸出  data/ncku_city_lod1.json —— 與 city3d.py 的 --json-out 同格式，
      另加 meta.measured = true，讓檢視器改用實測高度、不再截在 30 m

⚠ 這份資料受國土測繪中心的使用條件約束（只授權使用，不得轉錄、贈與、任意複製），
   輸出檔不可以 commit 進公開 repo；.gitignore 已排除 *_lod1*.json 與 local/。

用法：
  python3 src/lod1_import.py --raw path/to/ncku_lod1_raw.json
"""

import argparse
import json
import os

from shapely import set_precision
from shapely.geometry import LineString, Polygon, box
from shapely.ops import polygonize, unary_union


def footprint(b):
    """屋頂三角面聯集＝建物外框；少數模型沒有屋頂，就用牆底邊圍出來。"""
    if b["roof"]:
        tris = [Polygon(t) for t in b["roof"]]
        tris = [set_precision(t.buffer(0), 0.001) for t in tris if t.area > 1e-6]
        try:
            g = unary_union(tris)
        except Exception:                       # 退化三角形造成拓撲錯誤時改用微量緩衝
            g = unary_union([t.buffer(0.002) for t in tris]).buffer(-0.002)
    else:
        segs = [LineString(s) for s in b.get("bot", []) if LineString(s).length > 1e-4]
        polys = [q.buffer(0) for q in polygonize(unary_union(segs))] if segs else []
        g = unary_union(polys) if polys else Polygon()
    return g.buffer(0)


def ring(coords, ox, oy):
    pts = [[round(x + ox, 2), round(y + oy, 2)] for x, y in coords]
    return pts[:-1] if pts and pts[0] == pts[-1] else pts


def main():
    ap = argparse.ArgumentParser(description="匯入國土測繪中心 LOD1 三維建物")
    ap.add_argument("--raw", required=True, help="lod1_extract.py 的輸出")
    ap.add_argument("--city", default="data/ncku_city.json",
                    help="現有的城市資料（沿用其範圍、投影與道路）")
    ap.add_argument("--out", default="data/ncku_city_lod1.json")
    ap.add_argument("--simplify", type=float, default=0.05, help="外框簡化容差 m")
    a = ap.parse_args()

    city = json.load(open(a.city, encoding="utf-8"))
    raw = json.load(open(a.raw, encoding="utf-8"))
    meta = city["meta"]
    if abs(raw["m_per_lon"] - meta["m_per_lon"]) > 1e-3 or raw["center"] != meta["center"]:
        raise SystemExit("萃取時用的中心點／投影與城市資料不一致")
    W2, H2 = meta["width"] / 2, meta["height"] / 2
    frame = box(-W2, -H2, W2, H2)

    out, n_holes, n_skip, n_attr_h = [], 0, 0, 0
    for b in raw["buildings"]:
        if b.get("hd"):
            raise SystemExit(f"{b['id']} 有旋轉（heading={b['hd']}），尚未支援")
        g = footprint(b)
        if g.is_empty:
            n_skip += 1
            continue
        parts = list(g.geoms) if g.geom_type == "MultiPolygon" else [g]
        # 高度：有屋頂的模型，幾何高度與 BUILD_H 完全一致；
        # 沒屋頂的少數模型牆頂比 BUILD_H 高 1.6–1.9 m，以官方屬性 BUILD_H 為準
        try:
            h = float(b["BUILD_H"])
            if not b["roof"]:
                n_attr_h += 1
        except (TypeError, ValueError):
            h = b["h"]
        for p in parts:
            p = p.simplify(a.simplify)
            if p.area < 1.0:
                continue
            c = p.centroid
            if not frame.contains(c.__class__(c.x + b["x"], c.y + b["y"])):
                continue                          # 與 OSM 版相同：以形心是否在範圍內決定去留
            rec = {"r": ring(p.exterior.coords, b["x"], b["y"]), "h": round(h, 2), "o": True}
            if p.interiors:
                rec["k"] = [ring(i.coords, b["x"], b["y"]) for i in p.interiors]
                n_holes += 1
            if b.get("BUILD_NO") not in (None, "", "NA"):
                rec["f"] = int(float(b["BUILD_NO"]))
            out.append(rec)

    meta = dict(meta)
    meta.update({
        "measured": True,
        "source": "內政部國土測繪中心 三維建物模型（細緻度等級一）；道路 © OpenStreetMap 貢獻者（ODbL）",
        "height_mode": "lod1",
    })
    res = {"meta": meta, "buildings": out, "roads": city["roads"]}
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    json.dump(res, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))

    hs = sorted(r["h"] for r in out)
    q = lambda f: hs[int(f * (len(hs) - 1))]
    print(f"LOD1 建物  : {len(out):,} 棟（中庭 {n_holes}，略過空幾何 {n_skip}，"
          f"無屋頂改用 BUILD_H {n_attr_h}）")
    print(f"高度       : 最低 {hs[0]:.1f} · 中位 {q(.5):.1f} · P90 {q(.9):.1f} · 最高 {hs[-1]:.1f} m"
          f"（> 30 m 共 {sum(h > 30 for h in hs)} 棟）")
    print(f"輸出       : {a.out}  ({os.path.getsize(a.out) / 1048576:.2f} MB)")


if __name__ == "__main__":
    main()
