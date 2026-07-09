"""
italki → Googleカレンダー 高速同期スクリプト

30分おきに実行され、以下を行います:
  1. italkiのiCalフィードから今後のレッスン予約を取得
  2. Googleカレンダーに「予定あり」イベントとして反映
     （→ Preply / Calendly が自動でその時間の枠を閉じる）
  3. キャンセルされたレッスンはGoogleカレンダーからも削除（→ 枠が再開）
  4. 新しい予約・キャンセルをGmailで通知
  5. italki以外の新しい予定（Preply/Calendlyの予約）を見つけたら
     「italkiの枠を手動で閉じてください」というリマインドを送信

必要な環境変数（GitHub Secrets / ローカルは .env ファイル）:
  ITALKI_ICAL_URL              italkiのiCalフィードURL（秘密情報）
  GOOGLE_CALENDAR_ID           対象カレンダーのID（例: yuya.h0710@gmail.com）
  GOOGLE_SERVICE_ACCOUNT_JSON  サービスアカウントのJSONキーの中身
  GMAIL_ADDRESS                通知の送信元Gmailアドレス
  GMAIL_APP_PASSWORD           Gmailのアプリパスワード（16桁）
  NOTIFY_EMAIL                 通知の宛先（省略時は GMAIL_ADDRESS と同じ）
"""

import os
import smtplib
import sys
from datetime import datetime, timedelta, timezone
from email.mime.text import MIMEText
from email.header import Header

import requests
from icalendar import Calendar
from google.oauth2 import service_account
from googleapiclient.discovery import build


def parse_iso(text):
    """GoogleカレンダーAPIの日時文字列をdatetimeに変換する（末尾Z対応）"""
    return datetime.fromisoformat(text.replace("Z", "+00:00"))

# ---------------------------------------------------------------
# 設定
# ---------------------------------------------------------------

SYNC_DAYS = 60          # 何日先までの予定を同期するか
APP_TAG = "lesson-sync" # このスクリプトが作ったイベントの目印
JST = timezone(timedelta(hours=9))

# ローカル実行時は .env ファイルから環境変数を読み込む（無ければ何もしない）
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
except ImportError:
    pass


def env(name, default=None):
    value = os.environ.get(name, default)
    if value is None:
        print(f"エラー: 環境変数 {name} が設定されていません")
        sys.exit(1)
    return value


# ---------------------------------------------------------------
# 1. italkiのiCalフィードを取得して解析
# ---------------------------------------------------------------

def fetch_italki_lessons(ical_url):
    """italkiフィードから今後のレッスンを {UID: レッスン情報} の形で返す"""
    response = requests.get(ical_url, timeout=30)
    response.raise_for_status()
    calendar = Calendar.from_ical(response.content)

    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=SYNC_DAYS)
    lessons = {}

    for component in calendar.walk("VEVENT"):
        start = component.get("DTSTART")
        end = component.get("DTEND")
        uid = component.get("UID")
        if not (start and end and uid):
            continue

        start_dt = start.dt
        end_dt = end.dt
        # 終日予定（日付のみ）はレッスンではないのでスキップ
        if not isinstance(start_dt, datetime):
            continue
        # タイムゾーン情報がない場合はUTCとして扱う
        if start_dt.tzinfo is None:
            start_dt = start_dt.replace(tzinfo=timezone.utc)
        if end_dt.tzinfo is None:
            end_dt = end_dt.replace(tzinfo=timezone.utc)

        # 過去のレッスンと60日より先のレッスンは対象外
        if end_dt < now or start_dt > horizon:
            continue

        summary = str(component.get("SUMMARY", "italki レッスン"))
        lessons[str(uid)] = {
            "start": start_dt,
            "end": end_dt,
            "summary": summary,
        }

    return lessons


# ---------------------------------------------------------------
# 2. Googleカレンダーとの接続
# ---------------------------------------------------------------

def build_calendar_service():
    import json
    info = json.loads(env("GOOGLE_SERVICE_ACCOUNT_JSON"))
    credentials = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/calendar"]
    )
    return build("calendar", "v3", credentials=credentials, cache_discovery=False)


def list_events(service, calendar_id, only_ours):
    """カレンダーの今後60日分のイベントを取得する。

    only_ours=True のときは、このスクリプトが作ったitalkiイベントだけに絞る。
    """
    now = datetime.now(timezone.utc)
    params = {
        "calendarId": calendar_id,
        "timeMin": now.isoformat(),
        "timeMax": (now + timedelta(days=SYNC_DAYS)).isoformat(),
        "singleEvents": True,
        "maxResults": 2500,
    }
    if only_ours:
        params["privateExtendedProperty"] = f"app={APP_TAG}"

    events = []
    page_token = None
    while True:
        if page_token:
            params["pageToken"] = page_token
        result = service.events().list(**params).execute()
        events.extend(result.get("items", []))
        page_token = result.get("nextPageToken")
        if not page_token:
            break
    return events


# ---------------------------------------------------------------
# 3. 差分の反映（作成・更新・削除）
# ---------------------------------------------------------------

def sync_italki_to_google(service, calendar_id, lessons):
    """italkiのレッスンをGoogleカレンダーに反映し、変更内容を返す"""
    existing = list_events(service, calendar_id, only_ours=True)
    existing_by_uid = {}
    for event in existing:
        uid = event.get("extendedProperties", {}).get("private", {}).get("italki_uid")
        if uid:
            existing_by_uid[uid] = event

    created, updated, deleted = [], [], []

    # 新規作成・時間変更の反映
    for uid, lesson in lessons.items():
        body = {
            "summary": f"【italki】{lesson['summary']}",
            "description": "italki-syncスクリプトが自動作成した予定です。手で編集しないでください。",
            "start": {"dateTime": lesson["start"].isoformat()},
            "end": {"dateTime": lesson["end"].isoformat()},
            "transparency": "opaque",  # 「予定あり」= Preply/Calendlyがブロックする
            "extendedProperties": {
                "private": {"app": APP_TAG, "italki_uid": uid}
            },
        }
        if uid not in existing_by_uid:
            service.events().insert(calendarId=calendar_id, body=body).execute()
            created.append(lesson)
        else:
            event = existing_by_uid[uid]
            old_start = event["start"].get("dateTime", "")
            old_end = event["end"].get("dateTime", "")
            time_changed = (
                parse_iso(old_start) != lesson["start"]
                or parse_iso(old_end) != lesson["end"]
            )
            if time_changed:
                service.events().update(
                    calendarId=calendar_id, eventId=event["id"], body=body
                ).execute()
                updated.append(lesson)

    # フィードから消えたレッスン（キャンセル）を削除
    for uid, event in existing_by_uid.items():
        if uid not in lessons:
            service.events().delete(
                calendarId=calendar_id, eventId=event["id"]
            ).execute()
            deleted.append(event.get("summary", "(不明な予定)"))

    return created, updated, deleted


# ---------------------------------------------------------------
# 4. italki以外の新しい予定を検知（→ italkiを手動で閉じるリマインド）
# ---------------------------------------------------------------

def find_new_external_events(service, calendar_id):
    """Preply/Calendlyなどからの新しい予定を探し、リマインド対象を返す。

    一度通知した予定には目印（notified_by_lesson_sync）を付けて、
    同じ予定に二度通知しないようにする。
    """
    reminders = []
    now = datetime.now(timezone.utc)

    for event in list_events(service, calendar_id, only_ours=False):
        private = event.get("extendedProperties", {}).get("private", {})
        if private.get("app") == APP_TAG:
            continue  # 自分が作ったitalkiイベントは対象外
        if private.get("notified_by_lesson_sync"):
            continue  # 通知済み
        if event.get("transparency") == "transparent":
            continue  # 「予定なし」扱いのイベントは枠を塞がないので対象外
        if "date" in event.get("start", {}):
            continue  # 終日予定はレッスンではないのでスキップ

        # 目印を付ける（このスクリプトの2回目以降の実行で再通知されなくなる）
        # 権限不足で目印を付けられない場合は、重複通知を防ぐため通知せずスキップする
        try:
            service.events().patch(
                calendarId=calendar_id,
                eventId=event["id"],
                body={"extendedProperties": {"private": {"notified_by_lesson_sync": "1"}}},
            ).execute()
        except Exception as error:
            print(f"警告: カレンダー {calendar_id} に書き込めません（権限を「予定の変更」にしてください）: {error}")
            continue

        # 直近2時間以内に作られた予定だけ通知する。
        # （初回実行時に、昔からある予定に大量通知しないための工夫）
        created_str = event.get("created")
        if created_str:
            created_at = parse_iso(created_str)
            if now - created_at > timedelta(hours=2):
                continue

        reminders.append(event)

    return reminders


# ---------------------------------------------------------------
# 5. メール通知
# ---------------------------------------------------------------

WEEKDAYS_JA = ["月", "火", "水", "木", "金", "土", "日"]


def format_time(dt):
    local = dt.astimezone(JST)
    weekday = WEEKDAYS_JA[local.weekday()]
    return local.strftime(f"%m月%d日({weekday}) %H:%M")


def send_email(subject, body):
    sender = env("GMAIL_ADDRESS")
    password = env("GMAIL_APP_PASSWORD")
    to = os.environ.get("NOTIFY_EMAIL") or sender

    message = MIMEText(body, "plain", "utf-8")
    message["Subject"] = Header(subject, "utf-8")
    message["From"] = sender
    message["To"] = to

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as server:
        server.login(sender, password)
        server.sendmail(sender, [to], message.as_string())
    print(f"メール送信: {subject}")


def event_time_label(event):
    start = event.get("start", {}).get("dateTime")
    if not start:
        return "(時間不明)"
    return format_time(parse_iso(start))


# ---------------------------------------------------------------
# メイン処理
# ---------------------------------------------------------------

def main():
    ical_url = env("ITALKI_ICAL_URL")
    calendar_id = env("GOOGLE_CALENDAR_ID")

    print("italkiのフィードを取得中...")
    lessons = fetch_italki_lessons(ical_url)
    print(f"今後{SYNC_DAYS}日間のitalkiレッスン: {len(lessons)}件")

    service = build_calendar_service()

    created, updated, deleted = sync_italki_to_google(service, calendar_id, lessons)
    print(f"作成: {len(created)}件 / 更新: {len(updated)}件 / 削除: {len(deleted)}件")

    if created:
        lines = [f"・{format_time(l['start'])}〜 {l['summary']}" for l in created]
        send_email(
            "【italki】新しい予約が入りました",
            "italkiに新しい予約が入りました。\n"
            "PreplyとCalendlyの枠は自動でブロック済みです。\n\n"
            + "\n".join(lines),
        )

    if deleted:
        send_email(
            "【italki】レッスンがキャンセルされました",
            "italkiのレッスンがキャンセルされました。\n"
            "PreplyとCalendlyの枠は自動で再開しています。\n\n"
            + "\n".join(f"・{s}" for s in deleted),
        )

    # メインカレンダーに加えて、追加の監視カレンダー（Preply スケジュール等）もチェック
    watch_ids = [calendar_id]
    extra = os.environ.get("EXTRA_WATCH_CALENDAR_IDS", "")
    watch_ids += [c.strip() for c in extra.split(",") if c.strip()]

    reminders = []
    for watch_id in watch_ids:
        reminders += find_new_external_events(service, watch_id)
    if reminders:
        lines = [
            f"・{event_time_label(e)}〜 {e.get('summary', '(タイトルなし)')}"
            for e in reminders
        ]
        send_email(
            "【要対応】italkiの枠を手動で閉じてください",
            "Preply/Calendlyなどから新しい予約が入りました。\n"
            "italkiの同じ時間帯の枠を手動で閉じてください。\n\n"
            + "\n".join(lines),
        )

    print("同期完了！")


if __name__ == "__main__":
    main()
