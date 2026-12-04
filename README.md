<img src="assets/icon.svg" width="64" height="64" alt="">

# DRAM 價格追蹤器

每天自動抓取 DRAM 現貨價與合約價，並以網頁呈現當日價格與走勢圖。

- **資料來源**：[TrendForce / DRAMeXchange](https://www.trendforce.com/price/dram/dram_spot) 公開報價（USD）
  - 現貨價：DDR5 16Gb、DDR4 16Gb/8Gb、DDR3 4Gb 等，每個交易日更新
  - 合約價：PC DRAM 合約價（SO-DIMM 模組及顆粒），每月上、下半月各公布一次
- **自動更新**：GitHub Actions（`.github/workflows/update.yml`）於台灣時間平日 12:00、19:00 執行，
  把新資料寫入 `data/history.json` 並重新發布 GitHub Pages
- **網頁**：`index.html`（Chart.js），支援 1 月 / 3 月 / 1 年 / 全部 區間、淺色 / 深色主題、歷史數據表

TrendForce 的歷史走勢只開放付費會員，因此歷史資料從開始追蹤的那天起逐日累積。

## 本機使用

```sh
python3 scripts/fetch_prices.py      # 抓取最新價格
python3 -m http.server 8000          # 開 http://localhost:8000
```

## 部署到 GitHub Pages

1. 推上 GitHub repo
2. Settings → Pages → Source 選 **GitHub Actions**
3. Actions → *Update DRAM prices* → **Run workflow** 執行一次
