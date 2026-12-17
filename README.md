# daily-study

毎日 1 回、Slack ワークフローの Webhook に次の内容を投稿する。

- SpeakerDeck のプログラミングカテゴリから選んだスライド 3 件
- 書籍 1 冊と、Claude が Web 調査をもとに書いた要約

設計の経緯と判断理由は [docs/implementation-plan.md](docs/implementation-plan.md) にある。

## 動作の概要

- launchd が毎日 8:50 にジョブを起動し、9:00:30 に投稿する。
- Mac がスリープしていた日は、開いた時点で投稿する。12:00 を過ぎて開いた日は投稿しない。
- 投稿は 1 日 1 回。Mac を開かなかった日の分を、後からまとめて投稿することはない。
- 曜日や祝日の判定はしない。Mac を 12:00 までに開いた日に投稿される。
- 投稿の後に、次回以降に使う要約を 3 冊分になるまで生成しておく。

## 必要なもの

- macOS
- Python 3.11 以上（標準ライブラリのみ使用）
- Claude Code CLI（`claude`）にログイン済みであること

## セットアップ

1. `.env.example` を `.env` にコピーし、Webhook URL を書く。

   ```sh
   cp .env.example .env && chmod 600 .env
   ```

2. 設定を確認する。

   ```sh
   python3 -m daily_study status
   python3 -m daily_study run --dry-run
   ```

3. 要約ストックを用意する（1 冊あたり数分かかる）。

   ```sh
   python3 -m daily_study refill-stock
   ```

4. launchd に登録する。

   ```sh
   scripts/install.sh
   ```

## コマンド

| コマンド | 内容 |
| --- | --- |
| `python3 -m daily_study run` | 当日分を投稿する。launchd が実行するのはこれ |
| `python3 -m daily_study run --dry-run` | 投稿せず、送信内容を表示する。履歴やストックは変えない |
| `python3 -m daily_study run --force` | 8:50〜12:00 の時間帯の判定を行わずに投稿する。投稿済みの日は何もしない |
| `python3 -m daily_study refill-stock` | 要約ストックを補充する |
| `python3 -m daily_study refill-books --count 30` | 書籍の候補プールに追加する |
| `python3 -m daily_study status` | ストック・候補プール・履歴の状態を表示する |

## 運用

### 投稿されなかったとき

1. `logs/YYYY-MM.log` を確認する。launchd 経由の出力は `logs/launchd.err.log` にも残る。
2. 原因を取り除いたら、手動で投稿する。12:00 を過ぎている場合は `--force` を付ける。

   ```sh
   python3 -m daily_study run --force
   ```

失敗時は macOS の通知でも知らせる。

### 止める・再開する

```sh
scripts/uninstall.sh   # 止める
scripts/install.sh     # 再開する
```

### 投稿時刻を変える

`config.toml` の `post_time` を変える。起動時刻（8:50）も変える場合は、`config.toml` の `start_time` と `launchd/local.daily-study.post.plist.template` の両方を変えてから `scripts/install.sh` を実行する。

### 書籍の候補を増やす・外す

- 候補は `data/books.json` にある。不要な書籍は行ごと削除してよい。
- 未使用の候補が 20 冊を下回ると通知が出る。`refill-books` で追加すると、追加された書籍の一覧が表示される。
- 追加分は Claude が挙げたもので、書名や著者名が誤っていることがある。確認してから使う。

### Webhook URL を変える

`.env` の `SLACK_WORKFLOW_WEBHOOK_URL` を書き換える。Slack ワークフローの変数は次の 6 つで、すべてテキスト。

`slido_url1` / `slido_url2` / `slido_url3` / `book_title` / `book_author` / `book_content`

スライドが 3 件に満たない日は、足りない分を空文字で送る。

## データ

| パス | 内容 | git 管理 |
| --- | --- | --- |
| `data/books.json` | 書籍の候補プール | しない |
| `data/history.json` | 投稿済みのスライドと書籍、要約不可になった書籍 | しない |
| `data/summaries/` | 要約ストック。本文とソース一覧 | しない |
| `data/summaries/posted/` | 投稿済みの要約 | しない |
| `data/deck_cache.json` | スライドの投稿日のキャッシュ | しない |
| `data/queue/` | 当日分の投稿内容。投稿が済むと消える | しない |
| `logs/` | 実行ログ | しない |

`data/` は git 管理の対象外なので、別の Mac に移すときはディレクトリごとコピーする。`data/history.json` を消すと、同じスライドや書籍がもう一度投稿される。

## テスト

```sh
python3 -m unittest discover -s tests -t .
```

外部への通信や `claude` の実行は行わない。
