# Stock-Toolkits

為 [Stock-Brainstorming](https://github.com/asainupercy-cloud/Stock-Brainstorming) 開發與存放的輔助工具，例如資料抓取（行情、三大法人買賣超、月營收）與資料整理。

工具只用一般程式碼，不呼叫 AI API。

## 台股資料（tw_data/）

GitHub Actions 每個平日台北時間 17:30、20:30 自動抓日成交、三大法人買賣超、融資融券、月營收、除權息和分割，存成 `data/` 底下的 CSV。
證交所為主、FinMind 備用，只用 Python 標準函式庫，不需要安裝套件。

- **格式說明：** [data/README.md](data/README.md)
- **讀取：** `tw_data/reader.py`，`reader.load("prices", "2330")`、`reader.adjusted_close(...)`
- **手動執行：** Actions 頁面的「每日抓台股資料」（可改代號）和「回補台股歷史資料」（可改起始日）
- **本機執行：** `python -m tw_data.run daily`、`python -m tw_data.run backfill --since 2015-01-01`
- **測試：** `python -m unittest discover -s tests -t .`（不連網）
- **除錯：** Actions 的「除錯：查看資料來源格式」會印出各來源的原始欄位
