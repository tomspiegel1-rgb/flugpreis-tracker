"""Tägliche Nachricht per Telegram, Fallback per E-Mail."""
from __future__ import annotations

import html
import logging
import smtplib
from email.message import EmailMessage

from .config import Config, secret
from .http import request_json, ssl_context
from .scoring import fmt_hours

log = logging.getLogger(__name__)


def eur(x: float | None) -> str:
    if x is None:
        return "–"
    return f"{x:,.0f} €".replace(",", ".")


def ddmm(iso: str | None) -> str:
    return f"{iso[8:10]}.{iso[5:7]}." if iso else "?"


def offer_line(o: dict) -> str:
    out, back = o.get("out") or {}, o.get("back") or {}
    stops = out.get("stops")
    parts = [", ".join(o.get("airlines") or []) or "?"]
    if stops is not None:
        parts.append("Direktflug" if stops == 0 else f"{stops} Stopp" + ("s" if stops > 1 else ""))
    if out.get("duration"):
        parts.append(fmt_hours(out["duration"]))
    if o.get("seller"):
        parts.append(f"bei {o['seller']}")
    return " · ".join(parts)


def compose(cfg: Config, view: dict, run_info: dict) -> tuple[str, str, bool]:
    """(Betreff, Text in einfachem HTML, ist_alarm)."""
    url = cfg.general.get("dashboard_url", "")
    n = view.get("travelers", 2)
    lines = [f"<b>✈️ FRA → Vietnam · {ddmm(view['today'])}{view['today'][:4]}</b>"]
    alerts = view.get("alerts") or []
    if alerts:
        lines.append("")
        lines.append("<b>🚨 Preisalarm</b>")
        lines += [f"• {html.escape(a)}" for a in alerts]
    g = view.get("grid")
    if g and g["top"]:
        lines += ["", f"<b>Günstigste Kombinationen</b> ({g['fresh']} von {g['total']} heute geprüft, max. 1 Stopp)"]
        for t in g["top"][:5]:
            diff = t["price_pp"] - t["prev"] if t.get("prev") else 0
            trend = "" if abs(diff) < 1 else f" {'▼' if diff < 0 else '▲'}{abs(diff):.0f}"
            lines.append(f"• <b>{eur(t['price_pp'])}</b> {t['dest']} {ddmm(t['dep_date'])}–{ddmm(t['ret_date'])} "
                         f"({t['stay']} Tage){trend}")
    for track, info in view["tracks"].items():
        b = info.get("best_rec")
        lines.append("")
        lines.append(f"<b>{html.escape(info['label'])}</b>")
        if not b:
            lines.append("Noch keine empfohlene Verbindung.")
            continue
        lines.append(f"<b>{eur(b['price_pp'])} p. P.</b> · {eur(b['price_pp'] * n)} für {n}")
        lines.append(f"{html.escape(b['route'])} · {ddmm(b['dep_date'])}–{ddmm(b['ret_date'])} ({b['stay']} Tage)")
        lines.append(html.escape(offer_line(b)))
        y = info.get("yesterday_rec")
        trend = []
        if y:
            diff = b["price_pp"] - y
            trend.append("unverändert ggü. gestern" if abs(diff) < 1 else
                         f"{'▼' if diff < 0 else '▲'} {eur(abs(diff))} ggü. gestern")
        if info.get("low_rec"):
            trend.append(f"Tiefstwert bisher {eur(info['low_rec'])}")
        if trend:
            lines.append(" · ".join(trend))
        if b.get("booking_link"):
            lines.append(f'<a href="{html.escape(b["booking_link"])}">Zum Angebot</a>')
    if run_info.get("status") not in ("ok", None):
        lines.append("")
        lines.append(f"⚠️ Letzter Lauf: {html.escape(run_info.get('status', ''))} "
                     f"{html.escape(run_info.get('message') or '')} – Dashboard zeigt den letzten Stand.")
    if url:
        lines.append("")
        lines.append(f'<a href="{html.escape(url)}">📊 Dashboard öffnen</a>')
    best_a = (view["tracks"].get("A") or {}).get("best_rec")
    subject = ("🚨 Preisalarm: " if alerts else "Flugpreise: ") + (
        f"FRA–Vietnam ab {eur(best_a['price_pp'])} p. P." if best_a else "FRA–Vietnam")
    return subject, "\n".join(lines), bool(alerts)


def send_telegram(text: str) -> None:
    token, chat = secret("TELEGRAM_BOT_TOKEN"), secret("TELEGRAM_CHAT_ID")
    request_json(
        f"https://api.telegram.org/bot{token}/sendMessage",
        method="POST",
        data={"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True},
        timeout=20,
    )


def send_email(subject: str, html_text: str) -> None:
    host = secret("SMTP_HOST") or "smtp.gmail.com"
    port = int(secret("SMTP_PORT") or 465)
    user, pw = secret("SMTP_USER"), secret("SMTP_PASSWORD")
    to = secret("EMAIL_TO") or user
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    import re
    msg.set_content(re.sub(r"<[^>]+>", "", html_text))
    msg.add_alternative(f"<div style='font-family:sans-serif'>{html_text.replace(chr(10), '<br>')}</div>",
                        subtype="html")
    ctx = ssl_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ctx, timeout=30) as s:
            s.login(user, pw)
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=30) as s:
            s.starttls(context=ctx)
            s.login(user, pw)
            s.send_message(msg)


def telegram_ready() -> bool:
    return bool(secret("TELEGRAM_BOT_TOKEN") and secret("TELEGRAM_CHAT_ID"))


def email_ready() -> bool:
    return bool(secret("SMTP_USER") and secret("SMTP_PASSWORD"))


def send_daily(cfg: Config, view: dict, run_info: dict) -> str:
    subject, text, is_alert = compose(cfg, view, run_info)
    a = cfg.alerts
    if run_info.get("mode") == "mock":
        log.info("Mock-Modus: keine Nachricht verschickt.\n%s", text)
        return "mock (nicht gesendet)"
    if telegram_ready() and (a.get("telegram_daily", True) or is_alert):
        send_telegram(text)
        return "telegram"
    if email_ready() and a.get("email_fallback", True):
        send_email(subject, text)
        return "email"
    return "keine Benachrichtigung eingerichtet"
