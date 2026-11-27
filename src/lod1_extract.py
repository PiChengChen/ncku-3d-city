#!/usr/bin/env python3
"""
lod1_extract.py — 從國土測繪中心「三維建物模型（LOD1）」KMZ 取出指定範圍的建物。

在存放 KMZ 的電腦上執行（只需標準函式庫）。KMZ 很大（含材質每幅約 600 MB），
建議用去材質版；程式只解析範圍內的模型，不會解壓整包。

KMZ 結構：每個 Placemark 是一棟建物，<Location> 為模型原點的經緯度，
<Link> 指向 files/*.dae。DAE 單位為英吋（unit meter=0.0254）、Z 軸朝上、
X 向東、Y 向北；屋頂幾何的 id 含 "Roof"，牆面從 z = 0 拉到屋頂。

檔名中間 8 碼是 1/5000 圖幅號，例如 94184009；同一幅可能拆成 _0 … _6 多個檔。

輸出 ncku_lod1_raw.json，交給 lod1_import.py 轉成檢視器資料。
⚠ 輸出仍屬國土測繪中心授權資料，不可公開散布。

用法（Windows 範例）：
  python lod1_extract.py --root "D:\\...\\圖檔\\D臺南市" ^
      --sheets 94184008 94184009 94193098 94193099 --out ncku_lod1_raw.json
"""

import argparse
import json
import math
import os
import re
import time
import xml.etree.ElementTree as ET
import zipfile

NS = {"c": "http://www.collada.org/2005/11/COLLADASchema"}
PM = re.compile(r"<Placemark>(.*?)</Placemark>", re.S)


def tag(t, s):
    m = re.search(r"<%s>([^<]*)</%s>" % (t, t), s)
    return m.group(1) if m else None


def simple(name, s):
    m = re.search(r'<SimpleData name="%s">([^<]*)</SimpleData>' % name, s)
    return m.group(1) if m else None


def mesh_data(mesh, unit):
    v = mesh.find("c:vertices", NS)
    sid = v.find("c:input[@semantic='POSITION']", NS).get("source")[1:]
    src = [s for s in mesh.findall("c:source", NS) if s.get("id") == sid][0]
    a = [float(x) * unit for x in src.find("c:float_array", NS).text.split()]
    pts = [(a[i], a[i + 1], a[i + 2]) for i in range(0, len(a), 3)]
    tris = []
    for t in mesh.findall("c:triangles", NS):
        ins = t.findall("c:input", NS)
        stride = max(int(i.get("offset", 0)) for i in ins) + 1
        vo = [int(i.get("offset", 0)) for i in ins if i.get("semantic") == "VERTEX"][0]
        idx = [int(x) for x in t.find("c:p", NS).text.split()][vo::stride]
        tris += [idx[i:i + 3] for i in range(0, len(idx) - 2, 3)]
    return pts, tris


def main():
    ap = argparse.ArgumentParser(description="從 LOD1 KMZ 取出範圍內建物")
    ap.add_argument("--root", required=True, help="含 112_D_BUILD_* 子資料夾的目錄")
    ap.add_argument("--sheets", nargs="+", required=True, help="1/5000 圖幅號")
    ap.add_argument("--center", default="22.9968314,120.2173007", help="lat,lon")
    ap.add_argument("--width", type=float, default=2000)
    ap.add_argument("--height", type=float, default=1600)
    ap.add_argument("--margin", type=float, default=80, help="外擴距離 m（之後再以形心裁切）")
    ap.add_argument("--prefer", default="texture_removed",
                    help="同名檔有多個版本時，優先使用資料夾名含此字串者")
    ap.add_argument("--out", default="ncku_lod1_raw.json")
    a = ap.parse_args()

    clat, clon = map(float, a.center.split(","))
    mlat = 111320.0
    mlon = 111320.0 * math.cos(math.radians(clat))      # 與 osm_fetch.py 相同的投影
    lon0 = clon - (a.width / 2 + a.margin) / mlon
    lon1 = clon + (a.width / 2 + a.margin) / mlon
    lat0 = clat - (a.height / 2 + a.margin) / mlat
    lat1 = clat + (a.height / 2 + a.margin) / mlat

    found = {}
    for dp, _, fs in os.walk(a.root):
        for f in fs:
            if f.endswith(".kmz") and any(s in f for s in a.sheets):
                if f not in found or a.prefer in dp:
                    found[f] = os.path.join(dp, f)
    files = [found[k] for k in sorted(found)]
    print(f"找到 {len(files)} 個 KMZ")

    out, seen, stats, t0 = [], set(), {}, time.time()
    for path in files:
        z = zipfile.ZipFile(path)
        kml = z.read([n for n in z.namelist() if n.endswith(".kml")][0]).decode("utf-8", "replace")
        n_in = 0
        for m in PM.finditer(kml):
            s = m.group(1)
            lon, lat = float(tag("longitude", s)), float(tag("latitude", s))
            if not (lon0 <= lon <= lon1 and lat0 <= lat <= lat1):
                continue
            bid = simple("BUILD_ID", s) or tag("name", s)
            if bid in seen:
                continue
            seen.add(bid)
            r = ET.fromstring(z.read(tag("href", s)))
            unit = float(r.find("c:asset/c:unit", NS).get("meter"))
            roof, bot, zmax, zmin = [], [], -1e9, 1e9
            for g in r.findall(".//c:geometry", NS):
                pts, tris = mesh_data(g.find("c:mesh", NS), unit)
                for p in pts:
                    zmax, zmin = max(zmax, p[2]), min(zmin, p[2])
                if "Roof" in g.get("id"):
                    roof += [[[round(pts[i][0], 3), round(pts[i][1], 3)] for i in t] for t in tris]
                else:                          # 牆面：留下貼地的邊，沒屋頂時用來圍出外框
                    lo = min(p[2] for p in pts)
                    for t in tris:
                        q = [pts[i] for i in t if abs(pts[i][2] - lo) < 0.01]
                        if len(q) == 2:
                            bot.append([[round(q[0][0], 3), round(q[0][1], 3)],
                                        [round(q[1][0], 3), round(q[1][1], 3)]])
            rec = {"id": bid,
                   "x": round((lon - clon) * mlon, 3), "y": round((lat - clat) * mlat, 3),
                   "hd": float(tag("heading", s) or 0), "h": round(zmax, 2), "z0": round(zmin, 2),
                   "BUILD_H": simple("BUILD_H", s), "H_SOURCE": simple("H_SOURCE", s),
                   "BUILD_NO": simple("BUILD_NO", s), "MDATE": simple("MDATE", s),
                   "SOURCE": simple("SOURCE", s), "sheet": simple("C_FRAMEID", s), "roof": roof}
            if not roof:
                rec["bot"] = bot
            out.append(rec)
            n_in += 1
        stats[os.path.basename(path)] = n_in
        print(f"{os.path.basename(path)}  {n_in}  ({time.time() - t0:.0f} s)", flush=True)

    json.dump({"center": [clat, clon], "m_per_lat": mlat, "m_per_lon": mlon,
               "files": stats, "buildings": out},
              open(a.out, "w"), separators=(",", ":"))
    print(f"共 {len(out)} 棟 → {a.out}")


if __name__ == "__main__":
    main()
