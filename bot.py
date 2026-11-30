"""SprintLab classroom request workflow and Telegram long polling."""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

DB = Path(__file__).with_name("requests.sqlite")
WIKI = "https://kazyargit.github.io/sprintlab-wiki/"
STAGES = ("Анализ требований", "Разработка", "Тестирование", "Внедрение", "Завершена")


def connection(db=DB):
    conn = sqlite3.connect(db, timeout=5)
    conn.execute("""CREATE TABLE IF NOT EXISTS requests (
        id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, description TEXT NOT NULL,
        stage INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        event_id INTEGER UNIQUE, last_transition INTEGER
    )""")
    return conn


def answer(chat, message, dashboard=None, db=DB, event_id=None):
    command, _, value = message.strip().partition(" ")
    command = command.split("@", 1)[0].lower()
    value = value.strip()
    if command in ("/start", "/help"):
        return ("СпринтЛаб. /new описание — зарегистрировать заявку. "
                "/status номер — узнать стадию. /next номер — отметить завершение текущей стадии. "
                "/wiki — документация. /dashboard — аналитика.")
    if command == "/wiki":
        return WIKI
    if command == "/dashboard":
        return dashboard or "Дашборд открывается локально в комплекте СпринтЛаб."
    if command == "/new":
        if not 10 <= len(value) <= 500:
            return "После /new опишите изменение или дефект (10–500 символов)."
        with closing(connection(db)) as conn, conn:
            conn.execute("INSERT OR IGNORE INTO requests(owner, description, event_id) VALUES (?, ?, ?)",
                         (chat, value, event_id))
            if event_id is not None:
                number = conn.execute("SELECT id FROM requests WHERE event_id=?", (event_id,)).fetchone()[0]
            else:
                number = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        return f"Заявка № {number} зарегистрирована. Стадия — {STAGES[0]}."
    if command in ("/status", "/next"):
        if not value.isascii() or not value.isdecimal() or len(value) > 12:
            return f"Укажите целый номер заявки. Пример — {command} 1."
        number = int(value)
        with closing(connection(db)) as conn, conn:
            if command == "/next":
                conn.execute("UPDATE requests SET stage=stage+1, last_transition=? "
                             "WHERE owner=? AND id=? AND stage<? "
                             "AND (? IS NULL OR last_transition IS NULL OR last_transition < ?)",
                             (event_id, chat, number, len(STAGES)-1, event_id, event_id))
            row = conn.execute("SELECT stage FROM requests WHERE owner=? AND id=?", (chat, number)).fetchone()
        if row is None:
            return "Заявка с таким номером в этом чате отсутствует."
        return f"Заявка № {number}. Стадия — {STAGES[row[0]]}."
    return "Команды доступны по /help."


def public_rows(db=DB):
    if not db.exists():
        return []
    with closing(connection(db)) as conn:
        return [(i, t, STAGES[s]) for i,t,s in conn.execute(
            "SELECT id,created_at,stage FROM requests ORDER BY id DESC LIMIT 100")]


def telegram(token, method, body, timeout=30):
    req = Request(f"https://api.telegram.org/bot{token}/{method}",
                  json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urlopen(req, timeout=timeout) as response:
        result = json.load(response)
    if not result.get("ok"):
        raise RuntimeError("Telegram rejected the request")
    return result["result"]


def main():
    token = os.getenv("SPRINTLAB_TOKEN")
    dashboard = os.getenv("SPRINTLAB_DASHBOARD_URL", "")
    location = urlsplit(dashboard)
    if not token or location.scheme != "https" or not location.hostname or location.username:
        raise SystemExit("Provide SPRINTLAB_TOKEN and an HTTPS SPRINTLAB_DASHBOARD_URL")
    offset = None
    try:
        while True:
            params = {"timeout": 20, "allowed_updates": ["message"]}
            if offset is not None:
                params["offset"] = offset
            for update in telegram(token, "getUpdates", params):
                message = update.get("message", {})
                chat = message.get("chat", {})
                if message.get("text") and chat.get("type") == "private":
                    reply = answer(chat["id"], message["text"], dashboard, event_id=update["update_id"])
                    telegram(token, "sendMessage", {"chat_id": chat["id"], "text": reply})
                offset = update["update_id"] + 1
    except (OSError, RuntimeError):
        raise SystemExit("Telegram is unavailable. Verify the token and that webhook mode is disabled.") from None


if __name__ == "__main__":
    main()
