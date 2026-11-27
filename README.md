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
| 砂石車 | 2,433 m 環線 | — | 載運營建廢棄土石，順著單行道開 996 m 後依合法路線繞回起點，不迴轉、不逆向；六輪依車速轉動 |

卡車路線選的是範圍內最長、夠直的一條道路，結果剛好是單行道（OSM `oneway=yes`），
來回開等於回程逆向。因此 `site_plan.py` 會依 OSM 的單行標籤（`yes` 順向、`-1` 逆向）建有向路網，
排除圖框邊緣與工區，在單行道上挑起訖路口，以 Dijkstra 找最短的合法回程，組成一個順時針的環線。
挑選時同時權衡三件事：單行段越長越好、回程越短越好、轉彎越少越好——少了最後一項，
遇到中間有分隔島的雙幅道路時，會為了多開 10 m 而繞著分隔島兜一圈才轉進對向車道。
每段路依自己的路寬與車道數偏移到最右側車道（右駕），路口以 9 m 半徑倒角。
路線若是雙向道路，則維持端點折返。

![挖土機](images/03-excavator.jpg)
![推土機](images/04-bulldozer.jpg)
![跟車](images/05-truck.jpg)

### 程序化地表

沒有建築的地面依 OSM 的實際資料生成，而不是貼衛星照片：照片會帶浮水印、
高樓的屋頂和立面會因為不是真正射而印在地面上、街景尺度會糊掉，授權也未確認。
程序化的做法在任何縮放下都清晰，也能套用到其他地區。

| 圖層 | 依據 |
|---|---|
| 柏油路面 | OSM 道路中心線；路寬取 `width` 標籤，主幹道依 `lanes` × 3.2 m 加慢車道推算，否則用道路等級預設值 |
| 車道標線 | 雙向 ≥4 車道畫雙黃實線、2–3 車道畫黃虛線，車道線為白虛線（4 m 實、6 m 空），路寬 ≥9 m 加路面邊線；單行道不畫黃線 |
| 斑馬線 | 只畫 OSM 有標記的位置（`footway=crossing` 路徑與 `highway=crossing` 節點），不自行虛構 |
| 停止線、機車停等區 | 號誌路口的進入方向（右駕，停在行進方向右側）；雙向 ≥4 車道加機車停等區 |
| 紅線 | 路口前後 10 m 的路緣 |
| 人行道、步道 | OSM `footway=sidewalk` 與各類步道 |
| 場地 | 草地、公園、廣場、水域、停車場（自動排雙排停車格）、球場（依 `sport` 上色並畫邊線與中線）、跑道 |
| 樹木 | OSM 行道樹（`natural=tree_row`）與單株樹；公園與草地內另外程序化補植 |
| 工區 | 依工區規劃在機具周圍鋪裸土，蓋過路面與標線，工區內不種樹 |

![號誌路口：斑馬線、停止線、紅線、車道線與行道樹](images/07-intersection.jpg)

所有地表圖層都畫在同一個平面上，不寫入深度、依繪製順序由下往上疊。
若用高度差錯開圖層，2 km 鳥瞰距離下深度精度只有約 0.2 m，幾公分的差距一定會閃爍。

### 換成國土測繪中心 LOD1 實測建物（僅限本機）

若手邊有內政部國土測繪中心的「三維建物模型（細緻度等級一）」KMZ，可以把機率高度的 OSM 量體
換成實測建物。LOD1 每棟都是平屋頂、牆從地面拉到屋頂的稜柱，所以取出屋頂外框與高度即可無損重建，
紅磚貼圖、高度配色等功能照常可用。成大範圍（圖幅 94184008/09、94193098/99）共 7,040 棟，
高度 2–140 m，與 OSM 外框套疊無系統偏移。

```bash
# 1. 在存放 KMZ 的電腦上取出範圍內建物（只需標準函式庫，建議用去材質版 KMZ）
python src/lod1_extract.py --root "<…>/圖檔/D臺南市" \
    --sheets 94184008 94184009 94193098 94193099 --out ncku_lod1_raw.json

# 2. 轉成檢視器資料，依新建物重新選工區、移除落在建物內的樹，建置本機版
python3 src/lod1_import.py --raw ncku_lod1_raw.json          # → data/ncku_city_lod1.json
python3 src/site_plan.py --buildings data/ncku_city_lod1.json --out data/site_lod1.json
python3 src/ground.py --site data/site_lod1.json --buildings data/ncku_city_lod1.json \
    --out data/ground_lod1.json
python3 src/build_viewer.py --city data/ncku_city_lod1.json --site data/site_lod1.json \
    --ground data/ground_lod1.json --inline-three three.min.js --out local/ncku-3d-city_LOD1.html
```

`--inline-three` 會把 three.js（r128，從 cdnjs 下載的 `three.min.js`）直接內嵌進 HTML，
產物完全離線可開（約 2.4 MB），雙擊就能在沒有網路的電腦上使用。

檢視器偵測到 `meta.measured` 後會改用實測高度、不截在 30 m，色階上限取 P99，垂直誇張預設 1×。

> ⚠ 這份資料依國土測繪中心規定**只授權使用，不得轉錄、贈與或任意複製**，
> 所以 repo 只收錄程式碼；`data/*_lod1*.json` 與 `local/` 已列入 `.gitignore`，
> 產生的 HTML 也內含建物資料，請勿放上 GitHub Pages 或其他公開位置。

---

## 快速開始

```bash
pip install -r requirements.txt

# 用 repo 內附的資料直接建置檢視器
python3 src/build_viewer.py          # → docs/index.html
```

`docs/index.html` 是完全自足的單檔（約 1.1 MB，貼圖已內嵌為 data URI），
直接用瀏覽器打開即可，也就是 GitHub Pages 所服務的那個檔案。

### 換一個地區重跑整條流程

```bash
# 1. 抓 OSM 圖資（分塊請求官方 API，請對公共服務客氣一點）
#    同時輸出建築道路 data/ncku_osm.json 與地表要素 data/ncku_ground_osm.json
#    只想更新地表而不動建築與工區時，加 --no-buildings
python3 src/osm_fetch.py --center 22.9968314,120.2173007 --width 2000 --height 1600

# 2. 擠出量體 + 產生網頁資料（同時輸出 GLB / OBJ / STL）
python3 src/city3d.py --out out/ncku --json-out data/ncku_city.json

# 3. 規劃工區與卡車路線（單行道會自動規劃合法環線，需要步驟 1 的地表資料）
python3 src/site_plan.py

# 4. 產生程序化地表（標線、斑馬線、場地、樹木、工區）
python3 src/ground.py

# 5. 建置檢視器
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
  osm_fetch.py       從官方 OSM API 抓建築 footprint、道路與地表要素
  city3d.py          高度抽樣、擠出量體、輸出 GLB/OBJ/STL 與網頁資料
  city_brick.py      帶 UV 的擠出，牆面貼紅磚 PBR，輸出內嵌貼圖 GLB
  site_plan.py       工程機具選址與卡車路線規劃（單行道環線）
  lod1_extract.py    從國土測繪中心 LOD1 KMZ 取出範圍內建物（在資料所在電腦執行）
  lod1_import.py     把 LOD1 建物轉成檢視器資料（本機版，不公開）
  ground.py          程序化地表：路面、標線、斑馬線、場地、樹木、工區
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
- 標線是依 OSM 的車道數與單行標籤**推算**的，不是實地測量；OSM 沒標車道數的道路用等級預設值。
  斑馬線位置則全部來自 OSM 標記
- 公園與草地內的樹木是程序化補植，數量與位置都不是實測；行道樹與單株樹才是 OSM 資料
- 沒有車道箭頭、路面文字（「慢」「停」等）與分隔島的高差

## 授權

程式碼為 MIT，詳見 [LICENSE](LICENSE)。
資料與素材的授權與標示義務見 [ATTRIBUTION.md](ATTRIBUTION.md)——
簡言之：地圖資料 © OpenStreetMap 貢獻者（ODbL），磚材貼圖來自 ambientCG（CC0）。
