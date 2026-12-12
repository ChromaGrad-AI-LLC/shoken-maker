# 商圏メーカー

**▶ https://shoken-maker.vercel.app/**

地図をクリックして円を描くと、円内の**人口・世帯数・年齢構成・人口ピラミッド**がその場で出る無料の商圏分析ツール。登録不要・全国対応。出店検討・チラシ配布圏・営業テリトリーの初期スクリーニングに。

- 人口・世帯数・男女比・平均年齢（円内の人口加重平均）
- 年齢3区分＋**人口ピラミッド（5歳階級×男女）**
- 住所検索でどこへでもジャンプ（地理院 AddressSearch API）
- URLに状態が入るのでそのままシェア可能（`?lat=..&lng=..&r=..`）
- 完全静的サイト。サーバ計算ゼロ、外部送信は地図タイル・住所検索・地点→市区町村の逆ジオコーダ（いずれも国土地理院）のみ

### v2: 業種を選ぶと出店レポート（2026-12）

業種を選ぶと、開業する人が決めたいことの順に7章のレポートが出ます（印刷・PDF保存可）。

| 章 | 数字 | データ |
|---|---|---|
| 客になりそうな人は何人いるか | 業種ごとの推定（例: 整骨院＝年代別・男女別の人口×腰痛の有訴者率） | 国勢調査＋国民生活基礎調査・社会生活基本調査 |
| 誰と取り合うか | 円の中の同業の数、1軒あたりの人数、全国平均との比 | 経済センサス-活動調査（2021） |
| 住宅地か、勤め先の街か | （住む人＋働く人）÷住む人 | 国勢調査＋経済センサス |
| 売上はどれくらいか | 同業の平均的な規模の店の月商の幅 | 経済センサス（立地余命と同じモデル `web/estimate.js`） |
| いくら使える街か | 市区町村の1人あたり課税対象所得 | 市町村税課税状況等の調 |
| チラシで届けるなら | 全世帯に配る部数・費用・反響の見込み | ポスティング部数計算機と同じ計算 `web/posting.js` |
| 家賃の目安と、人の流れ | 円の中の地価公示（商業地・住宅地の中央値と前年比）、近くの駅の乗降客数 | 地価公示2026・国土数値情報 S12（2024年度） |
| 5年後・10年後 | 2015→2020年の円の中の増減、2020→2025年の市区町村の増減、2035・2050年の円の中の人口と65歳以上の割合 | 国勢調査2015/2020/2025、国交省 1kmメッシュ将来推計人口（R6） |

数字ごとに根拠の印（公表統計／公表統計から導出／仮置き）を付けています。

精度を上げた点（2026-12）:

- 人口・年齢は2025年国勢調査の市区町村の伸び（男女・5歳階級）で今に寄せる（`web/data2/now.json`）
- 円の中の割合は、セルが円に入る面積の割合を厳密に出し、さらに250mメッシュの人口の偏りで重みづけ（`web/data2/q250/`）
- 客の数は距離で重みづけした値も出す（業種ごとの `reach`、仮置き）
- 同業の比較は全国平均に加えて「似た密度の街」の平均（`web/data2/bins.json`）
- 有訴者率・売上は都道府県の差で補正（`web/data2/pref.json`）

```bash
python3 -I scripts/v2/build_now.py       # 2025年国勢調査の伸び → web/data2/now.json
python3 -I scripts/v2/build_pop2015.py   # 2015年500mメッシュ(T001177) → web/data2/pop2015/
python3 -I scripts/v2/build_q250.py      # 250mメッシュ(T001196) → web/data2/q250/
python3 -I scripts/v2/build_points.py    # 地価公示・駅乗降客数 → web/data2/landprice.json, stations2.json
python3 -I scripts/v2/build_future.py    # 1kmメッシュ将来推計 → web/data2/future/
python3 -I scripts/v2/build_pref.py      # 都道府県の補正 → web/data2/pref.json
python3 -I scripts/build_bins.py         # 似た密度の街 → web/data2/bins.json
```

### US版（`web/us/`）

同じ画面でアメリカの円を数えます。単位は500mメッシュではなく Census の block group（人口の中心点が円の中なら数える）。
人口・世帯・年齢・所得は ACS 2020–2024 5年推計、働く人は LEHD LODES8、同業は ZIP Code Business Patterns 2023、
売上は 2022 Economic Census の州別、人口の増減は郡の Vintage 2025 推計。
車社会に合わせて、半径は¼〜15マイル（マイル表示）、来店の距離は車で来る前提で長めに置き、円の中で車通勤が少ないほど
（ACS B08301 の通勤手段）短くする（`reachFor`、仮置き）。地図は USGS The National Map、検索は Photon（OSM）。

```bash
python3 -I scripts/us/build_us.py   # raw/us/ → web/us/data, web/us/biz, national/county/sales.json
node scripts/test_us.mjs
```

```bash
python3 scripts/build_v2.py        # web/data2/ を組み立てる（立地余命の生成物＋scripts/v2/out の率・市区町村）
node scripts/test_report.mjs       # レポートの純関数とデータの整合
```

## 使い方（ローカル）

```bash
python3 -m http.server 8137 -d web
# → http://localhost:8137 を開き、地図をクリック。半径スライダで300m〜5km
```

## データパイプライン

2020年国勢調査の500mメッシュ統計（e-Stat 統計GIS）を1次メッシュ単位で前集計した静的JSONを、
円が掛かった分だけ遅延ロードします（全国150メッシュ・計65MB、1操作で読むのは数MB）。

```bash
python3 scripts/fetch_mesh.py --sweep               # 総数・世帯(T001141)を全国分取得
STATS_ID=T001173 python3 scripts/fetch_mesh.py 5339 # 5歳階級×男女(T001173)を同コードで取得
python3 scripts/build_data.py                       # 両zipをマージ → web/data/{1次メッシュ}.json
node scripts/test_mesh.mjs                          # 座標計算・集計の検証(17本)
```

全国合計は国勢調査確定値（126,146,099人）と差883人（0.0007%）まで一致することをテストで確認しています。

## 精度の注意

- **常住（夜間）人口**です。昼間人口ではありません
- 2020年国勢調査は都心部で**年齢不詳率が高い**（例: 新宿駅1km圏で約15%）。ピラミッドの合計は
  総人口に一致せず、差分をUIに注記表示します
- 秘匿セル（人口僅少）は年齢内訳が合算先メッシュに計上されるため、円境界付近で僅かな誤差があります
- 円内判定はセルが円に入る面積の割合（境界のセルは細かい格子で数える）を、250mメッシュの人口の割合で重みづけした按分です

## 出典・ライセンス

- コード: [MIT License](LICENSE)
- 統計データ: 総務省統計局「令和2年国勢調査」500mメッシュ（[e-Stat 統計GIS](https://www.e-stat.go.jp/gis)）を加工して作成
- 地図タイル: [地理院タイル](https://maps.gsi.go.jp/development/ichiran.html)（淡色・標準・写真を切り替え）
- 住所検索: 国土地理院 AddressSearch API

## ロードマップ

昼間人口・人口増減（2015年比）・地価公示・駅乗降客数などのレイヤー計画と、e-StatメッシュstatsIdの
調査結果は [docs/roadmap.md](docs/roadmap.md) を参照。
