#!/usr/bin/env python3
"""
build_viewer.py — 把城市資料與磚材貼圖內嵌進 HTML 模板，產出單檔檢視器。

模板中的佔位字串會被替換成：
  __CITY_DATA__   data/ncku_city.json   （建築 footprint + 高度 + 道路）
  __SITE_DATA__   data/site.json        （工程機具位置與卡車路線）
  __GROUND_DATA__ data/ground.json      （程序化地表：路面、標線、場地、樹木）
  __T051C__ …     textures/*.jpg        （轉成 base64 data URI）

產物是完全自足的單一 HTML：離線可開、可直接丟進 GitHub Pages，
唯一的外部相依是 cdnjs 上的 three.js。

用法：
  python3 src/build_viewer.py
  python3 src/build_viewer.py --out docs/index.html
"""

import argparse
import base64
import os
import re

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

TEXTURES = {
    "__T051C__": "textures/Bricks051_color.jpg",
    "__T051N__": "textures/Bricks051_normal.jpg",
    "__T042C__": "textures/Bricks042_color.jpg",
    "__T042N__": "textures/Bricks042_normal.jpg",
}


def data_uri(path: str) -> str:
    with open(path, "rb") as f:
        return "data:image/jpeg;base64," + base64.b64encode(f.read()).decode()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--template", default="templates/city_template.html")
    p.add_argument("--city", default="data/ncku_city.json")
    p.add_argument("--site", default="data/site.json")
    p.add_argument("--ground", default="data/ground.json")
    p.add_argument("--out", default="docs/index.html")
    p.add_argument("--inline-three", metavar="three.min.js", default=None,
                   help="把 three.js（r128）直接內嵌進 HTML，產物完全離線可開、不需連網")
    a = p.parse_args()

    rel = lambda q: q if os.path.isabs(q) else os.path.join(HERE, q)

    with open(rel(a.template), encoding="utf-8") as f:
        html = f.read()

    city = open(rel(a.city), encoding="utf-8").read()
    site = open(rel(a.site), encoding="utf-8").read()
    ground = open(rel(a.ground), encoding="utf-8").read()
    # 內容會塞進 <script type="application/json">，出現 </script 會提前關閉標籤
    for name, blob in (("city", city), ("site", site), ("ground", ground)):
        if "</script" in blob.lower():
            raise SystemExit(f"{name} 資料含有 </script，無法安全內嵌")

    subs = {"__CITY_DATA__": city, "__SITE_DATA__": site, "__GROUND_DATA__": ground}
    subs.update({k: data_uri(rel(v)) for k, v in TEXTURES.items()})

    for key, val in subs.items():
        if key not in html:
            raise SystemExit(f"模板缺少佔位字串 {key}")
        html = html.replace(key, val)

    if a.inline_three:
        cdn = '<script src="https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js"></script>'
        if cdn not in html:
            raise SystemExit("模板裡找不到 three.js 的 CDN 標籤")
        lib = open(rel(a.inline_three), encoding="utf-8").read()
        if "</script" in lib.lower():
            raise SystemExit("three.js 內含 </script，無法安全內嵌")
        if not re.search(r'const e="128"|REVISION\s*=\s*"128"', lib):
            raise SystemExit("內嵌的 three.js 必須是 r128（模板依此版本撰寫）")
        html = html.replace(cdn, "<script>" + lib + "</script>")
        print("three.js : 已內嵌（離線可用）")

    out = rel(a.out)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)

    print(f"建築資料 : {len(city)/1048576:.2f} MB")
    print(f"工區資料 : {len(site)/1024:.1f} KB")
    print(f"地表資料 : {len(ground)/1024:.0f} KB")
    print(f"貼圖     : {len(TEXTURES)} 張，內嵌為 data URI")
    print(f"輸出     : {a.out}  ({os.path.getsize(out)/1048576:.2f} MB)")


if __name__ == "__main__":
    main()
