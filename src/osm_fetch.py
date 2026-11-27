#!/usr/bin/env python3
"""
osm_fetch.py — 從官方 OpenStreetMap API 抓取指定範圍的建築 footprint、道路與地表要素。

資料來源：https://api.openstreetmap.org/api/0.6/map  (ODbL 授權，可自由使用/改作)
輸出（本地公尺座標，原點為範圍中心）：
  --out         建築 footprint 與道路中心線，供 3D 擠出與工區規劃
  --ground-out  地表原始要素：車道數、路口、行人穿越道、號誌、人行道、
                土地使用、運動場地、停車場、鐵路、行道樹，供 ground.py 使用

用法：
  python3 src/osm_fetch.py --center 22.9968314,120.2173007 --width 2000 --height 1600
  python3 src/osm_fetch.py --no-buildings      # 只更新地表，不動既有建築資料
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


def parse(xml_bytes, nodes, ways, node_tags=None):
    """把一塊 XML 併進 nodes / ways 字典（以 id 去重）。"""
    root = ET.fromstring(xml_bytes)
    for el in root:
        if el.tag == "node":
            nodes[el.get("id")] = (float(el.get("lat")), float(el.get("lon")))
            if node_tags is not None:
                t = {x.get("k"): x.get("v") for x in el.findall("tag")}
                if t:
                    node_tags[el.get("id")] = t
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


# ---------------------------------------------------------------------------
# 地表要素
# ---------------------------------------------------------------------------

VEHICLE = {"motorway", "trunk", "primary", "secondary", "tertiary",
           "motorway_link", "trunk_link", "primary_link", "secondary_link",
           "tertiary_link", "unclassified", "residential", "living_street",
           "service"}
FOOT = {"footway", "path", "pedestrian", "steps", "cycleway", "track"}


def _num(v):
    try:
        return float(str(v).split(";")[0].replace("m", "").strip())
    except (TypeError, ValueError):
        return None


def area_kind(t):
    """把 OSM 面要素對應到地表材質類別；不認得的回 None。"""
    if t.get("amenity") == "parking" and t.get("parking") not in (
            "multi-storey", "underground", "rooftop"):
        return "parking"
    lei = t.get("leisure")
    if lei == "pitch":
        return "pitch"
    if lei in ("park", "garden", "playground", "dog_park"):
        return "park"
    if lei == "track":
        return "track"
    if t.get("natural") == "water" or t.get("waterway") in ("riverbank",) \
            or t.get("landuse") in ("basin", "reservoir"):
        return "water"
    lu = t.get("landuse")
    if lu in ("grass", "meadow", "village_green", "recreation_ground",
              "flowerbed", "cemetery", "farmland", "orchard"):
        return "grass"
    if t.get("natural") in ("wood", "scrub", "grassland") or lu == "forest":
        return "grass"
    if t.get("highway") == "pedestrian" or t.get("place") == "square" \
            or t.get("area:highway") == "pedestrian":
        return "plaza"
    if lu == "construction":
        return "dirt"
    if lu == "railway":
        return "ballast"
    return None


def extract_ground(ways, nodes, node_tags, xy):
    pt = lambda r: [round(c, 2) for c in xy(r)]
    roads, foot, sidewalks, crossing_ways = [], [], [], []
    areas, rails, tree_rows = [], [], []
    degree = {}                         # 路網節點度數，用來找路口

    for wid, w in ways.items():
        t, refs = w["tags"], w["refs"]
        if len(refs) < 2 or any(r not in nodes for r in refs):
            continue
        hw = t.get("highway")
        closed = refs[0] == refs[-1] and len(refs) >= 4

        if hw in VEHICLE and t.get("tunnel") not in ("yes", "building_passage") \
                and t.get("area") != "yes":
            roads.append({
                "line": [pt(r) for r in refs], "cls": hw,
                "lanes": _num(t.get("lanes")), "width": _num(t.get("width")),
                # 1 = 順著節點順序單行，-1 = 逆著節點順序單行，0 = 雙向
                "oneway": (-1 if t.get("oneway") == "-1" else
                           1 if t.get("oneway") in ("yes", "1", "true")
                           or t.get("junction") == "roundabout" else 0),
                "service": t.get("service"),
            })
            for k, r in enumerate(refs):
                end = k in (0, len(refs) - 1)
                degree[r] = degree.get(r, 0) + (1 if end else 2)
        elif hw == "footway" and t.get("footway") == "sidewalk":
            sidewalks.append([pt(r) for r in refs])
        elif hw == "footway" and t.get("footway") == "crossing":
            crossing_ways.append([pt(r) for r in refs])
        elif hw in FOOT and t.get("area") != "yes" and t.get("tunnel") != "yes":
            foot.append({"line": [pt(r) for r in refs], "cls": hw})
        elif t.get("railway") in ("rail", "light_rail", "narrow_gauge") \
                and t.get("tunnel") != "yes":
            rails.append([pt(r) for r in refs])
        elif t.get("natural") == "tree_row":
            tree_rows.append([pt(r) for r in refs])

        if closed and "building" not in t:
            k = area_kind(t)
            if k:
                areas.append({"ring": [pt(r) for r in refs[:-1]], "kind": k,
                              "sport": t.get("sport"),
                              "surface": t.get("surface")})

    junctions = [pt(r) for r, d in degree.items() if d >= 3]
    crossings, signals, trees = [], [], []
    for nid, t in node_tags.items():
        if nid not in nodes:
            continue
        if t.get("highway") == "crossing":
            crossings.append(pt(nid) + [t.get("crossing", "")])
        elif t.get("highway") == "traffic_signals":
            signals.append(pt(nid))
        elif t.get("natural") == "tree":
            trees.append(pt(nid))

    return {"roads": roads, "junctions": junctions, "crossings": crossings,
            "crossing_ways": crossing_ways, "signals": signals,
            "sidewalks": sidewalks, "foot": foot, "areas": areas,
            "rails": rails, "tree_rows": tree_rows, "trees": trees}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--center", default="22.9968314,120.2173007")
    p.add_argument("--width", type=float, default=2000, help="東西向公尺")
    p.add_argument("--height", type=float, default=1600, help="南北向公尺")
    p.add_argument("--tiles", type=int, default=3, help="分塊數（每邊）")
    p.add_argument("--out", default="data/ncku_osm.json")
    p.add_argument("--ground-out", default="data/ncku_ground_osm.json")
    p.add_argument("--no-buildings", action="store_true",
                   help="不覆寫 --out（保留既有建築與工區結果，只更新地表）")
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

    nodes, ways, node_tags = {}, {}, {}
    t = a.tiles
    for i in range(t):
        for j in range(t):
            w = W + (E - W) * i / t
            e = W + (E - W) * (i + 1) / t
            s = S + (N - S) * j / t
            n = S + (N - S) * (j + 1) / t
            print(f"  抓取分塊 {i*t+j+1}/{t*t} …", flush=True)
            parse(fetch_bbox(w, s, e, n), nodes, ways, node_tags)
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
    if not a.no_buildings:
        with open(a.out, "w") as f:
            json.dump({"meta": meta, "buildings": buildings, "roads": roads}, f)
        tagged = sum(1 for b in buildings if b["osm_h"])
        print(f"建築 : {len(buildings):,} 棟（其中 {tagged:,} 棟 OSM 有高度/樓層標註）")
        print(f"道路 : {len(roads):,} 段")
        print(f"輸出 : {a.out}")

    if a.ground_out:
        g = extract_ground(ways, nodes, node_tags, xy)
        g["meta"] = meta
        with open(a.ground_out, "w") as f:
            json.dump(g, f, separators=(",", ":"))
        print("地表 : " + " · ".join(
            f"{k} {len(v):,}" for k, v in g.items() if isinstance(v, list)))
        print(f"輸出 : {a.ground_out}")


if __name__ == "__main__":
    main()
