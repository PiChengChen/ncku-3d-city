# ncku-3d-city

從 OpenStreetMap 的建築 footprint 與路網，程序化生成一座可互動的 3D 城市量體模型。
建築高度由機率模型抽樣（3–30 m），外牆貼真實紅磚 PBR 材質，並在路網上放置會動作的工程機具。

範圍為成功大學周邊 2000 × 1600 m（中心 22.9968, 120.2173），1,909 棟建築、2,315 段道路。

**[▶ 開啟互動檢視器](https://pichengchen.github.io/ncku-3d-city/)**

![鳥瞰](images/01-aerial.jpg)

---

## 做了什麼

| | |
|---|---|
| 建築 | 1,909 棟（其中 205 棟採用 OSM 實測高度標註） |
| 道路 | 2,315 段，依道路等級給定路寬 |
| 高度分布 | 中位 10.3 m · P25/P75 7.1/14.7 m · P90 20.8 m |
| 總基底面積 | 68.9 公頃 |
| 總量體 | 961 萬 m³ |
| 外牆面積 | 184.9 公頃 |
| 模型規模 | 55,310 頂點 / 107,208 面，1:1 公尺單位 |

### 為什麼用 OpenStreetMap 而不是 Google Maps

Google 不開放向量 footprint，從地圖畫面擷取也違反其服務條款。OSM 在此範圍覆蓋完整，
授權（ODbL）允許建模、出圖、發表。資料取自官方 `api.openstreetmap.org/api/0.6/map`，
分 3×3 塊抓取後以 id 去重合併。

### 高度機率模型

三種分布可選，全部截斷在 **3–30 m**：

- `lognormal`（預設）— 中位數 10 m、σ 0.55。都市建築高度本來就是右偏長尾，多為低層、少數高層
- `uniform` — 3–30 m 均勻
- `normal` — 截斷常態

選對數常態而非均勻的理由很實際：均勻分布會讓中位高衝到 16.9 m，與台南市區實況差距明顯。
OSM 已標註 `height` 或 `building:levels` 的建築預設優先採用實測值。

![街廓](images/02-block.jpg)

### 紅磚材質

材質為 [ambientCG](https://ambientcg.com/) 的 CC0 掃描素材，關鍵在 **UV 依真實公尺換算**——
牆面的 u 座標累加實際邊長除以貼圖實體尺寸（Bricks051 實測 1.25 × 1.25 m），
因此不論建築 5 m 還是 60 m 寬、3 m 還是 30 m 高，全城磚縫尺度一致。

屋頂另走水泥灰材質不貼磚（磚頂在鳥瞰時會整片失真），並對每棟做輕微色調變化，
避免 1,909 棟同一個紅。

### 工程機具

位置由 `site_plan.py` 從路網算出，不是隨手擺放：沿每條道路每 40 m 取樣、往兩側偏移
（路寬一半 + 9 m），排除落在建築 8 m 緩衝內或距卡車路線中心線 22 m 內的點，再依淨空排序。

| 機具 | 位置 | 淨空 | 動作 |
|---|---|---|---|
| 挖土機 | (843, 628) | 119 m | 12 秒循環：下鏟刮取 → 舉臂 → 上部迴轉 77° → 卸料 → 歸位 |
| 推土機 | (776, 169) | 95 m | 14 秒循環：落刀前推 14 m → 抬刀倒車，後方鬆土器同步升降 |
| 砂石車 | 1,303 m 路線 | — | 載運營建廢棄土石來回行駛，六輪依車速轉動，端點折返 |

![挖土機](images/03-excavator.jpg)
![推土機](images/04-bulldozer.jpg)
![跟車](images/05-truck.jpg)

---

## 快速開始

```bash
pip install -r requirements.txt

# 用 repo 內附的資料直接建置檢視器
python3 src/build_viewer.py          # → docs/index.html
```

`docs/index.html` 是完全自足的單檔（約 0.7 MB，貼圖已內嵌為 data URI），
直接用瀏覽器打開即可，也就是 GitHub Pages 所服務的那個檔案。

### 換一個地區重跑整條流程

```bash
# 1. 抓 OSM 圖資（分塊請求官方 API，請對公共服務客氣一點）
python3 src/osm_fetch.py --center 22.9968314,120.2173007 --width 2000 --height 1600

# 2. 擠出量體 + 產生網頁資料（同時輸出 GLB / OBJ / STL）
python3 src/city3d.py --out out/ncku --json-out data/ncku_city.json

# 3. 規劃工區與卡車路線
python3 src/site_plan.py

# 4. 建置檢視器
python3 src/build_viewer.py
```

### 產生紅磚貼圖版 GLB

repo 只收錄縮成 512² 的 color / normal 兩張給網頁用。要產生內嵌 1K PBR 貼圖的 GLB：

```bash
python3 src/fetch_textures.py                    # 下載 ambientCG CC0 全套
python3 src/city_brick.py --tex Bricks051 --out out/ncku_brick
```

輸出的 `.glb` 約 6.5 MB，貼圖與 UV 內嵌於單一檔案，Blender / SketchUp / Rhino 直接開就有材質。
同時也會輸出 `.obj`，但需要 `.obj` + `material.mtl` + 貼圖 PNG 三個檔一起放。

---

## 檔案結構

```
src/
  osm_fetch.py       從官方 OSM API 抓建築 footprint 與道路
  city3d.py          高度抽樣、擠出量體、輸出 GLB/OBJ/STL 與網頁資料
  city_brick.py      帶 UV 的擠出，牆面貼紅磚 PBR，輸出內嵌貼圖 GLB
  site_plan.py       工程機具選址與卡車路線規劃
  build_viewer.py    把資料與貼圖內嵌進模板，產出單檔檢視器
  fetch_textures.py  下載 ambientCG CC0 貼圖
  gen3d.py           通用的資料驅動 3D 生成器（柱體場 / 曲面），與城市模型獨立
templates/
  city_template.html Three.js 檢視器模板（含機具幾何與動畫）
data/                已抓好的 OSM 圖資、城市資料、工區規劃
textures/            512² 磚材貼圖（CC0）
docs/index.html      建置產物，GitHub Pages 服務的檔案
```

## 檢視器操作

拖曳旋轉、滾輪縮放、右鍵平移。左側面板可切換：

- **外牆材質** — 清水紅磚 / 風化舊磚 / 高度配色（分析模式，viridis 色階）
- **磚牆尺度** — 貼圖對應的實體邊長，台灣常見的丁掛磚比較小塊，可拉到 0.8 左右
- **高度機率模型** — 分布類型、中位數、離散度、樓層對齊，即時重建並更新分布長條圖
- **視角** — 鳥瞰 / 街廓 / 街景 / 挖土機 / 推土機 / 跟車
- **垂直誇張** — 預設 2×。真實比例下 30 m 建築在 2 km 尺度上幾乎看不出起伏；機具不受此縮放影響

「高度配色」模式把磚材換成 viridis 色階，供量體分析用：

![高度配色模式](images/06-height-mode.jpg)

1.25 m 的磚在 2 km 鳥瞰下會被 mipmap 平均掉，這是物理正確的——要看磚縫請切「街景」或「挖土機」視角。

## 已知限制

- 高度除了 205 棟有 OSM 標註外皆為機率模型抽樣，**不是實測值**，不可用於需要真實高度的分析。
  要準確高度可改接內政部 3D 建物模型（TGOS）或 LiDAR DSM
- 少數細長「針狀」量體來自 OSM 把圍牆或雨遮標成 `building`，尚未加長寬比過濾
- GLB 模型不含工程機具，動畫僅存在於網頁檢視器
- 建築以平屋頂處理，無屋突、斜屋頂或女兒牆細節

## 授權

程式碼為 MIT，詳見 [LICENSE](LICENSE)。
資料與素材的授權與標示義務見 [ATTRIBUTION.md](ATTRIBUTION.md)——
簡言之：地圖資料 © OpenStreetMap 貢獻者（ODbL），磚材貼圖來自 ambientCG（CC0）。
