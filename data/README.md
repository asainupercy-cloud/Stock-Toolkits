# 台股資料格式（SCHEMA_VERSION 1）

這個資料夾的 CSV 由 `tw_data/run.py` 產生，GitHub Actions 每個平日台北時間 17:30 和 20:30 各更新一次
（20:30 那次用來補 17:30 還沒公布或抓失敗的資料）。請不要手動改這些檔案，下次執行會被覆蓋或合併。

讀取建議用 `tw_data/reader.py`（只用標準函式庫，見最下面）。

## 共通規則

- 編碼 UTF-8，第一列是表頭，換行是 `\n`。
- 每個檔案是一個代號，路徑 `data/<資料集>/<代號>.csv`，例如 `data/prices/2330.csv`。
- 依第一欄（主鍵）由舊到新排序，主鍵不重複。
- 日期是台北時間的交易日，格式 `YYYY-MM-DD`；月份格式 `YYYY-MM`。
- 數字沒有千分位逗號、沒有正號、沒有多餘的 0（`1065.00` 寫成 `1065`）。負數前面有 `-`。
- 空字串代表沒有這個值。
- `source` 是這一列的來源：`twse`（證交所）、`twse-openapi`（證交所開放資料）、`finmind`（FinMind）。
  同一列兩邊都有時留證交所的；FinMind 只補證交所缺的列。
- 股價是當天實際成交價，沒有還原。算報酬請用 `reader.adjusted_close()` 把配息和分割還原進去。

## prices：日成交資訊

| 欄位 | 意義 | 單位 |
|---|---|---|
| date | 交易日 | |
| open, high, low, close | 開盤、最高、最低、收盤價 | 元 |
| change | 收盤價和前一個交易日收盤價的差（除權息日證交所記 0） | 元 |
| volume_shares | 成交股數 | 股（不是張，1 張 = 1000 股） |
| turnover_ntd | 成交金額 | 元 |
| transactions | 成交筆數 | 筆 |

## institutional：三大法人買賣超

| 欄位 | 意義 | 單位 |
|---|---|---|
| date | 交易日 | |
| foreign_net | 外資買賣超，含外資自營商 | 股，正數是買超 |
| trust_net | 投信買賣超 | 股 |
| dealer_net | 自營商買賣超（自行買賣＋避險） | 股 |
| total_net | 三大法人合計，等於上面三欄相加 | 股 |

當天證交所有公布、但這個代號不在表上（沒有法人交易）時記 0。

## margin：融資融券

單位都是**張**（1 張 = 1000 股；ETF 和股票一樣）。

| 欄位 | 意義 |
|---|---|
| date | 交易日 |
| margin_buy | 融資買進 |
| margin_sell | 融資賣出 |
| margin_cash_repay | 融資現金償還 |
| margin_balance | 融資今日餘額 |
| short_sell | 融券賣出 |
| short_cover | 融券買進（回補） |
| short_stock_repay | 融券現券償還 |
| short_balance | 融券今日餘額 |
| offset | 資券互抵 |

## revenue：月營收（ETF 沒有）

| 欄位 | 意義 | 單位 |
|---|---|---|
| month | 營收所屬月份（公司在下個月 10 日前公布） | |
| revenue_k | 當月營收 | 千元 |
| revenue_last_year_k | 去年同月營收 | 千元 |
| yoy_pct | 年增率 | %，63.53 代表 63.53% |
| mom_pct | 月增率 | % |

## dividends：除權息

| 欄位 | 意義 | 單位 |
|---|---|---|
| ex_date | 除權息交易日 | |
| cash_dividend_per_share | 每股現金股利（只有純除息 `type=息` 才填） | 元 |
| type | `息`、`權` 或 `權息` | |
| rights_and_dividend | 證交所的「權值＋息值」 | 元 |
| before_close | 除權息前一天收盤價 | 元 |
| reference_price | 除權息參考價 | 元 |

## splits：股票分割（或反分割）

| 欄位 | 意義 | 單位 |
|---|---|---|
| date | 分割後恢復交易的第一天 | |
| type | 例如 `分割` | |
| before_price | 分割前最後收盤價 | 元 |
| after_price | 分割後參考價 | 元 |
| ratio | before_price / after_price，0050 在 2025-06-18 一拆四所以是 4 | |

## fetch_log.csv

每次執行每個資料集、每個代號一列：`run_at, mode, dataset, code, source, rows_changed, note`。
`source=none` 代表兩個來源都抓不到，note 寫原因。只留最近 2000 列。

## 涵蓋範圍

預設代號：0050、006208、00878、2330。日成交、三大法人、融資融券、除權息、分割從 2015-01-01 起（00878 從 2020 上市起）；
月營收從 2014 年起。

## 讀取範例

```python
# 在 Stock-Toolkits 外的專案：把 tw_data 資料夾複製過去，或 pip install git+https://github.com/asainupercy-cloud/Stock-Toolkits
from tw_data import reader

reader.check_version()                       # 格式版本不合會直接報錯
prices = reader.load("prices", "2330")       # 從 GitHub 讀最新資料
prices = reader.load("prices", "2330", base="path/to/data")   # 測試時讀本機資料夾
adj = reader.adjusted_close(prices, reader.load("dividends", "2330"), reader.load("splits", "2330"))
```

## 變更紀錄

- 版本 1（2026-12-24）：第一版。
- 2026-12-24：加入 margin（融資融券）。新抓的資料某欄空白時保留舊值；分割比例接近簡單分數時取分數（0050 是 4）。
  停牌日不再補 0 的三大法人列。
