"""Tägliche Nachricht: E-Mail über GitHub (Bericht als Issue-Kommentar, GitHub mailt ihn dem
Repo-Besitzer), Telegram und als Ersatz E-Mail über SMTP."""
from __future__ import annotations

import html
import logging
import os
import smtplib
from datetime import date, timedelta
from email.message import EmailMessage

from .config import Config, secret
from .grid import dest_minimum
from .http import request_json, ssl_context
from .scoring import fmt_hours

log = logging.getLogger(__name__)
WEEKDAYS = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]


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


def trend(now: float, before: float | None) -> str:
    diff = now - before if before else 0
    return "" if abs(diff) < 1 else f"{'▼' if diff < 0 else '▲'}{abs(diff):.0f}"


def trip_table(g: dict, dest: str) -> str:
    """Alle Reisen eines Ziels: Zeile = Hinflugtag, Spalte = Reisedauer. Bewusst eine einzige Zeile Text,
    weil GitHub und die Mail jeden Zeilenumbruch als Leerzeile zeigen würden."""
    cells = g["cells"].get(dest, {})
    lowest = min((c["p"] for c in cells.values() if c["p"]), default=None)
    out = ["<table><tr><th>Hinflug</th>" + "".join(f"<th>{n} Tage</th>" for n in g["stays"]) + "</tr>"]
    for dep in g["deps"]:
        d = date.fromisoformat(dep)
        out.append(f"<tr><td><b>{WEEKDAYS[d.weekday()]} {ddmm(dep)}</b></td>")
        for n in g["stays"]:
            ret = (d + timedelta(days=n)).isoformat()
            c = cells.get(f"{dep}|{ret}")
            if ret not in g["rets"]:
                out.append("<td></td>")
            elif not c or not c["p"]:
                out.append(f"<td>–<br><sub>{ddmm(ret)}</sub></td>")
            else:
                price = f'<a href="{html.escape(c["link"])}">{c["p"]:.0f}</a>'
                price = f"🟢 <b>{price}</b>" if c["p"] == lowest else price
                note = " ".join(x for x in (ddmm(ret) + ("*" if c["age"] else ""), trend(c["p"], c["prev"])) if x)
                out.append(f"<td>{price}<br><sub>{note}</sub></td>")
        out.append("</tr>")
    return "".join(out) + "</table>"


def compose(cfg: Config, view: dict, run_info: dict, table: bool = False) -> tuple[str, str, bool]:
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
        for d, p in sorted(dest_minimum(g).items(), key=lambda x: x[1]):
            all_p = [c["p"] for c in g["cells"][d].values() if c["p"]]
            lines += ["", f"{html.escape(cfg.dest_names.get(d, d))} ab <b>{eur(p)}</b> p. P. ({eur(p * n)} für {n}), "
                          f"teuerste Reise {eur(max(all_p))}"]
        checked = f"{g['fresh']} von {g['total']} heute geprüft"
        if table and g["stays"]:
            stay = f"{g['stays'][0]} bis {g['stays'][-1]} Tage"
            lines += ["", f"<b>Alle {g['total'] // len(g['dests'])} Reisen mit {stay}n</b> ({checked})",
                      "Preise in € pro Person, höchstens 1 Stopp je Richtung. Darunter steht der Rückflugtag und die "
                      "Änderung zur letzten Prüfung (▼ billiger, ▲ teurer). 🟢 = günstigster Preis. "
                      "Ein Klick auf den Preis zeigt die Flüge dazu."]
            for dest in g["dests"]:
                if len(g["dests"]) > 1:
                    lines += ["", f"<b>{html.escape(cfg.dest_names.get(dest, dest))}</b>"]
                lines += ["", trip_table(g, dest)]
            if g["fresh"] < g["checked"]:
                lines += ["", "* Preis von einem früheren Tag, heute nicht neu geprüft."]
        else:
            lines += ["", f"<b>Günstigste Reisen</b> ({checked}, max. 1 Stopp)"]
            for t in g["top"][:5]:
                lines.append(f"• <b>{eur(t['price_pp'])}</b> {ddmm(t['dep_date'])}–{ddmm(t['ret_date'])} "
                             f"({t['stay']} Tage) {trend(t['price_pp'], t.get('prev'))}".rstrip())
    for track, info in view["tracks"].items():
        b = info.get("best_rec")
        if g and not b:
            continue
        lines.append("")
        lines.append(f"<b>{html.escape(info['label'])}</b>")
        if not b:
            lines.append("Noch keine empfohlene Verbindung.")
            continue
        lines.append(f"<b>{eur(b['price_pp'])} p. P.</b> · {eur(b['price_pp'] * n)} für {n}")
        lines.append(f"{html.escape(b['route'])} · {ddmm(b['dep_date'])}–{ddmm(b['ret_date'])} ({b['stay']} Tage)")
        lines.append(html.escape(offer_line(b)))
        y = info.get("yesterday_rec")
        notes = []
        if y:
            diff = b["price_pp"] - y
            notes.append("unverändert ggü. gestern" if abs(diff) < 1 else
                         f"{'▼' if diff < 0 else '▲'} {eur(abs(diff))} ggü. gestern")
        if info.get("low_rec"):
            notes.append(f"Tiefstwert bisher {eur(info['low_rec'])}")
        if notes:
            lines.append(" · ".join(notes))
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
    lowest = g["top"][0]["price_pp"] if g and g["top"] else best_a and best_a["price_pp"]
    subject = ("🚨 Preisalarm: " if alerts else "Flugpreise: ") + (
        f"FRA–Vietnam ab {eur(lowest)} p. P." if lowest else "FRA–Vietnam")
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


REPORT_TITLE = "Täglicher Flugpreis-Bericht"
BOT = "github-actions[bot]"


def github_ready() -> bool:
    return bool(secret("GITHUB_TOKEN") and secret("GITHUB_REPOSITORY"))


def send_github_mail(subject: str, html_text: str, is_alert: bool) -> str:
    """Bericht als Kommentar in einem festen Issue; ein Preisalarm bekommt ein eigenes Issue
    (= eigene Mail mit Preis im Betreff). GitHub schickt beides per E-Mail an den Besitzer."""
    repo = secret("GITHUB_REPOSITORY")
    api = f"{os.environ.get('GITHUB_API_URL', 'https://api.github.com')}/repos/{repo}/issues"
    headers = {"Authorization": f"Bearer {secret('GITHUB_TOKEN')}", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28"}
    body = html_text + f"\n\n<sub>Bericht für @{repo.split('/')[0]}</sub>"

    def post(url: str, data: dict) -> dict:
        # nur ein Versuch, sonst käme die Mail im Zweifel doppelt
        return request_json(url, method="POST", data=data, headers=headers, timeout=30, retries=1)
    if is_alert:
        return post(api, {"title": subject, "body": body})["html_url"]
    # Repo ist öffentlich: nur das vom Bot selbst angelegte Issue verwenden
    issues = request_json(api, params={"state": "open", "per_page": 100}, headers=headers, timeout=30)
    for i in issues:
        if i["title"] == REPORT_TITLE and i["user"]["login"] == BOT:
            return post(f"{api}/{i['number']}/comments", {"body": body})["html_url"]
    return post(api, {"title": REPORT_TITLE, "body": body})["html_url"]


def send_daily(cfg: Config, view: dict, run_info: dict) -> str:
    subject, text, is_alert = compose(cfg, view, run_info)
    mail = compose(cfg, view, run_info, table=True)[1]
    a = cfg.alerts
    if run_info.get("mode") == "mock":
        log.info("Mock-Modus: keine Nachricht verschickt.\n%s", text)
        return "mock (nicht gesendet)"
    sent = []
    if github_ready() and a.get("github_mail", True):
        try:
            send_github_mail(subject, mail, is_alert)
            sent.append("github-mail")
        except Exception as e:  # die anderen Wege trotzdem versuchen
            log.warning("Mail über GitHub fehlgeschlagen: %s", e)
    if telegram_ready() and (a.get("telegram_daily", True) or is_alert):
        send_telegram(text)
        sent.append("telegram")
    if not sent and email_ready() and a.get("email_fallback", True):
        send_email(subject, mail)
        sent.append("email")
    return ", ".join(sent) or "keine Benachrichtigung eingerichtet"
