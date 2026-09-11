#!/usr/bin/env python3
"""
fetch_textures.py — 下載 ambientCG 的 CC0 磚材貼圖（1K PBR 全套）。

repo 只收錄縮成 512² 的 color / normal 兩張（給網頁檢視器用，約 180 KB）。
要用 city_brick.py 產生內嵌貼圖的 GLB，需要 1K 全解析度那套，執行本腳本取得。

材質授權：CC0 1.0 公眾領域，可自由使用、修改、商用，無須標示。
來源：https://ambientcg.com/

用法：
  python3 src/fetch_textures.py                 # 下載預設兩組
  python3 src/fetch_textures.py Bricks051       # 只下載指定材質
"""

import io
import os
import sys
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEST = os.path.join(HERE, "textures", "full")
DEFAULT = ["Bricks051", "Bricks042"]
UA = {"User-Agent": "procedural-city-3d/1.0"}


def fetch(asset_id: str) -> None:
    out_dir = os.path.join(DEST, asset_id)
    if os.path.isdir(out_dir) and os.listdir(out_dir):
        print(f"{asset_id:12s} 已存在，略過")
        return
    url = f"https://ambientcg.com/get?file={asset_id}_1K-JPG.zip"
    print(f"{asset_id:12s} 下載中 …", flush=True)
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=120) as r:
        blob = r.read()
    os.makedirs(out_dir, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        # 只取用得到的貼圖，跳過 .blend / .usdc 等附帶檔
        wanted = [n for n in z.namelist()
                  if n.endswith((".jpg", ".png")) and "_1K-JPG_" in n]
        z.extractall(out_dir, members=wanted)
    total = sum(os.path.getsize(os.path.join(out_dir, f))
                for f in os.listdir(out_dir))
    print(f"{asset_id:12s} 完成 — {len(wanted)} 張，{total/1048576:.1f} MB → "
          f"textures/full/{asset_id}/")


def main():
    ids = sys.argv[1:] or DEFAULT
    for a in ids:
        fetch(a)
    print("\n接著可以產生貼圖版模型：")
    print("  python3 src/city_brick.py --tex-dir textures/full --tex Bricks051")


if __name__ == "__main__":
    main()
