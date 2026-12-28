/* Flugpreis-Dashboard – liest window.FLIGHT_DATA (data.js), keine weiteren Abhängigkeiten außer Chart.js */
(() => {
  "use strict";
  const D = window.FLIGHT_DATA;
  const $ = (id) => document.getElementById(id);
  if (!D) {
    document.body.insertAdjacentHTML("afterbegin", '<div class="banner bad"><b>Keine Daten gefunden.</b>data.js fehlt – wurde das Dashboard gebaut?</div>');
    return;
  }
  const M = D.meta || {};
  const N = D.travelers || 2;
  const NAMES = M.dest_names || {};
  const GRID = D.grid || null;
  // Feste Farbe je Ziel (Farbe folgt dem Ziel, nie dem Rang)
  const SERIES = { VN: "#338ced", HAN: "#d28e05", SGN: "#e76624", DAD: "#00a888", CXR: "#b0b0b0", PQC: "#e24d8b", LTH: "#0aac23", Gabelflug: "#9887ef", "2× One-Way": "#eb6263" };
  const DEST_ORDER = ["VN", "HAN", "SGN", "LTH", "DAD", "CXR", "PQC"];

  const fmtEur = (x, digits = 0) => (x == null ? "–" : new Intl.NumberFormat("de-DE", { style: "currency", currency: "EUR", maximumFractionDigits: digits, minimumFractionDigits: digits }).format(x));
  const WD = ["So", "Mo", "Di", "Mi", "Do", "Fr", "Sa"];
  const dObj = (iso) => new Date(iso + "T12:00:00");
  const fmtDay = (iso) => (iso ? `${WD[dObj(iso).getDay()]} ${iso.slice(8, 10)}.${iso.slice(5, 7)}.` : "–");
  const fmtDur = (m) => (m == null ? "?" : `${Math.floor(m / 60)} Std.${m % 60 ? " " + (m % 60) + " Min." : ""}`);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const destName = (lbl) => lbl.split("/").map((c) => NAMES[c] ? `${NAMES[c]}` : c).join(" / ");
  const fmtTime = (iso) => {
    if (!iso) return "–";
    const d = new Date(iso);
    return d.toLocaleString("de-DE", { weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", timeZone: "Europe/Berlin" });
  };
  // Flugzeiten sind Ortszeiten am Flughafen ohne Zeitzone → nicht umrechnen
  const fmtLocal = (iso) => (iso ? `${fmtDay(iso.slice(0, 10))} ${iso.slice(11, 16)}` : "–");
  const stopsText = (s) => (s == null ? "?" : s === 0 ? "Direkt" : `${s} Stopp${s > 1 ? "s" : ""}`);
  const kindText = { roundtrip: "Hin & zurück", openjaw: "Gabelflug", "2x_oneway": "2 × One-Way" };

  // ---------------------------------------------------------------- Kopf
  function renderHeader() {
    const lr = M.last_run || {};
    const st = lr.status;
    const cls = st === "ok" ? "ok" : st === "partial" ? "warn" : st === "failed" ? "bad" : "";
    const stText = { ok: "Lauf OK", partial: "teilweise", failed: "Fehlgeschlagen", running: "läuft" }[st] || "noch kein Lauf";
    $("updated").innerHTML = `Daten vom <b>${fmtTime(M.last_success || lr.finished)}</b> <span class="pill ${cls}">${stText}</span>`;
    if (M.mode === "mock") $("modeBadge").innerHTML = '<span class="pill warn">Beispieldaten (Mock)</span>';
    const b = [];
    if (st === "failed") {
      b.push(`<div class="banner bad"><b>Der letzte Lauf ist fehlgeschlagen (${fmtTime(lr.finished || lr.started)}).</b>${esc(lr.message || "")} Angezeigt wird der letzte erfolgreiche Stand.</div>`);
    } else if (st === "partial") {
      b.push(`<div class="banner"><b>Letzter Lauf nur teilweise erfolgreich</b>${lr.ok} von ${lr.planned} Abfragen ok. Fehlende Werte stammen von früheren Tagen.</div>`);
    }
    if (M.last_success) {
      const ageH = (Date.now() - new Date(M.last_success)) / 36e5;
      if (ageH > 36 && !M.paused && !M.ended) b.push(`<div class="banner bad"><b>Daten sind ${Math.round(ageH / 24)} Tage alt.</b>Die tägliche Abfrage scheint nicht zu laufen – GitHub Actions prüfen.</div>`);
    }
    if (M.paused) b.push('<div class="banner"><b>Pausiert</b>In config.toml ist <code>paused = true</code> gesetzt. Es werden keine neuen Preise abgefragt.</div>');
    if (M.ended) b.push('<div class="banner"><b>Beendet</b>Der Reisezeitraum ist vorbei – es wird nichts mehr abgefragt.</div>');
    if ((D.alerts || []).length) b.push(`<div class="banner alert"><b>🚨 Preisalarm</b><ul>${D.alerts.map((a) => `<li>${esc(a)}</li>`).join("")}</ul></div>`);
    if (lr.budget_note) b.push(`<div class="banner"><b>Budget-Hinweis</b>${esc(lr.budget_note)}</div>`);
    $("banners").innerHTML = b.join("");
  }

  // ---------------------------------------------------------------- Bestpreise oben
  function deltaChip(now, ref, label) {
    if (now == null || ref == null) return "";
    const diff = now - ref;
    if (Math.abs(diff) < 1) return `<span class="delta">= ${label}</span>`;
    const pct = (diff / ref) * 100;
    return `<span class="delta ${diff < 0 ? "down" : "up"}">${diff < 0 ? "▼" : "▲"} ${fmtEur(Math.abs(diff))} (${pct > 0 ? "+" : ""}${pct.toFixed(1)} %) ${label}</span>`;
  }
  function offerFacts(o) {
    const out = o.out || {}, back = o.back || {};
    const parts = [(o.airlines || []).join(", ")];
    parts.push(`hin ${stopsText(out.stops)}${out.via && out.via.length ? " über " + out.via.join(", ") : ""}, ${fmtDur(out.duration)}`);
    if (o.back) parts.push(`zurück ${stopsText(back.stops)}${back.via && back.via.length ? " über " + back.via.join(", ") : ""}, ${fmtDur(back.duration)}`);
    return parts.join(" · ");
  }
  function tags(o) {
    const t = (o.warnings || []).map((w) => `<span class="warn-tag">${esc(w)}</span>`);
    if (o.verified) t.push('<span class="ok-tag">Rückflug & Anbieter geprüft</span>');
    else if (o.note) t.push(`<span class="info-tag">${esc(o.note)}</span>`);
    return t.join(" ");
  }
  function renderGridHero() {
    const o = GRID.top[0], T = D.tracks.A || {};
    if (!o) { $("heroes").innerHTML = '<div class="hero"><div class="muted">Noch keine Preise.</div></div>'; return; }
    const same = GRID.top.filter((x) => Math.abs(x.price_pp - o.price_pp) < 1);
    const c = GRID.cells[o.dest][`${o.dep_date}|${o.ret_date}`];
    const lowTxt = T.low_rec == null ? "" : o.price_pp <= T.low_rec + 0.5 ? '<span class="delta down">★ Tiefstwert bisher</span>' : deltaChip(o.price_pp, T.low_rec, `zum Tiefstwert (${fmtEur(T.low_rec)})`);
    $("heroes").innerHTML = `<article class="hero">
        <div class="label">Günstigste Reise</div>
        <div class="price num">${fmtEur(o.price_pp)} <small>pro Person</small></div>
        <div class="total num">${fmtEur(o.price_pp * N)} für ${N} Personen</div>
        <div class="deltas">${deltaChip(o.price_pp, T.yesterday_rec, "ggü. gestern")} ${lowTxt}</div>
        <div class="route">${esc(M.origin)} ⇄ ${esc(destName(o.dest))} · ${fmtDay(o.dep_date)} – ${fmtDay(o.ret_date)} <span class="muted">(${o.stay} Tage)</span></div>
        ${same.length > 1 ? `<div class="facts">Gleicher Preis auch: ${same.slice(1, 5).map((x) => `${fmtDay(x.dep_date)} – ${fmtDay(x.ret_date)}`).join(", ")}</div>` : ""}
        <div class="actions"><a class="btn" href="${esc(c.link)}" target="_blank" rel="noopener">Flüge ansehen →</a>
          <button class="btn ghost" data-detail="${esc(o.key)}" data-rec="1">Details</button></div>
      </article>`;
  }
  function renderHeroes() {
    if (GRID) return renderGridHero();
    const html = Object.keys(D.tracks).map((tr) => {
      const T = D.tracks[tr] || {};
      const o = T.best_rec;
      if (!o) return `<div class="hero"><div class="label">${esc(T.label || "Spur " + tr)}</div><div class="muted">Noch keine empfohlene Verbindung.</div></div>`;
      const any = T.best_any;
      const pref = T.best_preferred;
      const seller = o.seller ? ` · bei <b>${esc(o.seller)}</b>` : "";
      const lowTxt = T.low_rec != null ? (o.price_pp <= T.low_rec + 0.5 ? '<span class="delta down">★ Tiefstwert bisher</span>' : deltaChip(o.price_pp, T.low_rec, `zum Tiefstwert (${fmtEur(T.low_rec)})`)) : "";
      let sub = "";
      if (any && any.price_pp < o.price_pp - 1) {
        sub += `<div>Absolut günstigst: <b>${fmtEur(any.price_pp)}</b> p. P. – ${esc(any.route)}, ${fmtDay(any.dep_date)}–${fmtDay(any.ret_date)} ${(any.warnings || []).map((w) => `<span class="warn-tag">${esc(w)}</span>`).join(" ")}</div>`;
      }
      if (tr === "A" && pref && pref.query_key !== o.query_key) {
        sub += `<div>Bei genau ${M.stay_preferred} Tagen: <b>${fmtEur(pref.price_pp)}</b> p. P. – ${esc(pref.route)}, ${fmtDay(pref.dep_date)}–${fmtDay(pref.ret_date)}</div>`;
      }
      return `<article class="hero">
        <div class="label">${esc(T.label)}${GRID ? "" : " · Empfehlung"}</div>
        <div class="price num">${fmtEur(o.price_pp)} <small>pro Person</small></div>
        <div class="total num">${fmtEur(o.price_total)} für ${N} Personen</div>
        <div class="deltas">${deltaChip(o.price_pp, T.yesterday_rec, "ggü. gestern")} ${lowTxt}</div>
        <div class="route">${esc(o.route)} · ${fmtDay(o.dep_date)} – ${fmtDay(o.ret_date)} <span class="muted">(${o.stay} Tage)</span></div>
        <div class="facts">${esc(offerFacts(o))}${seller}</div>
        <div>${tags(o)}${o.age_days ? ` <span class="info-tag">Preis von vor ${o.age_days} Tag${o.age_days > 1 ? "en" : ""}</span>` : ""}</div>
        <div class="actions">
          <a class="btn" href="${esc(o.booking_link)}" target="_blank" rel="noopener">Zum Angebot →</a>
          ${o.return_link ? `<a class="btn ghost" href="${esc(o.return_link)}" target="_blank" rel="noopener">Rückflug-Ticket →</a>` : ""}
          <button class="btn ghost" data-detail="${esc(o.query_key)}" data-rec="1">Details</button>
        </div>
        ${sub ? `<div class="sub">${sub}</div>` : ""}
      </article>`;
    });
    $("heroes").innerHTML = html.join("");
  }

  // ---------------------------------------------------------------- Segment-Schalter
  function seg(el, options, value, onChange) {
    el.innerHTML = options.map(([v, l]) => `<button data-v="${v}" class="${v === value ? "on" : ""}">${l}</button>`).join("");
    el.onclick = (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      [...el.children].forEach((c) => c.classList.toggle("on", c === b));
      onChange(b.dataset.v);
    };
  }

  // ---------------------------------------------------------------- Raster Hinflug × Rückflug
  const X = { dest: "all" };
  function matrixCells() {
    const map = {};
    for (const d of X.dest === "all" ? GRID.dests : [X.dest]) for (const [k, c] of Object.entries(GRID.cells[d] || {})) {
      if (c.p != null && (!map[k] || c.p < map[k].p)) map[k] = { ...c, dest: d };
    }
    return map;
  }
  const gridKey = (dest, k) => `A|roundtrip|${dest}|${dest}|${k}`;
  function scaler(prices) {
    const s = [...prices].sort((a, b) => a - b);
    const lo = s[0], hi = s[s.length - 1], mid = s[Math.floor(s.length / 2)];
    return { lo, hi, t: (p) => (p <= mid ? (0.5 * (p - lo)) / Math.max(1, mid - lo) : 0.5 + (0.5 * (p - mid)) / Math.max(1, hi - mid)) };
  }
  function renderMatrix() {
    const map = matrixCells();
    const prices = Object.values(map).map((c) => c.p);
    const { lo, hi, t } = scaler(prices);
    const short = (iso) => `${WD[dObj(iso).getDay()]}<br>${iso.slice(8, 10)}.${iso.slice(5, 7)}.`;
    // Mit begrenzter Reisedauer: Spalte = Dauer (passt aufs Handy), sonst Spalte = Rückflugtag
    const byStay = GRID.stays && GRID.stays.length;
    const plus = (iso, n) => { const x = dObj(iso); x.setDate(x.getDate() + n); return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`; };
    const cols = byStay ? GRID.stays : GRID.rets;
    $("matrix").innerHTML = `<thead><tr><th class="corner">${byStay ? "Hinflug" : "Hin ↓ Rück →"}</th>${cols.map((r) => `<th>${byStay ? `${r}<br>Tage` : short(r)}</th>`).join("")}</tr></thead><tbody>${GRID.deps.map((d) => `<tr><td class="day">${fmtDay(d)}</td>${cols.map((col) => {
      const r = byStay ? plus(d, col) : col;
      if (!GRID.rets.includes(r)) return "<td></td>";
      const c = map[`${d}|${r}`];
      if (!c) return '<td class="cell empty" title="kein Preis">–</td>';
      const age = c.age ? ` · geprüft vor ${c.age} Tag${c.age > 1 ? "en" : ""}` : " · heute geprüft";
      return `<td class="cell ${c.p === lo ? "best" : ""}" style="background:${colorFor(t(c.p))}" data-detail="${esc(gridKey(c.dest, `${d}|${r}`))}" data-rec="1" title="${esc(destName(c.dest))}, ${fmtDay(d)}–${fmtDay(r)}${age}">${Math.round(c.p)}${byStay ? `<span class="age">${r.slice(8, 10)}.${r.slice(5, 7)}.${c.age ? "*" : ""}</span>` : ""}</td>`;
    }).join("")}</tr>`).join("")}</tbody>`;
    $("mScale").innerHTML = prices.length
      ? `<span>günstig ${fmtEur(lo)}</span><span class="bar" style="background:linear-gradient(90deg,${colorFor(0)},${colorFor(0.5)},${colorFor(1)})"></span><span>teuer ${fmtEur(hi)}</span><span>· € pro Person, höchstens 1 Stopp pro Richtung · umrandet = günstigstes Feld${byStay ? " · kleine Zahl = Rückflugtag" : ""}${GRID.fresh < GRID.checked ? " · * = Preis von einem früheren Tag" : ""}</span>`
      : "Noch keine Preise.";
    const top = GRID.top.filter((x) => X.dest === "all" || x.dest === X.dest);
    $("mTop").innerHTML = `<thead><tr><th>p. P.</th><th>für ${N}</th><th>Ziel</th><th>Hin</th><th>Rück</th><th>Tage</th><th>Änderung</th><th>geprüft</th></tr></thead><tbody>${top.map((x) => {
      const diff = x.prev ? x.price_pp - x.prev : 0;
      return `<tr data-detail="${esc(x.key)}" data-rec="1" style="cursor:pointer"><td class="num"><b>${fmtEur(x.price_pp)}</b></td><td class="num">${fmtEur(x.price_pp * N)}</td><td>${esc(destName(x.dest))}</td><td>${fmtDay(x.dep_date)}</td><td>${fmtDay(x.ret_date)}</td><td>${x.stay}</td><td>${Math.abs(diff) < 1 ? "–" : `<span class="delta ${diff < 0 ? "down" : "up"}">${diff < 0 ? "▼" : "▲"} ${fmtEur(Math.abs(diff))}</span>`}</td><td>${x.age_days ? `vor ${x.age_days} T.` : "heute"}</td></tr>`;
    }).join("")}</tbody>`;
  }
  function setupMatrix() {
    $("matrixCard").hidden = false;
    $("oldGridCard").hidden = true;
    for (const id of ["cTrack", "cRec", "rTrack"]) $(id).hidden = true;
    $("mStatus").textContent = `${GRID.fresh} von ${GRID.total} Kombinationen am letzten Tag geprüft` + (GRID.checked < GRID.total ? `, ${GRID.checked} insgesamt vorhanden` : "");
    if (GRID.stays && GRID.stays.length) $("mTitle").textContent = `Alle Reisen mit ${GRID.stays[0]} bis ${GRID.stays[GRID.stays.length - 1]} Tagen`;
    $("mDest").hidden = GRID.dests.length < 2;
    seg($("mDest"), [["all", "Günstigstes Ziel"], ...GRID.dests.map((d) => [d, NAMES[d] || d])], X.dest, (v) => { X.dest = v; renderMatrix(); });
    renderMatrix();
  }
  function openGridCell(key) {
    const [, , dest, , dep, ret] = key.split("|");
    const c = (GRID?.cells[dest] || {})[`${dep}|${ret}`];
    if (!c) return;
    const ymd = (iso) => iso.slice(2).replaceAll("-", "");
    $("detailBody").innerHTML = `
      <h2>${esc(M.origin)} ⇄ ${esc(destName(dest))}</h2>
      <p class="muted">${fmtDay(dep)} – ${fmtDay(ret)} · ${Math.round((dObj(ret) - dObj(dep)) / 864e5)} Tage</p>
      <p><span style="font-size:1.8rem;font-weight:700">${fmtEur(c.p)}</span> pro Person · ${fmtEur(c.p * N)} für ${N}</p>
      <p class="small">${c.prev ? `Vorher ${fmtEur(c.prev)} (${fmtDay(c.prev_date)}) · ` : ""}Tiefstwert ${fmtEur(c.low)} (${fmtDay(c.low_date)}) · geprüft ${c.age ? `vor ${c.age} Tag${c.age > 1 ? "en" : ""}` : "heute"}</p>
      <p class="small muted">Günstigster Preis bei Google Flüge mit höchstens 1 Stopp. Airline, Flugzeiten und Zielflughafen zeigt Google Flüge über den Knopf. Günstige Flüge können lange Umstiege haben.</p>
      <p><a class="btn" href="${esc(c.link)}" target="_blank" rel="noopener">Bei Google Flüge ansehen →</a>
      <a class="btn ghost" href="https://www.skyscanner.de/transport/fluge/${esc(M.origin.toLowerCase())}/${esc(dest.toLowerCase())}/${ymd(dep)}/${ymd(ret)}/" target="_blank" rel="noopener">Bei Skyscanner vergleichen →</a></p>`;
    $("detail").showModal();
  }

  // ---------------------------------------------------------------- Heatmap
  const G = { track: "A", stay: String(M.stay_preferred || 17), rec: "rec", hidden: new Set(), sortCol: "day", sortAsc: true };
  const cellsByKey = Object.fromEntries((D.cells || []).map((c) => [c.key, c]));

  function stayOptions(track) {
    const stays = [...new Set(D.cells.filter((c) => c.track === track).map((c) => c.stay))].sort((a, b) => a - b);
    return [["best", "beste Länge"], ...stays.map((s) => [String(s), `${s} Tage`])];
  }
  function columnOrder(labels) {
    const singles = DEST_ORDER.filter((d) => labels.includes(d));
    const rest = labels.filter((l) => !DEST_ORDER.includes(l)).sort();
    return [...singles, ...rest];
  }
  function priceOf(c) {
    const o = G.rec === "rec" ? c.rec : c.any;
    return o ? o.price_pp : null;
  }
  function gridData() {
    const cells = D.cells.filter((c) => c.track === G.track && c.dep_date && (G.stay === "best" || String(c.stay) === G.stay));
    const map = {};
    for (const c of cells) {
      const p = priceOf(c);
      if (p == null) continue;
      const k = c.dep_date + "|" + c.dest;
      if (!map[k] || p < map[k].p) map[k] = { p, c };
    }
    const labels = columnOrder([...new Set(cells.map((c) => c.dest))]);
    const days = [];
    for (let d = dObj(M.departure_from); d <= dObj(M.departure_to); d.setDate(d.getDate() + 1)) days.push(d.toISOString().slice(0, 10));
    return { map, labels, days };
  }
  // Divergierende Skala: günstig = blau, Mitte = grau, teuer = rot (Zahl steht immer im Feld)
  const STOPS = [[0, [106, 171, 241]], [0.5, [150, 150, 150]], [1, [240, 130, 130]]];
  function colorFor(t) {
    t = Math.max(0, Math.min(1, t));
    let i = t <= 0.5 ? 0 : 1;
    const [t0, c0] = STOPS[i], [t1, c1] = STOPS[i + 1];
    const f = (t - t0) / (t1 - t0);
    return `rgb(${c0.map((v, j) => Math.round(v + (c1[j] - v) * f)).join(",")})`;
  }
  function renderChips(labels) {
    $("fDest").innerHTML = labels.map((l) => `<button class="chip ${G.hidden.has(l) ? "" : "on"}" data-l="${esc(l)}" title="${esc(destName(l))}">${esc(l)}</button>`).join("");
    $("fDest").onclick = (e) => {
      const b = e.target.closest(".chip");
      if (!b) return;
      const l = b.dataset.l;
      G.hidden.has(l) ? G.hidden.delete(l) : G.hidden.add(l);
      renderGrid();
    };
  }
  function renderGrid() {
    const { map, labels, days } = gridData();
    renderChips(labels);
    const cols = labels.filter((l) => !G.hidden.has(l));
    const prices = Object.entries(map).filter(([k]) => cols.includes(k.split("|")[1])).map(([, v]) => v.p).sort((a, b) => a - b);
    const lo = prices[0], hi = prices[prices.length - 1];
    const mid = prices[Math.floor(prices.length / 2)];
    const t = (p) => (p <= mid ? (0.5 * (p - lo)) / Math.max(1, mid - lo) : 0.5 + (0.5 * (p - mid)) / Math.max(1, hi - mid));
    let rows = days.map((d) => ({ d, vals: cols.map((l) => map[d + "|" + l]) }));
    if (G.sortCol !== "day") {
      const i = cols.indexOf(G.sortCol);
      if (i >= 0) rows.sort((a, b) => ((a.vals[i]?.p ?? 1e9) - (b.vals[i]?.p ?? 1e9)) * (G.sortAsc ? 1 : -1));
    } else if (!G.sortAsc) rows.reverse();
    const head = `<tr><th data-col="day" class="${G.sortCol === "day" ? "sorted" + (G.sortAsc ? " asc" : "") : ""}">Abflug</th>${cols.map((l) => `<th data-col="${esc(l)}" title="${esc(destName(l))}" class="${G.sortCol === l ? "sorted" + (G.sortAsc ? " asc" : "") : ""}">${esc(l)}</th>`).join("")}</tr>`;
    const body = rows.map(({ d, vals }) => `<tr><td class="day">${fmtDay(d)}</td>${vals.map((v) => {
      if (!v) return '<td class="cell empty">–</td>';
      const age = v.c.age_days ? `<span class="age">vor ${v.c.age_days} T.</span>` : "";
      return `<td class="cell ${v.p === lo ? "best" : ""}" style="background:${colorFor(t(v.p))}" data-detail="${esc(v.c.key)}" data-rec="${G.rec === "rec" ? 1 : 0}" title="${esc(destName(v.c.dest))} · ${v.c.stay} Tage">${Math.round(v.p)}${age}</td>`;
    }).join("")}</tr>`).join("");
    $("grid").innerHTML = `<thead>${head}</thead><tbody>${body}</tbody>`;
    $("grid").querySelector("thead").onclick = (e) => {
      const th = e.target.closest("th");
      if (!th) return;
      const col = th.dataset.col;
      G.sortAsc = G.sortCol === col ? !G.sortAsc : true;
      G.sortCol = col;
      renderGrid();
    };
    $("scale").innerHTML = prices.length
      ? `<span>günstig ${fmtEur(lo)}</span><span class="bar" style="background:linear-gradient(90deg,${colorFor(0)},${colorFor(0.5)},${colorFor(1)})"></span><span>teuer ${fmtEur(hi)}</span><span>· umrandet = günstigstes Feld · „vor X T.“ = Wert von einem früheren Tag</span>`
      : "Keine Werte für diese Auswahl.";
  }
  function setupGrid() {
    seg($("fTrack"), [["A", "Spur A"], ["B", "Spur B"]], G.track, (v) => {
      G.track = v;
      G.stay = v === "A" ? String(M.stay_preferred || 17) : "best";
      G.hidden.clear();
      fillStay();
      renderGrid();
    });
    seg($("fRec"), [["rec", "Empfehlung"], ["any", "alle Flüge"]], G.rec, (v) => { G.rec = v; renderGrid(); });
    fillStay();
    $("fStay").onchange = (e) => { G.stay = e.target.value; renderGrid(); };
    renderGrid();
  }
  function fillStay() {
    $("fStay").innerHTML = stayOptions(G.track).map(([v, l]) => `<option value="${v}" ${v === G.stay ? "selected" : ""}>${l}</option>`).join("");
  }

  // ---------------------------------------------------------------- Diagramm
  const C = { track: "A", rec: "rec", chart: null };
  function chartSeries() {
    const dates = Object.keys(D.history || {}).sort();
    const series = {};
    for (const d of dates) {
      const t = (D.history[d] || {})[C.track];
      if (!t) continue;
      for (const [lbl, v] of Object.entries(t.dests || {})) {
        const p = v[C.rec];
        if (p == null) continue;
        const name = lbl.includes("/") ? "Gabelflug" : lbl;
        series[name] = series[name] || {};
        series[name][d] = Math.min(series[name][d] ?? 1e9, p);
      }
    }
    const names = [...DEST_ORDER.filter((n) => series[n]), ...Object.keys(series).filter((n) => !DEST_ORDER.includes(n))];
    return { dates, names, series };
  }
  function renderChart() {
    const { dates, names, series } = chartSeries();
    const datasets = names.map((n) => ({
      label: n === "Gabelflug" ? "Gabelflug (bester)" : `${n} – ${NAMES[n] || n}`,
      data: dates.map((d) => series[n][d] ?? null),
      borderColor: SERIES[n] || "#9c9c9c",
      backgroundColor: SERIES[n] || "#9c9c9c",
      borderWidth: 2, pointRadius: dates.length > 40 ? 0 : 3, pointHoverRadius: 5, spanGaps: true, tension: 0.2,
      hidden: !["VN", "HAN", "SGN", "DAD", "Gabelflug"].includes(n),
    }));
    const labels = dates.map((d) => `${d.slice(8, 10)}.${d.slice(5, 7)}.`);
    if (!window.Chart) { $("chart").replaceWith(Object.assign(document.createElement("p"), { className: "muted", textContent: "Diagramm-Bibliothek nicht geladen (offline?) – Tabelle unten nutzen." })); }
    else {
      if (C.chart) C.chart.destroy();
      C.chart = new Chart($("chart"), {
        type: "line",
        data: { labels, datasets },
        options: {
          responsive: true, maintainAspectRatio: false,
          interaction: { mode: "index", intersect: false },
          plugins: {
            legend: { position: "bottom", labels: { color: "#efefef", boxWidth: 12, boxHeight: 12, usePointStyle: true } },
            tooltip: { callbacks: { label: (ctx) => ` ${ctx.dataset.label}: ${fmtEur(ctx.parsed.y)}` } },
          },
          scales: {
            x: { ticks: { color: "#9c9c9c", maxRotation: 0, autoSkipPadding: 12 }, grid: { color: "#262626" } },
            y: { ticks: { color: "#9c9c9c", callback: (v) => fmtEur(v) }, grid: { color: "#262626" } },
          },
        },
      });
    }
    $("chartTable").innerHTML = `<div class="table-wrap"><table><thead><tr><th>Tag</th>${names.map((n) => `<th>${esc(n)}</th>`).join("")}</tr></thead><tbody>${dates.slice().reverse().map((d) => `<tr><td>${fmtDay(d)}</td>${names.map((n) => `<td class="num">${fmtEur(series[n][d])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
  }
  function setupChart() {
    seg($("cTrack"), [["A", "Spur A"], ["B", "Spur B"]], C.track, (v) => { C.track = v; renderChart(); });
    seg($("cRec"), [["rec", "Empfehlung"], ["any", "alle Flüge"]], C.rec, (v) => { C.rec = v; renderChart(); });
    renderChart();
  }

  // ---------------------------------------------------------------- Änderungen
  function renderMovers() {
    const m = D.movers || [];
    if (!m.length) { $("movers").innerHTML = '<p class="muted">Noch keine Vergleichswerte (frühestens nach dem zweiten Lauf).</p>'; return; }
    $("movers").innerHTML = `<div class="movers">${m.map((x) => `<div class="mover" data-detail="${esc(x.key)}" data-rec="${x.recommended ? 1 : 0}" style="cursor:pointer">
      <div><b>${GRID ? `${esc(M.origin)} ⇄ ${esc(destName(x.dest))}` : esc(x.route)}</b>${GRID ? "" : ` <span class="muted small">Spur ${x.track}</span>`}<br><span class="small muted">${fmtDay(x.dep_date)} – ${fmtDay(x.ret_date)}${x.stay ? ` · ${x.stay} Tage` : ""} · vorher ${fmtEur(x.before)} (${x.before_date.slice(8, 10)}.${x.before_date.slice(5, 7)}.)</span></div>
      <div class="chg ${x.delta < 0 ? "down" : "up"}">${x.delta < 0 ? "▼" : "▲"} ${fmtEur(Math.abs(x.delta))}<br><span class="small">${x.pct > 0 ? "+" : ""}${x.pct.toFixed(1)} % → ${fmtEur(x.now)}</span></div>
    </div>`).join("")}</div>`;
  }

  // ---------------------------------------------------------------- Ranglisten
  const R = { track: "A", list: "rec", sort: "price_pp", asc: true };
  const RCOLS = [
    ["price_pp", "p. P."], ["price_total", `für ${N}`], ["route", "Route"], ["dep_date", "Hin"], ["ret_date", "Zurück"], ["stay", "Tage"],
    ["airlines", "Airline(s)"], ["stops", "Stopps"], ["duration", "Reisezeit"], ["layover", "Umstieg"], ["seller", "Anbieter"], ["warnings", "Hinweise"], ["link", ""],
  ];
  const rval = (o, k) => {
    if (k === "stops") return Math.max(o.out?.stops ?? 0, o.back?.stops ?? 0);
    if (k === "duration") return Math.max(o.out?.duration ?? 0, o.back?.duration ?? 0);
    if (k === "layover") return Math.max(o.out?.max_layover ?? 0, o.back?.max_layover ?? 0);
    if (k === "airlines") return (o.airlines || []).join(", ");
    if (k === "warnings") return (o.warnings || []).length;
    return o[k];
  };
  function renderRank() {
    const T = D.tracks[R.track] || {};
    let rows = (R.list === "rec" ? T.ranking_rec : T.ranking_any) || [];
    rows = rows.slice().sort((a, b) => {
      const x = rval(a, R.sort), y = rval(b, R.sort);
      return (x > y ? 1 : x < y ? -1 : 0) * (R.asc ? 1 : -1);
    });
    const f = M.filters || {};
    $("rExplain").textContent = R.list === "rec"
      ? `Empfehlung: max. ${f.max_stops ?? 1} Stopp pro Richtung, Reisezeit unter ${f.max_leg_hours ?? 20} Std. pro Richtung, kein eigener Transfer, kein Flughafenwechsel.`
      : "Absolut günstigst: ohne Filter – Warnhinweise beachten.";
    const opt = new Set(["price_total", "layover", "seller"]);
    $("rank").innerHTML = `<thead><tr>${RCOLS.map(([k, l]) => `<th data-k="${k}" class="${opt.has(k) ? "opt " : ""}${R.sort === k ? "sorted" + (R.asc ? " asc" : "") : ""}">${l}</th>`).join("")}</tr></thead><tbody>${rows.map((o) => {
      const out = o.out || {}, back = o.back;
      return `<tr>
        <td class="price">${fmtEur(o.price_pp)}</td>
        <td class="num opt">${fmtEur(o.price_total)}</td>
        <td>${esc(o.route)}<br><span class="small muted">${kindText[o.kind] || ""}</span></td>
        <td>${fmtDay(o.dep_date)}</td><td>${fmtDay(o.ret_date)}</td><td class="num">${o.stay ?? "–"}</td>
        <td>${esc((o.airlines || []).join(", "))}</td>
        <td>${stopsText(out.stops)}${back ? " / " + stopsText(back.stops) : ""}</td>
        <td>${fmtDur(out.duration)}${back ? "<br>" + fmtDur(back.duration) : ""}</td>
        <td class="opt">${out.max_layover != null ? fmtDur(out.max_layover) : "–"}</td>
        <td class="opt">${esc(o.seller || "–")}</td>
        <td style="white-space:normal;min-width:160px">${tags(o)}</td>
        <td><a class="btn small" href="${esc(o.booking_link)}" target="_blank" rel="noopener">Buchen</a></td>
      </tr>`;
    }).join("")}</tbody>`;
    $("rank").querySelector("thead").onclick = (e) => {
      const th = e.target.closest("th");
      if (!th || !th.dataset.k || th.dataset.k === "link") return;
      R.asc = R.sort === th.dataset.k ? !R.asc : true;
      R.sort = th.dataset.k;
      renderRank();
    };
  }
  function setupRank() {
    // Ohne Detailsuche gibt es keine Einzelflüge aufzulisten
    if (GRID && !D.tracks.A?.ranking_any?.length) { $("rank").closest("section").hidden = true; return; }
    seg($("rTrack"), [["A", "Spur A"], ["B", "Spur B"]], R.track, (v) => { R.track = v; renderRank(); });
    seg($("rList"), [["rec", "Empfehlung"], ["any", "absolut günstigst"]], R.list, (v) => { R.list = v; renderRank(); });
    renderRank();
  }

  // ---------------------------------------------------------------- Gegencheck
  function renderCrosscheck() {
    const [day, cc] = D.crosscheck || [];
    if (!day || !cc || (GRID && day !== M.data_day)) { $("ccCard").style.display = "none"; return; }
    if (cc.grid) {
      $("ccTitle").textContent = "Vergleich mit Fluege.de";
      $("ccHint").textContent = "für die günstigsten Kombinationen des Tages";
      $("crosscheck").innerHTML = `<div class="table-wrap"><table><thead><tr><th>Ziel</th><th>Hin</th><th>Rück</th><th>Google Flüge</th><th>Fluege.de</th><th></th></tr></thead><tbody>${cc.grid.map((r) => `<tr><td>${esc(destName(r.dest))}</td><td>${fmtDay(r.dep_date)}</td><td>${fmtDay(r.ret_date)}</td><td class="num">${fmtEur(r.own)}</td><td class="num">${r.price_pp == null ? '<span class="muted">kein Angebot gefunden</span>' : `<b>${fmtEur(r.price_pp)}</b> <span class="small muted">${esc(r.airline)}</span>`}</td><td>${r.link ? `<a href="${esc(r.link)}" target="_blank" rel="noopener">ansehen</a>` : ""}</td></tr>`).join("")}</tbody></table></div><p class="small muted">Stand ${fmtDay(day)} · Quelle ${esc(cc.source)}</p>`;
      return;
    }
    const rows = [];
    for (const tr of ["A", "B"]) for (const [dest, v] of Object.entries(cc[tr] || {})) rows.push({ tr, dest, ...v });
    if (!rows.length) { $("crosscheck").innerHTML = '<p class="muted">Keine gecachten Preise für den Zeitraum.</p>'; return; }
    $("crosscheck").innerHTML = `<div class="table-wrap"><table><thead><tr><th>Spur</th><th>Ziel</th><th>p. P.</th><th>Hin</th><th>Zurück</th><th>Airline</th><th></th></tr></thead><tbody>${rows.map((r) => {
      const own = D.tracks[r.tr]?.best_any?.price_pp;
      return `<tr><td>${r.tr}</td><td>${esc(r.dest)}</td><td class="num"><b>${fmtEur(r.price_pp)}</b>${own ? ` <span class="small muted">(unser Bestwert ${fmtEur(own)})</span>` : ""}</td><td>${fmtDay(r.dep_date)}</td><td>${fmtDay(r.ret_date)}</td><td>${esc(r.airline)}</td><td><a href="${esc(r.link)}" target="_blank" rel="noopener">ansehen</a></td></tr>`;
    }).join("")}</tbody></table></div><p class="small muted">Stand ${fmtDay(day)} · Quelle ${esc(cc.source || "")}</p>`;
  }

  // ---------------------------------------------------------------- Fußzeile
  function renderFoot() {
    const b = M.budget || {};
    const runs = (M.runs || []).map((r) => `<span class="${esc(r.status)}" title="${esc(r.date)}: ${esc(r.status)} (${r.ok}/${r.planned} ok, ${r.calls} Abfragen)"></span>`).join("");
    $("foot").innerHTML = `
      <div><b>Letzte Läufe</b></div><div class="runs">${runs || "–"}</div>
      <div>API-Abfragen ${b.free ? "in den letzten 31 Tagen" : "diesen Monat"}: <b>${b.calls_this_month ?? 0}</b> von max. ${b.cap_this_month ?? "?"} (${b.free ? `Gratis-Modus, 0 €; geplant ≈ ${b.planned_per_day}/Tag` : `Budget ${fmtEur(b.budget_eur, 2)}; geplant ≈ ${b.planned_per_day}/Tag ≈ ${fmtEur(b.cost_eur_month, 2)}/Monat bei ${b.usd_per_1k?.toFixed(2)} $ pro 1.000`}).</div>
      ${GRID ? `<div>Rückflug ${fmtDay(GRID.rets[0])} – ${fmtDay(GRID.rets[GRID.rets.length - 1])}.</div>` : ""}
      <div>Zeitraum: Abflug ${fmtDay(M.departure_from)} – ${fmtDay(M.departure_to)} ab ${esc(M.origin)} · automatisches Ende nach ${fmtDay(M.end_date)}.</div>
      <div>Preise aus Google-Flüge-Daten (über API), Economy, pro Person. Preise für 2 = 2 × Einzelpreis; bei knappen Restplätzen kann der echte Preis für 2 abweichen. Alle Angaben ohne Gewähr.</div>
      <div>Dashboard gebaut ${fmtTime(M.built_at)}.</div>`;
  }

  // ---------------------------------------------------------------- Detail-Dialog
  function legHtml(title, l) {
    if (!l) return `<div class="leg"><b>${title}</b><span class="muted">Details nicht geprüft</span></div>`;
    return `<div class="leg"><b>${title}: ${esc((l.airlines || []).join(", "))}</b>
      ${fmtLocal(l.dep_time)} → ${fmtLocal(l.arr_time)} (jeweils Ortszeit)<br>
      ${stopsText(l.stops)}${l.via?.length ? " über " + l.via.join(", ") : ""} · ${fmtDur(l.duration)}${l.max_layover != null ? ` · längster Umstieg ${fmtDur(l.max_layover)}` : ""}<br>
      <span class="small muted">${esc((l.flight_numbers || []).join(" · "))}</span></div>`;
  }
  function openDetail(key, rec) {
    let o = null;
    const c = cellsByKey[key];
    if (c) o = (rec ? c.rec : c.any) || c.any || c.rec;
    if (!o) for (const t of Object.values(D.tracks)) for (const x of [...(t.ranking_rec || []), ...(t.ranking_any || []), t.best_rec, t.best_any]) if (x && x.query_key === key) o = x;
    if (!o) return openGridCell(key);
    const other = c && rec && c.any && c.any.price_pp < o.price_pp - 1 ? `<p class="small muted">Ohne Filter ab ${fmtEur(c.any.price_pp)} (${esc((c.any.warnings || []).join(", ") || "–")})</p>` : "";
    $("detailBody").innerHTML = `
      <h2>${esc(o.route)}</h2>
      <p class="muted">${kindText[o.kind] || ""} · ${GRID ? "" : `Spur ${o.track} · `}${fmtDay(o.dep_date)} – ${fmtDay(o.ret_date)} · ${o.stay ?? "?"} Tage</p>
      <p><span style="font-size:1.8rem;font-weight:700">${fmtEur(o.price_pp)}</span> pro Person · ${fmtEur(o.price_total)} für ${N}</p>
      <div>${tags(o)}</div>
      ${legHtml("Hinflug", o.out)}${legHtml("Rückflug", o.back)}
      <p class="small">Anbieter: <b>${esc(o.seller || "– (Google Flüge)")}</b> · abgefragt ${fmtTime(o.queried_at)} · Quelle ${esc(o.provider)}</p>
      ${o.note && o.verified ? `<p class="small muted">${esc(o.note)}</p>` : ""}
      ${other}
      <p><a class="btn" href="${esc(o.booking_link)}" target="_blank" rel="noopener">Zum Angebot →</a>
      ${o.return_link ? ` <a class="btn ghost" href="${esc(o.return_link)}" target="_blank" rel="noopener">Rückflug-Ticket →</a>` : ""}</p>`;
    $("detail").showModal();
  }
  document.addEventListener("click", (e) => {
    const el = e.target.closest("[data-detail]");
    if (el) openDetail(el.dataset.detail, el.dataset.rec === "1");
  });

  renderHeader();
  renderHeroes();
  if (GRID) setupMatrix(); else setupGrid();
  setupChart();
  renderMovers();
  setupRank();
  renderCrosscheck();
  renderFoot();
})();
