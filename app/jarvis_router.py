"""Jarvis-Schnittstelle: Uebersicht aller Helfer, anhalten/fortsetzen, Uhrzeit aendern.

Nichts hier kostet Geld: es wird gelesen oder der Zeitplan geaendert. Kein Knopf startet
einen Lauf ausser der Reihe (siehe ``app/jarvis.py``).
"""
from __future__ import annotations

from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import jarvis
from app.database import get_db

router = APIRouter(prefix="/api/v1/jarvis", tags=["jarvis"])

#: So viele Motive zeigt der Seiten-Spaeher je Quelle.
MOTIVE_JE_QUELLE = 12


class ZeitplanIn(BaseModel):
    stunde: str = Field(min_length=1, max_length=20)
    minute: str = Field(min_length=1, max_length=20)


def _sched():
    from app import scheduler

    return scheduler._scheduler


def _spaeher(db: Session) -> dict:
    """Seiten-Spaeher (Motiv-Radar): jede durchsuchte Seite mit den Motiven, die er fand."""
    from app.studio.models import MotivIdee
    from app.studio.radar import trends

    gruppen = (db.query(MotivIdee.quelle_plattform, MotivIdee.quelle_shop,
                        func.count(MotivIdee.id), func.max(MotivIdee.created_at))
               .filter(MotivIdee.quelle_plattform != trends.PLATTFORM)
               .group_by(MotivIdee.quelle_plattform, MotivIdee.quelle_shop)
               .order_by(func.max(MotivIdee.created_at).desc()).all())
    quellen = []
    for plattform, shop, anzahl, zuletzt in gruppen:
        motive = (db.query(MotivIdee)
                  .filter(MotivIdee.quelle_plattform == plattform, MotivIdee.quelle_shop == shop)
                  .order_by(MotivIdee.signal.desc().nullslast(), MotivIdee.id.desc())
                  .limit(MOTIVE_JE_QUELLE).all())
        # Bei eBay ist die Shop-Liste der Verkaeufername (_ssn); die Artikel-Links
        # einzelner Funde waeren hier irrefuehrend.
        url = (f"https://www.ebay.de/sch/i.html?_ssn={quote(shop)}" if plattform == "ebay" and shop
               else next((m.quelle_url for m in motive if m.quelle_url), None))
        quellen.append({
            "plattform": plattform, "shop": shop, "url": url, "anzahl": anzahl,
            "zuletzt": zuletzt.isoformat() if zuletzt else None,
            "motive": [{"id": m.id, "thema": m.thema or m.fremdtitel[:60], "bild_url": m.bild_url,
                        "status": m.status, "design_id": m.design_id, "verkauft": m.verkauft}
                       for m in motive],
        })
    return {"quellen": quellen}


def _helfer(db: Session) -> list[dict]:
    """Helfer ohne festen Zeitplan - sie arbeiten nur auf Klick."""
    from app.studio.kosten import StudioCostLog
    from app.studio.models import MotivIdee
    from app.studio.radar import trends

    offen = (db.query(func.count(MotivIdee.id))
             .filter(MotivIdee.quelle_plattform == trends.PLATTFORM, MotivIdee.status == "neu")
             .scalar())
    heute = (db.query(func.coalesce(func.sum(StudioCostLog.kosten_usd), 0.0))
             .filter(StudioCostLog.tag == date.today()).scalar())
    return [
        {"id": "ideen", "name": "Ideen-Schreiber", "farbe": "#d97757",
         "aufgabe": "Schreibt neue Motiv-Ideen (Claude). Sie liegen als Empfehlungen im Studio.",
         "kosten": "kostenlos", "zahl": f"{offen} offene Empfehlungen"},
        {"id": "maler", "name": "Bild-Maler", "farbe": "#e0a35c",
         "aufgabe": "Malt ein Motiv mit OpenAI - nur auf Klick und nur nach deiner Freigabe.",
         "kosten": "rund 0,06 $ je Bild", "zahl": f"{float(heute):.2f} $ heute verbraucht"},
        {"id": "einsteller", "name": "eBay-Einsteller", "farbe": "#5b8def",
         "aufgabe": "Stellt ein fertiges Motiv bei eBay ein: nur Schwarz/Weiß, 1 Stück je Variante.",
         "kosten": "kostenlos (eBay-Gebühren erst beim Verkauf)", "zahl": None},
    ]


@router.get("")
def uebersicht(db: Session = Depends(get_db)) -> dict:
    sched = _sched()
    return {"zeitplaner_laeuft": sched is not None, "agenten": jarvis.agenten(sched),
            "spaeher": _spaeher(db), "helfer": _helfer(db)}


def _ausfuehren(aktion, job_id: str, **kw) -> dict:
    try:
        aktion(_sched(), job_id, **kw)
    except jarvis.JarvisFehler as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return next(a for a in jarvis.agenten(_sched()) if a["id"] == job_id)


@router.post("/agenten/{job_id}/pausieren")
def pausieren(job_id: str) -> dict:
    return _ausfuehren(jarvis.pausiere, job_id)


@router.post("/agenten/{job_id}/fortsetzen")
def fortsetzen(job_id: str) -> dict:
    return _ausfuehren(jarvis.setze_fort, job_id)


@router.put("/agenten/{job_id}/zeitplan")
def zeitplan(job_id: str, body: ZeitplanIn) -> dict:
    return _ausfuehren(jarvis.setze_zeitplan, job_id, stunde=body.stunde, minute=body.minute)
