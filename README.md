# 建築 法律しらべ（Cloudflare Workers版）

建築に関係する **27法令だけ** を集めた公開法令集です。法令名・キーワード検索、テーマ別ブラウズ、自然な文章で聞ける「質問で探す」、運営者（そら）への要望フォームを備えます。

条文データは e-Gov 法令API から取得した全文を静的JSONとして同梱し、Cloudflare Workers の静的アセット配信で高速に返します。データベース（D1等）は使いません。

## 収録法令とその出典

法令リストとテーマ分けは、ユーザーの法律しらべ Space（`fa-lu-sirabe`）の `getconstructionlaws` アクションが返す建築関連コーナーのキュレーション（2026-11-29追加）を、2026-12-02 にそのまま取得して使っています（`scripts/catalog.py` に固定）。

| テーマ | 法令 |
|---|---|
| 建物とまちの基本ルール（4） | 建築基準法、都市計画法、消防法、景観法 |
| 設計・工事・現場（5） | 建築士法、建設業法、労働安全衛生法、電気工事士法、建設工事に係る資材の再資源化等に関する法律 |
| 住宅の売買・賃貸・マンション（6） | 宅地建物取引業法、住宅の品質確保の促進等に関する法律、長期優良住宅の普及の促進に関する法律、借地借家法、建物の区分所有等に関する法律、不動産登記法 |
| 省エネ・耐震・環境・設備（9） | 建築物のエネルギー消費性能の向上等に関する法律、建築物の耐震改修の促進に関する法律、高齢者、障害者等の移動等の円滑化の促進に関する法律、建築物における衛生的環境の確保に関する法律、浄化槽法、下水道法、廃棄物の処理及び清掃に関する法律、騒音規制法、振動規制法 |
| 土地に関わる法律（3） | 文化財保護法、農地法、宅地造成及び特定盛土等規制法 |

全27法令・3,273条。データ総量は約7.7MB（検索用JSON `search.json` は約3.9MB、gzip転送時 約0.6MB）。

## 構成

```
wrangler.toml          Worker設定（assets binding）
src/index.js           Worker本体。静的配信 + POST /api/ask
src/ask-core.js        質問→候補条文えらびのロジック（テスト共用）
public/index.html      画面（検索／テーマ／質問／要望）
public/style.css
public/app.js          検索・条文リーダー・質問・要望フォーム
public/data/index.json テーマと法令メタ（生成物）
public/data/laws/*.json 法令ごとの条文全文（生成物）
public/data/search.json 全条文の検索用データ（生成物）
scripts/catalog.py     27法令カタログ（出典つき）
scripts/fetch_laws.py  e-Govから再取得して生成物を更新する
test/search.test.mjs   検索ロジックの検証（npm test）
```

## ローカル確認

```bash
npm install
npm test          # データ整合性と検索ロジックのテスト
npm run dev       # wrangler dev（http://localhost:8787）
```

## デプロイ手順

前提：Cloudflareアカウント（無料プランで可、カード登録不要）。

```bash
npx wrangler login
npx wrangler secret put GEMINI_API_KEY   # 「質問で探す」用。既存のGemini無料枠キーを貼る
npm run deploy
```

- 公開URLは `https://kenchiku-houritsu-shirabe.<アカウント>.workers.dev` になります。
- `GEMINI_API_KEY` を未設定でもサイトは動き、「質問で探す」だけが「準備中」の案内になります。
- Gemini無料枠の上限（429）に当たると、利用者には「本日の利用上限に達しました」と表示されます。
- 要望フォームはサーバー送信ではなく、利用者のメールアプリを `mailto:fueta@muse.ai`（件名「建築 法律しらべへの要望」）で開く方式です。

## 条文データの更新（改正への追随）

```bash
npm run fetch-laws        # 全法令を再取得して public/data を再生成
npm run deploy            # 再デプロイ
```

- 1法令だけ更新したいとき: `python3 scripts/fetch_laws.py <lawId>`（他は既存ファイルを使い回します）。
- 毎日自動で回す場合は、この2コマンドを cron 等から実行してください。再デプロイまで行わないと公開側は変わりません。
- 各法令JSONには最終改正の施行日・改正法名が入っており、画面の条文ヘッダーに表示されます。

## 意匠について

法令集の背表紙を思わせる濃紺の帯と朱の印「建」を唯一の強い要素とし、本文は和紙色の地に罫線で組む索引と、明朝の条文で静かに読ませる構成にしています。見出しは Shippori Mincho、本文は標準のゴシック、条文は明朝です。
