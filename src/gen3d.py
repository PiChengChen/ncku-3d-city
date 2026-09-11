#!/usr/bin/env python3
"""
gen3d.py — 資料驅動的程序化 3D 模型生成器

用一份 (x, y, value) 的網格資料，程序化生成 3D 幾何並輸出成
STL / OBJ / GLB 三種格式。

兩種造型模式：
  bars    — 每格一根柱體，高度與顏色由數值決定（3D 長條圖 / 量體圖）
  surface — 把數值當高程，生成連續曲面網格（地形 / 熱區曲面）

用法：
  python3 gen3d.py                          # 用內建示範資料
  python3 gen3d.py --csv data.csv           # 用自己的資料（欄位: x,y,value）
  python3 gen3d.py --mode surface --out out/terrain
  python3 gen3d.py --nx 20 --ny 20 --zscale 8 --gap 0.15
"""

import argparse
import os

import numpy as np
import trimesh

# --------------------------------------------------------------------------
# 1. 資料來源
# --------------------------------------------------------------------------

def demo_grid(nx: int, ny: int, seed: int = 7) -> np.ndarray:
    """產生一份好看的示範資料：低頻波形 + 高斯熱點 + 少量雜訊。"""
    rng = np.random.default_rng(seed)
    xs = np.linspace(-2.4, 2.4, nx)
    ys = np.linspace(-2.4, 2.4, ny)
    X, Y = np.meshgrid(xs, ys, indexing="ij")

    z = (
        0.9 * np.sin(1.15 * X) * np.cos(1.15 * Y)          # 主波形
        + 1.5 * np.exp(-((X - 1.0) ** 2 + (Y + 0.9) ** 2) / 0.55)  # 熱點 A
        + 1.1 * np.exp(-((X + 1.3) ** 2 + (Y - 1.1) ** 2) / 0.75)  # 熱點 B
        + 0.10 * rng.standard_normal((nx, ny))             # 雜訊
    )
    return z


def load_csv(path: str) -> np.ndarray:
    """讀取 x,y,value 三欄 CSV，轉成 (nx, ny) 網格。"""
    raw = np.genfromtxt(path, delimiter=",", names=True)
    xs = np.unique(raw["x"])
    ys = np.unique(raw["y"])
    grid = np.full((len(xs), len(ys)), np.nan)
    xi = {v: i for i, v in enumerate(xs)}
    yi = {v: i for i, v in enumerate(ys)}
    for row in raw:
        grid[xi[row["x"]], yi[row["y"]]] = row["value"]
    return np.nan_to_num(grid, nan=float(np.nanmin(grid)))


# --------------------------------------------------------------------------
# 2. 配色（sequential，暗→亮，對色盲友善的 viridis 近似）
# --------------------------------------------------------------------------

_STOPS = np.array([
    [ 68,   1,  84],
    [ 59,  82, 139],
    [ 33, 145, 140],
    [ 94, 201,  98],
    [253, 231,  37],
], dtype=float)


def colormap(t: np.ndarray) -> np.ndarray:
    """t 為 0~1 的陣列，回傳 (N, 4) 的 RGBA uint8。"""
    t = np.clip(t, 0.0, 1.0)
    pos = t * (len(_STOPS) - 1)
    i = np.clip(pos.astype(int), 0, len(_STOPS) - 2)
    f = (pos - i)[:, None]
    rgb = _STOPS[i] * (1 - f) + _STOPS[i + 1] * f
    rgba = np.hstack([rgb, np.full((len(t), 1), 255.0)])
    return rgba.astype(np.uint8)


# --------------------------------------------------------------------------
# 3. 幾何生成
# --------------------------------------------------------------------------

def build_bars(z: np.ndarray, cell: float = 1.0, gap: float = 0.12,
               zscale: float = 6.0, base: float = 0.35) -> trimesh.Trimesh:
    """每格一根柱體。高度 ∝ 正規化數值，顏色同步。"""
    nx, ny = z.shape
    zn = (z - z.min()) / max(np.ptp(z), 1e-9)          # 正規化到 0~1
    heights = base + zn * zscale
    colors = colormap(zn.ravel())

    w = cell * (1.0 - gap)
    parts = []
    for k, (i, j) in enumerate(np.ndindex(nx, ny)):
        h = float(heights[i, j])
        box = trimesh.creation.box(extents=(w, w, h))
        box.apply_translation((
            (i - (nx - 1) / 2) * cell,
            (j - (ny - 1) / 2) * cell,
            h / 2.0,
        ))
        box.visual.face_colors = colors[k]
        parts.append(box)

    plate = trimesh.creation.box(
        extents=(nx * cell + cell, ny * cell + cell, cell * 0.25)
    )
    plate.apply_translation((0, 0, -cell * 0.125))
    plate.visual.face_colors = [38, 42, 52, 255]
    parts.append(plate)

    return trimesh.util.concatenate(parts)


def build_surface(z: np.ndarray, cell: float = 1.0,
                  zscale: float = 6.0, skirt: bool = True) -> trimesh.Trimesh:
    """把數值當高程做成連續曲面；skirt=True 時加側裙與底面成為封閉實體。"""
    nx, ny = z.shape
    zn = (z - z.min()) / max(np.ptp(z), 1e-9)
    hz = zn * zscale

    ii, jj = np.meshgrid(np.arange(nx), np.arange(ny), indexing="ij")
    top = np.column_stack([
        ((ii - (nx - 1) / 2) * cell).ravel(),
        ((jj - (ny - 1) / 2) * cell).ravel(),
        hz.ravel(),
    ])

    def idx(i, j):
        return i * ny + j

    faces = []
    for i in range(nx - 1):
        for j in range(ny - 1):
            a, b, c, d = idx(i, j), idx(i + 1, j), idx(i + 1, j + 1), idx(i, j + 1)
            faces += [[a, b, c], [a, c, d]]

    verts = top
    if skirt:
        bottom = top.copy()
        bottom[:, 2] = -cell * 0.5
        off = len(top)
        verts = np.vstack([top, bottom])
        # 四周側牆
        edge = (
            [(i, 0) for i in range(nx - 1)]
            + [(i, ny - 1) for i in range(nx - 1)]
        )
        for i, j in edge:
            a, b = idx(i, j), idx(i + 1, j)
            faces += [[a, b, b + off], [a, b + off, a + off]]
        for j in range(ny - 1):
            for i in (0, nx - 1):
                a, b = idx(i, j), idx(i, j + 1)
                faces += [[a, b, b + off], [a, b + off, a + off]]
        # 底面
        for i in range(nx - 1):
            for j in range(ny - 1):
                a, b, c, d = (idx(i, j) + off, idx(i + 1, j) + off,
                              idx(i + 1, j + 1) + off, idx(i, j + 1) + off)
                faces += [[a, c, b], [a, d, c]]

    mesh = trimesh.Trimesh(vertices=verts, faces=np.array(faces), process=True)
    t = (mesh.vertices[:, 2] - mesh.vertices[:, 2].min())
    t /= max(np.ptp(t), 1e-9)
    mesh.visual.vertex_colors = colormap(t)
    mesh.fix_normals()
    return mesh


# --------------------------------------------------------------------------
# 4. 匯出
# --------------------------------------------------------------------------

def export(mesh: trimesh.Trimesh, stem: str) -> list:
    os.makedirs(os.path.dirname(stem) or ".", exist_ok=True)
    written = []
    for ext in ("stl", "obj", "glb"):
        path = f"{stem}.{ext}"
        mesh.export(path)
        written.append(path)
    return written


def main():
    p = argparse.ArgumentParser(description="資料驅動的程序化 3D 模型生成器")
    p.add_argument("--csv", help="輸入 CSV（欄位 x,y,value）；省略則用示範資料")
    p.add_argument("--mode", choices=("bars", "surface"), default="bars")
    p.add_argument("--nx", type=int, default=14, help="示範資料網格 X 數")
    p.add_argument("--ny", type=int, default=14, help="示範資料網格 Y 數")
    p.add_argument("--cell", type=float, default=1.0, help="格距")
    p.add_argument("--gap", type=float, default=0.12, help="柱體間隙比例 (bars)")
    p.add_argument("--zscale", type=float, default=6.0, help="高度倍率")
    p.add_argument("--out", default="out/model", help="輸出檔名（不含副檔名）")
    a = p.parse_args()

    z = load_csv(a.csv) if a.csv else demo_grid(a.nx, a.ny)

    if a.mode == "bars":
        mesh = build_bars(z, cell=a.cell, gap=a.gap, zscale=a.zscale)
    else:
        mesh = build_surface(z, cell=a.cell, zscale=a.zscale)

    files = export(mesh, a.out)
    print(f"模式        : {a.mode}")
    print(f"資料網格    : {z.shape[0]} x {z.shape[1]}")
    print(f"頂點 / 面數 : {len(mesh.vertices)} / {len(mesh.faces)}")
    print(f"封閉水密    : {mesh.is_watertight}")
    print(f"體積        : {mesh.volume:.2f}")
    print(f"邊界尺寸    : {np.round(mesh.extents, 2)}")
    for f in files:
        print(f"輸出        : {f}  ({os.path.getsize(f)/1024:.1f} KB)")


if __name__ == "__main__":
    main()
