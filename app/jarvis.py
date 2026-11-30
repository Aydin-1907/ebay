"""Jarvis - alle Hintergrund-Helfer auf einen Blick (Wunsch des Betreibers, 30.11.2026).

"am ende möchte ich alle im hintergrund laufenden mechanismen sehen und jeder zeit
ein anklicken und abändern können"

Jeder Zeitplaner-Job ist ein "Agent" mit Namen, Aufgabe und Zustand (arbeitet / wartet /
pausiert / Fehler). Aendern laesst sich zweierlei: anhalten/fortsetzen und die Uhrzeit.
Beides wird in ``data/jarvis_zeitplan.json`` gespeichert und beim naechsten Start
wieder angewendet - sonst waere jede Aenderung mit dem naechsten Neustart weg.

Uhrzeiten, die hier gesetzt werden, gelten in deutscher Zeit (Europe/Berlin). Die
fest eingebauten Zeitplaene laufen in UTC; angezeigt wird immer der naechste Lauf
in deutscher Zeit, damit niemand umrechnen muss.

Bewusst NICHT hier: "jetzt sofort starten". Ein Knopf, der einen Job ausserhalb seines
Plans losschickt, braucht je Job eine eigene Kosten- und Wirkungspruefung.
"""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

logger = logging.getLogger("app.jarvis")

DATEI = Path("data/jarvis_zeitplan.json")
BERLIN = ZoneInfo("Europe/Berlin")


class JarvisFehler(ValueError):
    """Die gewuenschte Aenderung geht so nicht."""


@dataclass(frozen=True)
class Agent:
    job_id: str
    name: str
    aufgabe: str
    bereich: str          # Handel / Studio / Buchhaltung
    kosten: str           # was ein Lauf kostet - ehrlich, nicht geschaetzt
    farbe: str            # Figurfarbe in der Oberflaeche


AGENTEN: tuple[Agent, ...] = (
    Agent("bestellabgleich_15min", "Bestell-Bote",
          "Liest alle 15 Minuten neue Verkäufe bei eBay und trägt sie in die Bestellliste ein.",
          "Handel", "kostenlos (nur lesen bei eBay)", "#d97757"),
    Agent("studio_marktcheck_6h", "Empfehlungs-Prüfer",
          "Prüft offene Motiv-Empfehlungen gegen eBay: wie viele Angebote gibt es, was verkauft sich.",
          "Studio", "kostenlos (nur lesen bei eBay)", "#c96442"),
    Agent("trend_radar_taeglich", "Trend-Späher",
          "Sucht morgens nach Trends für neue Motive. Die OpenAI-Websuche ist abgeschaltet - "
          "ohne sie bricht er sofort ab und kostet nichts.",
          "Studio", "0 $ solange die Websuche aus ist (sonst rund 0,38 $ je Lauf)", "#e0a35c"),
    Agent("optimierung_flop_taeglich", "Flop-Wächter",
          "Markiert eigene Angebote mit schwachen Zahlen. Löscht nichts, schlägt nur vor.",
          "Studio", "kostenlos", "#b5634b"),
    Agent("fee_sync_2h", "Gebühren-Zähler",
          "Holt alle 2 Stunden die eBay-Gebühren der Verkäufe.",
          "Buchhaltung", "kostenlos", "#8f6bd6"),
    Agent("ad_rate_sync_daily", "Werbe-Rechner",
          "Gleicht nachts die Anzeigen-Sätze (Promoted Listings) mit eBay ab.",
          "Handel", "kostenlos", "#5b8def"),
    Agent("listing_stats_daily", "Statistiker",
          "Sammelt nachts Aufrufe und Verkäufe je Angebot.",
          "Handel", "kostenlos", "#4aa3a2"),
    Agent("kontist_bank_sync", "Bank-Buchhalter",
          "Spiegelt nachts die Kontobewegungen und ordnet sie Kategorien zu. Bewegt kein Geld.",
          "Buchhaltung", "kostenlos", "#6a9f58"),
    Agent("category_backfill", "Kategorie-Füller",
          "Ergänzt nachts fehlende eBay-Kategorien an Angeboten.",
          "Handel", "kostenlos", "#c9a227"),
    Agent("ebay_loeschmeldungen_stuendlich", "Datenschutz-Wache",
          "Beantwortet stündlich die Löschmeldungen von eBay (Kontolöschungen von Käufern).",
          "Handel", "kostenlos", "#7d8796"),
)
_NACH_ID = {a.job_id: a for a in AGENTEN}
# Einmal-Laeufe kurz nach dem Start gehoeren zu ihrem Agenten.
_STARTLAEUFE = {"bestellabgleich_startup": "bestellabgleich_15min",
                "category_backfill_startup": "category_backfill",
                "studio_marktcheck_startup": "studio_marktcheck_6h"}

# Was gerade laeuft und wie der letzte Lauf ausging - nur im Speicher, weil der
# Zeitplaner selbst nichts davon aufbewahrt. Nach einem Neustart beginnt es leer.
_LAEUFE: dict[str, dict[str, Any]] = {}
_SPERRE = threading.Lock()


def _jetzt() -> datetime:
    return datetime.now(timezone.utc)


def beobachte(sched) -> None:
    """Meldet Start, Ende und Fehler jedes Laufs in ``_LAEUFE``."""
    from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, EVENT_JOB_SUBMITTED

    def _ereignis(ev) -> None:
        jid = _STARTLAEUFE.get(ev.job_id, ev.job_id)
        with _SPERRE:
            lauf = _LAEUFE.setdefault(jid, {})
            if ev.code == EVENT_JOB_SUBMITTED:
                lauf.update(laeuft=True, start=_jetzt().isoformat())
            else:
                lauf.update(laeuft=False, ende=_jetzt().isoformat(),
                            fehler=str(ev.exception)[:200] if ev.code == EVENT_JOB_ERROR else None)

    sched.add_listener(_ereignis, EVENT_JOB_SUBMITTED | EVENT_JOB_EXECUTED | EVENT_JOB_ERROR)


# ------------------------------------------------------------------ gespeicherte Aenderungen
def lies(datei: Path = DATEI) -> dict[str, dict]:
    if not datei.is_file():
        return {}
    try:
        daten = json.loads(datei.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.error("jarvis: zeitplan-datei unlesbar", extra={"error": str(exc)[:200]})
        return {}
    return {k: v for k, v in daten.items() if k in _NACH_ID and isinstance(v, dict)}


def _merke(job_id: str, aenderung: dict, datei: Path) -> None:
    alle = lies(datei)
    alle[job_id] = {**alle.get(job_id, {}), **aenderung}
    datei.parent.mkdir(parents=True, exist_ok=True)
    datei.write_text(json.dumps(alle, ensure_ascii=False, indent=2), encoding="utf-8")


def _trigger(stunde: str, minute: str):
    from apscheduler.triggers.cron import CronTrigger

    try:
        return CronTrigger(hour=str(stunde).strip(), minute=str(minute).strip(), timezone=BERLIN)
    except (ValueError, TypeError) as exc:
        raise JarvisFehler(f"Uhrzeit ungültig: Stunde '{stunde}', Minute '{minute}' ({exc}).") from exc


def wende_an(sched, datei: Path = DATEI) -> None:
    """Gespeicherte Aenderungen auf den frisch gestarteten Zeitplaner legen."""
    for job_id, a in lies(datei).items():
        if sched.get_job(job_id) is None:
            continue
        try:
            if a.get("stunde") is not None and a.get("minute") is not None:
                sched.reschedule_job(job_id, trigger=_trigger(a["stunde"], a["minute"]))
            if a.get("pausiert"):
                sched.pause_job(job_id)
        except JarvisFehler as exc:
            logger.error("jarvis: gespeicherte aenderung verworfen",
                         extra={"job": job_id, "error": str(exc)[:200]})


# ------------------------------------------------------------------ Bedienung
def _job(sched, job_id: str):
    if job_id not in _NACH_ID:
        raise JarvisFehler(f"Unbekannter Agent: {job_id}")
    if sched is None:
        raise JarvisFehler("Der Zeitplaner läuft nicht (BACKGROUND_JOBS_ENABLED ist aus).")
    job = sched.get_job(job_id)
    if job is None:
        raise JarvisFehler(f"Agent {job_id} ist im Zeitplaner nicht angemeldet.")
    return job


def pausiere(sched, job_id: str, *, datei: Path = DATEI) -> None:
    _job(sched, job_id)
    sched.pause_job(job_id)
    _merke(job_id, {"pausiert": True}, datei)


def setze_fort(sched, job_id: str, *, datei: Path = DATEI) -> None:
    _job(sched, job_id)
    sched.resume_job(job_id)
    _merke(job_id, {"pausiert": False}, datei)


def setze_zeitplan(sched, job_id: str, *, stunde: str, minute: str, datei: Path = DATEI) -> None:
    """Neue Uhrzeit (deutsche Zeit). Ein pausierter Agent bleibt pausiert."""
    job = _job(sched, job_id)
    pausiert = job.next_run_time is None
    sched.reschedule_job(job_id, trigger=_trigger(stunde, minute))
    if pausiert:
        sched.pause_job(job_id)
    _merke(job_id, {"stunde": str(stunde).strip(), "minute": str(minute).strip()}, datei)


# ------------------------------------------------------------------ Uebersicht
def _plan(trigger) -> dict[str, str]:
    felder = {f.name: str(f) for f in getattr(trigger, "fields", [])}
    tz = str(getattr(trigger, "timezone", "UTC"))
    return {"stunde": felder.get("hour", "*"), "minute": felder.get("minute", "*"),
            "zeitzone": "deutsche Zeit" if tz == "Europe/Berlin" else tz}


def _klartext(plan: dict[str, str]) -> str:
    st, mi, tz = plan["stunde"], plan["minute"], plan["zeitzone"]
    if st == "*" and mi.startswith("*/"):
        return f"alle {mi[2:]} Minuten"
    if st == "*":
        return f"stündlich zur Minute {mi}"
    if st.startswith("*/"):
        return f"alle {st[2:]} Stunden zur Minute {mi} ({tz})"
    return f"täglich um {st.zfill(2)}:{mi.zfill(2)} ({tz})"


def _zustand(job, lauf: dict) -> str:
    if job is None:
        return "aus"
    if lauf.get("laeuft"):
        return "arbeitet"
    if job.next_run_time is None:
        return "pausiert"
    return "fehler" if lauf.get("fehler") else "wartet"


def agenten(sched) -> list[dict]:
    with _SPERRE:
        laeufe = {k: dict(v) for k, v in _LAEUFE.items()}
    ergebnis = []
    for a in AGENTEN:
        job = sched.get_job(a.job_id) if sched is not None else None
        lauf = laeufe.get(a.job_id, {})
        naechster = job.next_run_time if job is not None else None
        plan = _plan(job.trigger) if job is not None else None
        ergebnis.append({
            "id": a.job_id, "name": a.name, "aufgabe": a.aufgabe, "bereich": a.bereich,
            "kosten": a.kosten, "farbe": a.farbe, "zustand": _zustand(job, lauf),
            "naechster_lauf": naechster.astimezone(BERLIN).isoformat() if naechster else None,
            "plan": plan, "plan_text": _klartext(plan) if plan else "nicht angemeldet",
            "letzter_start": lauf.get("start"), "letztes_ende": lauf.get("ende"),
            "letzter_fehler": lauf.get("fehler"),
        })
    return ergebnis
