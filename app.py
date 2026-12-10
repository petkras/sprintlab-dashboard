"""Dash analytics and SprintLab's shared classroom request register."""
import base64
import hashlib
import hmac
import io
import os
import random

import pandas as pd
import plotly.express as px
from dash import Dash, Input, Output, dash_table, dcc, html
from flask import jsonify, render_template, request, send_from_directory

from bot import STAGES, WIKI, answer, public_rows, telegram

METRICS = ["revenue", "cost", "tasks_done", "defects_found", "defects_fixed", "labor_hours"]
MONTHS = pd.period_range("2025-01", periods=24, freq="M")
RANDOM = random.Random(5)
DEMO = pd.DataFrame(
    [(str(m), s, RANDOM.randint(65000, 200000), RANDOM.randint(35000, 110000),
      RANDOM.randint(10, 46), 12, RANDOM.randint(4, 12), RANDOM.randint(80, 250))
     for m in MONTHS for s in STAGES[:-1]], columns=["month", "stage", *METRICS]
)
PALETTE = ["#2f6b5a", "#c08a2e", "#5e9484", "#1f4d40"]
app = Dash(__name__, title="СпринтЛаб — аналитика")
server = app.server
HERE = __import__("pathlib").Path(__file__).resolve().parent


@server.get("/mobile")
def mobile_workspace():
    return render_template("mobile.html")


@server.get("/mobile/assets/<path:name>")
def mobile_asset(name):
    return send_from_directory(HERE / "static", name)


@server.get("/mobile/registry")
def mobile_registry():
    return jsonify(public_rows())


@server.post("/telegram/webhook")
def telegram_webhook():
    token = os.getenv("SPRINTLAB_TOKEN")
    if not token or not os.getenv("DATABASE_URL"):
        return "", 503
    secret = hashlib.sha256(("sprintlab-webhook:" + token).encode()).hexdigest()
    received = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
    if not hmac.compare_digest(secret.encode(), received.encode()):
        return "", 403
    update = request.get_json(silent=True)
    if not isinstance(update, dict) or not isinstance(update.get("update_id"), int):
        return "", 400
    message = update.get("message")
    if not isinstance(message, dict):
        return "", 204
    chat = message.get("chat")
    if (not isinstance(chat, dict) or chat.get("type") != "private"
            or not isinstance(chat.get("id"), int) or not isinstance(message.get("text"), str)):
        return "", 204
    dashboard_url = "https://sprintlab-dashboard.vercel.app/"
    response = answer(chat["id"], message["text"], dashboard_url, event_id=update["update_id"])
    try:
        telegram(token, "sendMessage", {"chat_id": chat["id"], "text": response}, timeout=10)
    except (OSError, RuntimeError):
        return "", 502
    return "", 204


def parse_upload(contents):
    if not contents:
        return DEMO.copy(), "Открыт учебный набор из 96 записей."
    try:
        raw = base64.b64decode(contents.split(",", 1)[1], validate=True)
        if len(raw) > 5_000_000:
            raise ValueError
        data = pd.read_csv(io.BytesIO(raw))
        data = data[["month", "stage", *METRICS]].copy()
        dates = pd.to_datetime(data.month, format="%Y-%m", errors="raise")
        data[METRICS] = data[METRICS].apply(pd.to_numeric, errors="raise")
        if data.empty or len(data)>10000 or not data.stage.isin(STAGES[:-1]).all():
            raise ValueError
        if data[METRICS].isna().any().any() or dates.isna().any():
            raise ValueError
        data["month"] = dates.dt.strftime("%Y-%m")
        return data, f"Загружено записей — {len(data)}."
    except (ValueError, TypeError, IndexError, KeyError, UnicodeError, OverflowError):
        return DEMO.copy(), "CSV не принят. Открыт учебный набор."


def chart(figure, title):
    figure.update_layout(title=title, template="plotly_white", colorway=PALETTE,
                         height=325, margin=dict(l=48, r=24, t=57, b=42))
    return figure


app.layout = html.Main([
    html.Header([html.H1("СпринтЛаб"), html.A("Wiki проекта", href=WIKI), html.A("Приложение", href="/mobile")]),
    html.H2("Аналитика разработки"),
    html.Div([
        dcc.Upload(id="upload", children="Загрузить CSV", accept=".csv", className="upload"),
        html.Div([html.Label("Группировка"), dcc.Dropdown(id="period", options=[
            {"label": l, "value": v} for l,v in [("По месяцам","M"),("По кварталам","Q"),("По годам","Y")]
        ], value="M", clearable=False)]),
        html.Div([html.Label("Стадии разработки"),
                  dcc.Checklist(id="stage", options=list(STAGES[:-1]), value=list(STAGES[:-1]))]),
    ], className="filters"),
    html.P(id="file-message", role="status"),
    html.Div(id="kpi", className="metrics"),
    html.Div([dcc.Graph(id=id) for id in ("trend", "cost", "distribution", "scatter")], className="charts"),
    html.H2("Показатели по периодам"),
    dash_table.DataTable(id="indicators", page_size=8, sort_action="native", style_table={"overflowX":"auto"}),
    html.H2("Реестр учебных заявок"),
    html.Button("Обновить реестр", id="refresh"),
    html.P(id="registry-status", role="status"),
    dash_table.DataTable(id="registry", columns=[{"name":c,"id":c} for c in ("Номер", "Создана (UTC)", "Стадия")],
                         sort_action="native", page_size=8, style_table={"overflowX":"auto"}),
])
app.index_string = app.index_string.replace("</head>", """<style>
body{margin:0;background:#fbfaf6;color:#253d36;font:16px Nunito,Arial,sans-serif}main{max-width:1180px;margin:auto;padding:0 20px 40px}
header{background:#2f6b5a;color:white;border-bottom:3px solid #c08a2e;display:flex;align-items:center;justify-content:space-between;padding:14px 20px}
header h1{font-size:24px;margin:0}header a{color:white}h2{border-left:4px solid #c08a2e;padding-left:10px}
.filters,.metrics,.charts{display:grid;gap:12px;margin-bottom:16px}.filters{grid-template-columns:1fr 1fr 2fr}
.metrics{grid-template-columns:repeat(4,1fr)}.charts{grid-template-columns:repeat(2,minmax(0,1fr))}
.filters>div,.metrics>div,.dash-graph{border:1px solid #d8e4dc;background:white;padding:12px;border-radius:8px}
.filters label{margin-right:8px}.metrics strong{display:block;margin-top:8px;font-size:22px;color:#1f4d40}
.upload,button{cursor:pointer;color:#1f4d40}.upload{display:grid;place-items:center}
@media(max-width:720px){.filters,.charts{grid-template-columns:1fr}.metrics{grid-template-columns:1fr 1fr}}
</style></head>""")


@app.callback(
    Output("file-message","children"), Output("kpi","children"), Output("trend","figure"),
    Output("cost","figure"), Output("distribution","figure"), Output("scatter","figure"),
    Output("indicators","data"), Output("indicators","columns"), Input("upload","contents"),
    Input("period","value"), Input("stage","value")
)
def update(contents, period, stages):
    df, message = parse_upload(contents)
    df = df[df.stage.isin(stages or [])].copy()
    df["profit"] = df.revenue - df.cost
    df["Период"] = pd.to_datetime(df.month).dt.to_period(period).astype(str)
    metrics = [html.Div([label,html.Strong(f"{df[key].sum():,}".replace(","," "))]) for key,label in
               [("revenue","Выручка, ₽"),("profit","Прибыль, ₽"),
                ("tasks_done","Закрытые задачи"),("defects_fixed","Исправленные дефекты")]]
    table = df.groupby("Период")[["revenue", "cost", "profit", "tasks_done", "defects_fixed"]].sum().reset_index()
    table.columns = ["Период","Выручка, ₽","Затраты, ₽","Прибыль, ₽","Задачи","Исправлено"]
    trend = px.line(table,x="Период",y=["Выручка, ₽","Затраты, ₽"],markers=True)
    costs = px.pie(df,names="stage",values="cost")
    hist = px.histogram(table,x="Прибыль, ₽")
    scatter = px.scatter(df,x="defects_found",y="profit",size="labor_hours",color="stage",
                         labels={"defects_found":"Дефекты","profit":"Прибыль, ₽","stage":"Стадия"})
    visuals = [chart(f,t) for f,t in zip((trend,costs,hist,scatter),
        ("Доходы и расходы","Расходы по стадиям","Распределение прибыли","Прибыль и дефекты"))]
    return message, metrics, *visuals, table.to_dict("records"), [{"id":c,"name":c} for c in table.columns]


@app.callback(Output("registry","data"), Output("registry-status","children"), Input("refresh","n_clicks"))
def refresh_registry(_clicks=None):
    rows = public_rows()
    return [dict(zip(("Номер","Создана (UTC)","Стадия"), r)) for r in rows], f"Заявок в реестре — {len(rows)}."


dash_app = app
app = server


if __name__ == "__main__":
    dash_app.run(host="127.0.0.1", port=7100, debug=False)
