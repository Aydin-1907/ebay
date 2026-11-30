// Jarvis (eigene Seite im Menue) - Hintergrund-Helfer als kleine animierte Figuren (30.11.2026).
// Braucht aus index.html: $, api, esc, toast.
(function () {
  const ZUSTAND = { arbeitet: "arbeitet", wartet: "wartet", pausiert: "pausiert", fehler: "Fehler", aus: "aus" };
  const NEU_LADEN_MS = 15000;
  let offenId = null;
  let takt = null;
  let letzteDaten = null;

  function figur(farbe) {
    return `<svg class="j-figur" viewBox="0 0 64 64" aria-hidden="true" style="--fig-farbe:${esc(farbe)}">
      <g class="wackel">
        <rect class="bein" x="20" y="50" width="7" height="9" rx="2.5"/>
        <rect class="bein" x="37" y="50" width="7" height="9" rx="2.5"/>
        <rect class="arm" x="5" y="33" width="9" height="7" rx="3.5"/>
        <rect class="arm" x="50" y="33" width="9" height="7" rx="3.5"/>
        <rect class="koerper" x="12" y="16" width="40" height="38" rx="13"/>
        <rect class="auge" x="22" y="29" width="5.5" height="9" rx="2.75"/>
        <rect class="auge" x="36.5" y="29" width="5.5" height="9" rx="2.75"/>
        <g class="laptop"><rect x="15" y="43" width="34" height="13" rx="2.5" fill="#2b2d31"/>
          <rect class="taste" x="20" y="47" width="8" height="2.5" rx="1" fill="#9fe3b8"/>
          <rect class="taste" x="31" y="47" width="12" height="2.5" rx="1" fill="#9fe3b8" style="animation-delay:.17s"/></g>
        <g class="lupe"><circle cx="50" cy="32" r="7" fill="rgba(160,200,255,.25)" stroke="#2b2d31" stroke-width="2.5"/>
          <rect x="54" y="38" width="3.5" height="10" rx="1.5" transform="rotate(-40 55 43)" fill="#2b2d31"/></g>
      </g>
      <text class="zz" x="48" y="13" font-size="12" font-weight="700" fill="currentColor">z</text>
      <text class="ausruf" x="50" y="14" font-size="15" font-weight="800" fill="var(--bad)">!</text>
    </svg>`;
  }

  const uhr = (iso) => iso ? new Date(iso).toLocaleString("de-DE",
    { weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "–";

  function agentKarte(a) {
    const offen = a.id === offenId;
    return `<button type="button" class="j-karte ${a.zustand}${offen ? " offen" : ""}" data-agent="${esc(a.id)}"
        aria-expanded="${offen}" title="Anklicken zum Ändern">
      <span class="j-zustand ${a.zustand}">${ZUSTAND[a.zustand] || a.zustand}</span>
      ${figur(a.farbe)}
      <div class="j-name">${esc(a.name)}</div>
      <div class="j-plan">${esc(a.plan_text)}<br>nächster Lauf: ${a.zustand === "pausiert" ? "angehalten" : uhr(a.naechster_lauf)}</div>
    </button>`;
  }

  function detail(a) {
    const st = a.plan && !a.plan.stunde.includes("*") ? a.plan.stunde : "";
    const mi = a.plan && !a.plan.minute.includes("*") ? a.plan.minute : "";
    const pause = a.zustand === "pausiert"
      ? `<button class="btn sm primary" data-aktion="fortsetzen">Fortsetzen</button>`
      : `<button class="btn sm" data-aktion="pausieren" ${a.zustand === "aus" ? "disabled" : ""}>Anhalten</button>`;
    return `<div class="j-detail" data-detail="${esc(a.id)}">
      <div class="j-zeilen">
        <b>Aufgabe</b><span>${esc(a.aufgabe)}</span>
        <b>Bereich</b><span>${esc(a.bereich)}</span>
        <b>Kosten</b><span>${esc(a.kosten)}</span>
        <b>Zeitplan</b><span>${esc(a.plan_text)}</span>
        <b>Letzter Lauf</b><span>${a.letzter_start ? uhr(a.letzter_start) + (a.letztes_ende ? " bis " + uhr(a.letztes_ende) : " (läuft)") : "seit dem Start noch keiner"}</span>
        ${a.letzter_fehler ? `<b>Fehler</b><span style="color:var(--bad)">${esc(a.letzter_fehler)}</span>` : ""}
      </div>
      <div class="j-knoepfe">
        ${pause}
        <label>Stunde<input id="j_st" value="${esc(st)}" placeholder="z. B. 6 oder */2"></label>
        <label>Minute<input id="j_mi" value="${esc(mi)}" placeholder="z. B. 30"></label>
        <button class="btn sm" data-aktion="zeitplan" ${a.zustand === "aus" ? "disabled" : ""}>Uhrzeit speichern</button>
      </div>
      <div class="j-hinweis">Uhrzeiten in deutscher Zeit. „*/2“ bei Stunde heißt alle 2 Stunden, „*/15“ bei Minute alle 15 Minuten.
        Änderungen gelten sofort und bleiben auch nach einem Neustart.</div>
    </div>`;
  }

  function spaeher(sp) {
    const quellen = sp.quellen.length ? sp.quellen.map(q => `
      <div class="j-quelle">
        <div class="j-quelle-kopf"><b>${esc(q.shop || q.plattform)}</b>
          <span class="muted">${esc(q.plattform)} · ${q.anzahl} Motive · zuletzt ${uhr(q.zuletzt)}</span>
          ${q.url ? `<a href="${esc(q.url)}" target="_blank" rel="noopener noreferrer">${esc(q.url)}</a>` : ""}</div>
        <div class="j-motive">${q.motive.map(m => `
          <div class="j-motiv${m.design_id ? " umgesetzt" : ""}" title="${esc(m.thema)}${m.design_id ? " – schon als eigenes Motiv umgesetzt" : ""}">
            <div class="j-bild" ${m.bild_url ? `style="background-image:url('${esc(m.bild_url)}')"` : ""}></div>
            ${esc((m.thema || "").slice(0, 40))}${m.verkauft != null ? `<br>${m.verkauft} verkauft` : ""}
          </div>`).join("")}</div>
      </div>`).join("")
      : `<div class="muted" style="font-size:13px">Noch keine Seite durchsucht. Im Studio unter Motiv-Radar einen Shop-Link eingeben.</div>`;
    return `<div class="j-spaeher">
      <div class="spaeht">${figur("#c96442")}<div class="j-name">Seiten-Späher</div>
        <div class="j-plan muted" style="font-size:11.5px">Durchsucht die Shop-Links, die du ihm gibst. Arbeitet nur auf Klick.</div></div>
      <div style="min-width:0">${quellen}</div>
    </div>`;
  }

  function helferKarte(h) {
    return `<div class="j-karte still wartet">
      ${figur(h.farbe)}
      <div class="j-name">${esc(h.name)}</div>
      <div class="j-plan">${esc(h.aufgabe)}<br><b>${esc(h.kosten)}</b>${h.zahl ? "<br>" + esc(h.zahl) : ""}</div>
    </div>`;
  }

  function zeichne(d) {
    letzteDaten = d;
    const arbeiten = d.agenten.filter(a => a.zustand === "arbeitet").length;
    const raster = d.agenten.map(a => agentKarte(a) + (a.id === offenId ? detail(a) : "")).join("");
    $("jarvisInhalt").innerHTML = `
      <div class="j-kopf">
        <span class="j-pille${d.zeitplaner_laeuft ? "" : " aus"}">${d.zeitplaner_laeuft ? "Zeitplaner läuft" : "Zeitplaner aus"}</span>
        <p>${arbeiten ? arbeiten + (arbeiten > 1 ? " Agenten arbeiten" : " Agent arbeitet") + " gerade." : "Gerade arbeitet niemand – alle warten auf ihren nächsten Lauf."}
           Klick auf eine Figur, um sie anzuhalten oder ihre Uhrzeit zu ändern.</p>
      </div>
      <div class="j-abschnitt"><h2>Hintergrund-Agenten</h2><span>laufen von selbst nach Zeitplan</span></div>
      <div class="j-raster">${raster}</div>
      <div class="j-abschnitt"><h2>Seiten-Späher</h2><span>durchsuchte Seiten und was er dort gefunden hat · grün umrandet = schon umgesetzt</span></div>
      ${spaeher(d.spaeher)}
      <div class="j-abschnitt"><h2>Helfer auf Klick</h2><span>arbeiten nur, wenn du sie startest</span></div>
      <div class="j-raster">${d.helfer.map(helferKarte).join("")}</div>`;
  }

  async function aktion(id, was) {
    const pfad = `/api/v1/jarvis/agenten/${encodeURIComponent(id)}/`;
    try {
      if (was === "zeitplan") {
        await api("PUT", pfad + "zeitplan", { stunde: $("j_st").value.trim(), minute: $("j_mi").value.trim() });
        toast("Uhrzeit gespeichert.");
      } else {
        await api("POST", pfad + was);
        toast(was === "pausieren" ? "Angehalten." : "Läuft wieder.");
      }
    } catch (e) { return; }   // api() zeigt den Fehler schon an
    await loadJarvis();
  }

  async function loadJarvis() {
    const ziel = $("jarvisInhalt");
    if (!ziel) return;
    if (!letzteDaten) ziel.innerHTML = `<div class="muted" style="padding:20px">Jarvis weckt die Agenten…</div>`;
    try { zeichne(await api("GET", "/api/v1/jarvis")); } catch (e) { /* Toast kam schon */ }
    clearInterval(takt);
    takt = setInterval(() => {
      // Nur neu laden, solange der Reiter offen ist und niemand gerade tippt.
      if (!$("view-jarvis").classList.contains("active")) { clearInterval(takt); return; }
      const fokus = document.activeElement;
      if (fokus && ziel.contains(fokus) && fokus.tagName === "INPUT") return;
      api("GET", "/api/v1/jarvis").then(zeichne).catch(() => {});
    }, NEU_LADEN_MS);
  }

  document.addEventListener("click", (e) => {
    const wurzel = $("jarvisInhalt");
    if (!wurzel || !wurzel.contains(e.target)) return;
    const knopf = e.target.closest("[data-aktion]");
    if (knopf) { aktion(knopf.closest("[data-detail]").dataset.detail, knopf.dataset.aktion); return; }
    const karte = e.target.closest("[data-agent]");
    if (karte) {
      offenId = offenId === karte.dataset.agent ? null : karte.dataset.agent;
      if (letzteDaten) zeichne(letzteDaten);
    }
  });

  window.loadJarvis = loadJarvis;
  // Eigener Menüpunkt links (Wunsch 30.11.: Studio, Buchhaltung, Jarvis).
  if (typeof views === "object") views.jarvis = loadJarvis;
  if (location.hash === "#jarvis") loadJarvis();
})();
