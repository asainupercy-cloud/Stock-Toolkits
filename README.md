# Stock-Toolkits

為 [Stock-Brainstorming](https://github.com/asainupercy-cloud/Stock-Brainstorming) 開發與存放的輔助工具，例如資料抓取（行情、三大法人買賣超、月營收）與資料整理。

工具只用一般程式碼，不呼叫 AI API。

## 每日台股資料（tw_data/fetch.py）

GitHub Actions 每個平日台北時間 17:30 自動執行 `.github/workflows/fetch-tw-data.yml`，抓完把 CSV 存進 `data/`：

- `data/prices/<代號>.csv`：日成交資訊（開高低收、成交股數、成交金額）
- `data/institutional/<代號>.csv`：三大法人買賣超股數（外資、投信、自營商、合計）
- `data/revenue/<代號>.csv`：月營收（千元），ETF 沒有營收會跳過
- `data/fetch_log.csv`：每次執行用了哪個來源、改了幾列、失敗原因

來源以證交所為主，抓不到時改用 FinMind。預設代號是 0050、2330；在 Actions 頁面按 Run workflow 可以改代號和天數。
只用 Python 標準函式庫，不需要安裝套件。
