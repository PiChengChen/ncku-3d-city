# 資料與素材來源

本專案的**程式碼**採 MIT 授權（見 `LICENSE`）。以下第三方資料與素材各有其授權，
使用或再散布本專案的產出時請一併遵守。

---

## 地圖資料 — OpenStreetMap

- **來源**：<https://api.openstreetmap.org/api/0.6/map>
- **授權**：[Open Database License (ODbL) v1.0](https://opendatacommons.org/licenses/odbl/1-0/)
- **版權標示**：© OpenStreetMap contributors

`data/ncku_osm.json` 是從 OSM 擷取的建築 footprint 與道路中心線；
`data/ncku_city.json` 與 `data/site.json` 是由它衍生出的資料。
由本專案產生的 3D 模型（GLB / OBJ / STL）同樣屬於 OSM 資料的衍生作品。

ODbL 的重點義務：

- **標示** — 公開展示或散布時須註明 © OpenStreetMap contributors
- **相同方式分享** — 若散布修改後的**資料庫**，須以 ODbL 授權釋出
- **保持開放** — 不得用技術手段限制他人取得該資料庫

註：ODbL 規範的是「資料庫」。由資料產生的圖像、影片或渲染結果屬於 Produced Work，
只需標示，不必以 ODbL 釋出。3D 模型檔本身帶有幾何資料，較接近衍生資料庫，
散布時建議一併以 ODbL 標示。

完整條款：<https://www.openstreetmap.org/copyright>

---

## 磚材貼圖 — ambientCG

- **來源**：<https://ambientcg.com/>
- **素材**：`Bricks051`（清水紅磚，實體尺寸 1.25 × 1.25 m）、`Bricks042`（風化舊磚）
- **授權**：[CC0 1.0 Universal](https://creativecommons.org/publicdomain/zero/1.0/)（公眾領域）

CC0 無任何使用限制，可自由使用、修改、商用，且**不要求標示**。
此處列出僅為出處紀錄與禮貌。

`textures/` 內收錄的是縮成 512² 並重新壓縮的 color 與 normal 兩張貼圖，
供網頁檢視器內嵌使用。1K 全套 PBR 貼圖請以 `src/fetch_textures.py` 自行下載。

---

## 執行期函式庫 — three.js

檢視器透過 cdnjs 載入 [three.js](https://threejs.org/) r128，未收錄於本 repo。
three.js 採 MIT 授權。

---

## 建築高度

除了 OSM 本身標註 `height` 或 `building:levels` 的 205 棟之外，其餘高度皆由本專案的
機率模型隨機生成，**不代表任何實際建築的真實高度**，亦非任何官方測繪成果。
