# lesson-sync — レッスン予約の自動同期システム

Preply / italki / Calendly の予約を **Googleカレンダーをハブ（中心）** にして同期し、
どこかで予約が入ったら他のプラットフォームの枠が自動で閉じるようにする仕組みです。

```
Preply予約 ──(公式連携)──→ ┌──────────────┐ ──(公式機能)──→ Preplyの枠が閉じる
Calendly予約 ─(公式連携)──→ │ Googleカレンダー │ ──(公式機能)──→ Calendlyの枠が閉じる
italki予約 ──(このスクリプト)→ └──────────────┘ ──(メール通知)──→ italkiは手動で閉じる
```

- **Preply ⇔ Calendly**: 設定だけで完全自動（ステップ1・2）
- **italki → Preply/Calendly**: このスクリプトが30分おきに同期して自動ブロック（ステップ3〜6）
- **Preply/Calendly → italki**: italkiには公式の方法がないため、メール通知を見て手動で閉じる

---

## ステップ1: PreplyとGoogleカレンダーをつなぐ（約5分）

1. Preplyに講師としてログイン
2. **カレンダー → 空き時間の設定（Set up availability）→ Google Calendar settings** を開く
3. Googleアカウント（yuya.h0710@gmail.com）で接続を許可する
4. **「Googleカレンダーの予定で空き状況をブロックする」**（Allow Google Calendar events to block your availability）を必ずONにする

これで、①Preplyの予約がGoogleカレンダーに載る、②Googleカレンダーの予定がある時間はPreplyの枠が自動で閉じる、の両方が有効になります。

## ステップ2: CalendlyとGoogleカレンダーをつなぐ（約5分）

1. Calendlyにログイン
2. 右上のメニュー → **Settings → Calendar Connections（カレンダー接続）** を開く
3. **Google Calendar** を接続（同じGoogleアカウントを使う）
4. 同じ画面の **「Check for conflicts（重複を確認するカレンダー）」** に、ステップ1と同じカレンダーが選ばれていることを確認
5. **「Add to calendar（予定の追加先）」** も同じカレンダーにする

**ここまでの動作確認**: Googleカレンダーに手動で「テスト」という予定を明日の時間帯に入れてみて、
PreplyとCalendlyの予約ページでその時間が選べなくなっていればOK（確認後はテスト予定を削除）。

## ステップ3: italkiのカレンダーURLを取得（約3分）

1. italkiに講師としてログイン
2. **レッスン管理 → カレンダー** を開く
3. カレンダー設定（歯車アイコンなど）から **「iCalendarフィード / Subscribe to calendar」** のURLをコピー
   - `https://...calendar...ics` のような形のURLです
4. このURLは**パスワードと同じ扱いの秘密情報**です。他人に教えないでください

## ステップ4: Google Cloudの設定（約15分・無料）

スクリプトがあなたのGoogleカレンダーに書き込むための「ロボット用アカウント」を作ります。

1. https://console.cloud.google.com/ にGoogleアカウントでログイン
2. 画面上部の **プロジェクトを選択 → 新しいプロジェクト** → 名前を `lesson-sync` にして作成
3. 左メニュー **APIとサービス → ライブラリ** → 「Google Calendar API」を検索して **有効にする**
4. 左メニュー **APIとサービス → 認証情報** → **認証情報を作成 → サービスアカウント**
   - 名前: `lesson-sync-bot` → 作成して続行 → ロールはスキップでOK → 完了
5. 作成されたサービスアカウントをクリック → **キー** タブ → **鍵を追加 → 新しい鍵を作成 → JSON** → 作成
   - JSONファイルがダウンロードされます。**このファイルも秘密情報です**
6. サービスアカウントのメールアドレス（`lesson-sync-bot@....iam.gserviceaccount.com`）をコピー
7. **Googleカレンダー**（calendar.google.com）を開く → 対象カレンダーの **設定と共有** →
   **特定のユーザーとの共有** → 6のメールアドレスを追加 → 権限は **「予定の変更」** を選ぶ

## ステップ5: Gmailのアプリパスワードを発行（約5分）

通知メールを送るための専用パスワードです。

1. https://myaccount.google.com/security で **2段階認証プロセス** をON（まだの場合）
2. https://myaccount.google.com/apppasswords を開く
3. アプリ名に `lesson-sync` と入力して作成
4. 表示される **16桁のパスワード** をコピー（スペースは除く）

## ステップ6: 動作テスト（ローカル）

ターミナルでこのフォルダに移動して:

```bash
cd ~/AI_projects/lesson-sync

# 初回のみ: 仮想環境を作ってライブラリをインストール
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 設定ファイルを作る
cp .env.example .env
# → .env をエディタで開いて、ステップ3〜5で取得した値を入力
#    GOOGLE_SERVICE_ACCOUNT_JSON にはJSONファイルの中身を丸ごと1行で貼り付け

# 実行！
python sync.py
```

「同期完了！」と表示され、Googleカレンダーにitalkiのレッスンが現れれば成功です。

## ステップ7: GitHubで自動実行（約10分）

1. https://github.com/ でアカウント作成（未取得の場合）
2. **New repository** → 名前 `lesson-sync` → **Private（非公開）** を必ず選択 → 作成
3. ターミナルで:
   ```bash
   cd ~/AI_projects/lesson-sync
   git add .
   git commit -m "初回セットアップ"
   git branch -M main
   git remote add origin https://github.com/あなたのユーザー名/lesson-sync.git
   git push -u origin main
   ```
4. GitHubのリポジトリページ → **Settings → Secrets and variables → Actions** →
   **New repository secret** で以下を1つずつ登録（.envと同じ値）:
   - `ITALKI_ICAL_URL`
   - `GOOGLE_CALENDAR_ID`
   - `GOOGLE_SERVICE_ACCOUNT_JSON`（JSONの中身を丸ごと貼り付け）
   - `GMAIL_ADDRESS`
   - `GMAIL_APP_PASSWORD`
5. リポジトリの **Actions** タブ → 「lesson-sync」→ **Run workflow** で手動実行してテスト
6. 緑のチェックが付けば完了！あとは30分おきに自動で動き続けます

---

## 日々の運用

| 起きたこと | あなたがすること |
|---|---|
| Preply / Calendlyに予約が入った | メール通知が来たら **italkiの同時間帯だけ手動で閉じる**（他は自動） |
| italkiに予約が入った | 何もしなくてOK（他2つが自動で閉じる。対応不要なのでメール通知はしない）|
| italkiのレッスンがキャンセルされた | 何もしなくてOK（枠は自動で再開。対応不要なのでメール通知はしない）|

## 注意点

- italkiの予約が他に反映されるまで、終日**最大約15〜20分**かかります。その間の同時予約リスクはゼロではありません
- 定期実行はGitHubのスケジューラではなく、**ロリポップのcron**（毎時05・20・35・50分）が起動役です（GitHub無料プランのスケジューラは大幅に間引かれるため）。時間帯による間引きはせず、終日この頻度で動きます
- このリポジトリは**公開（Public）**にしてあります。GitHub Actionsの実行時間が無制限・無料になるためです。秘密情報（トークン・パスワード類）はすべてGitHub Secretsとロリポップ側の環境変数にあり、コードには一切含まれていません
- ロリポップのトリガーにはPATを直書きせず、cron実行環境の `GITHUB_TOKEN` にActions実行専用のトークンを設定してください
- Googleカレンダー上の「【italki】」で始まる予定は自動管理なので手で編集・削除しないでください
- レッスン前後のバッファ（休憩時間）は3プラットフォームで同じ設定にしておくのがおすすめです
- うまく動かないときは GitHub の **Actions** タブでエラーログを確認できます
