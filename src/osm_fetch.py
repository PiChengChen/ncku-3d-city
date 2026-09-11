#!/usr/bin/env python3
"""
osm_fetch.py — 從官方 OpenStreetMap API 抓取指定範圍的建築 footprint 與道路。

資料來源：https://api.openstreetmap.org/api/0.6/map  (ODbL 授權，可自由使用/改作)
輸出：一份精簡的 JSON（本地公尺座標），供後續 3D 擠出與網頁檢視共用。

用法：
  python3 src/osm_fetch.py --center 22.9968314,120.2173007 --width 2000 --height 1600
"""

import argparse
import json
import math
import time
import urllib.request
import xml.etree.ElementTree as ET

API = "https://api.openstreetmap.org/api/0.6/map"
UA = {"User-Agent": "procedural-city-model/1.0 (research use)"}

# 道路寬度（公尺，粗估半幅×2）
ROAD_W = {
    "motorway": 20, "trunk": 18, "primary": 16, "secondary": 13,
    "tertiary": 10, "unclassified": 7, "residential": 7,
    "living_street": 6, "service": 4.5, "pedestrian": 5,
    "footway": 2.5, "path": 2, "cycleway": 2.5, "steps": 2,
    "motorway_link": 8, "trunk_link": 8, "primary_link": 8,
    "secondary_link": 7, "tertiary_link": 6,
}


def fetch_bbox(w, s, e, n, tries=3):
    url = f"{API}?bbox={w:.6f},{s:.6f},{e:.6f},{n:.6f}"
    for k in range(tries):
        try:
            with urllib.request.urlopen(
                urllib.request.Request(url, headers=UA), timeout=90
            ) as r:
                return r.read()
        except Exception as exc:
            if k == tries - 1:
                raise
            print(f"    重試 {k+1}/{tries-1}（{type(exc).__name__}）")
            time.sleep(3)


def parse(xml_bytes, nodes, ways):
    """把一塊 XML 併進 nodes / ways 字典（以 id 去重）。"""
    root = ET.fromstring(xml_bytes)
    for el in root:
        if el.tag == "node":
            nodes[el.get("id")] = (float(el.get("lat")), float(el.get("lon")))
        elif el.tag == "way":
            wid = el.get("id")
            if wid in ways:
                continue
            tags = {t.get("k"): t.get("v") for t in el.findall("tag")}
            refs = [nd.get("ref") for nd in el.findall("nd")]
            ways[wid] = {"tags": tags, "refs": refs}


def osm_height(tags):
    """OSM 若有標高度或樓層數就換算成公尺，否則 None。"""
    h = tags.get("height") or tags.get("building:height")
    if h:
        try:
            return float(str(h).replace("m", "").strip())
        except ValueError:
            pass
    lv = tags.get("building:levels")
    if lv:
        try:
            return float(lv) * 3.2 + 1.0        # 每層 3.2 m + 女兒牆
        except ValueError:
            pass
    return None


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--center", default="22.9968314,120.2173007")
    p.add_argument("--width", type=float, default=2000, help="東西向公尺")
    p.add_argument("--height", type=float, default=1600, help="南北向公尺")
    p.add_argument("--tiles", type=int, default=3, help="分塊數（每邊）")
    p.add_argument("--out", default="data/ncku_osm.json")
    a = p.parse_args()

    clat, clon = (float(v) for v in a.center.split(","))
    m_per_lat = 111320.0
    m_per_lon = 111320.0 * math.cos(math.radians(clat))
    dlat = (a.height / 2) / m_per_lat
    dlon = (a.width / 2) / m_per_lon
    S, N = clat - dlat, clat + dlat
    W, E = clon - dlon, clon + dlon
    print(f"範圍 : {S:.5f},{W:.5f} → {N:.5f},{E:.5f}"
          f"  ({a.width:.0f} × {a.height:.0f} m)")

    nodes, ways = {}, {}
    t = a.tiles
    for i in range(t):
        for j in range(t):
            w = W + (E - W) * i / t
            e = W + (E - W) * (i + 1) / t
            s = S + (N - S) * j / t
            n = S + (N - S) * (j + 1) / t
            print(f"  抓取分塊 {i*t+j+1}/{t*t} …", flush=True)
            parse(fetch_bbox(w, s, e, n), nodes, ways)
            time.sleep(1.0)          # 對公共 API 客氣一點
    print(f"節點 {len(nodes):,} · 路徑 {len(ways):,}")

    # ---- 投影到以中心為原點的本地公尺座標 ----
    def xy(nid):
        lat, lon = nodes[nid]
        return ((lon - clon) * m_per_lon, (lat - clat) * m_per_lat)

    buildings, roads = [], []
    for wid, w in ways.items():
        tags, refs = w["tags"], w["refs"]
        if any(r not in nodes for r in refs) or len(refs) < 2:
            continue

        if "building" in tags or "building:part" in tags:
            ring = [xy(r) for r in refs]
            if ring[0] != ring[-1]:
                ring.append(ring[0])
            if len(ring) < 4:
                continue
            # 只保留質心落在範圍內、面積合理的
            ar = 0.0
            for k in range(len(ring) - 1):
                ar += ring[k][0] * ring[k + 1][1] - ring[k + 1][0] * ring[k][1]
            area = abs(ar) / 2
            if area < 8 or area > 200000:
                continue
            buildings.append({
                "id": wid,
                "ring": [[round(x, 2), round(y, 2)] for x, y in ring[:-1]],
                "area": round(area, 1),
                "osm_h": osm_height(tags),
                "type": tags.get("building", "yes"),
                "name": tags.get("name"),
            })

        elif "highway" in tags and tags["highway"] in ROAD_W:
            line = [xy(r) for r in refs]
            roads.append({
                "line": [[round(x, 2), round(y, 2)] for x, y in line],
                "w": ROAD_W[tags["highway"]],
                "cls": tags["highway"],
            })

    meta = {
        "center": [clat, clon], "width": a.width, "height": a.height,
        "m_per_lat": m_per_lat, "m_per_lon": m_per_lon,
        "source": "OpenStreetMap contributors (ODbL)",
    }
    with open(a.out, "w") as f:
        json.dump({"meta": meta, "buildings": buildings, "roads": roads}, f)

    tagged = sum(1 for b in buildings if b["osm_h"])
    print(f"建築 : {len(buildings):,} 棟（其中 {tagged:,} 棟 OSM 有高度/樓層標註）")
    print(f"道路 : {len(roads):,} 段")
    print(f"輸出 : {a.out}")


if __name__ == "__main__":
    main()
