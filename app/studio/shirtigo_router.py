"""Shirtigo im Medienwerk-Dashboard: Bestellung per Klick uebertragen, danach freigeben.

Alles, was etwas anlegt oder Geld kostet, verlangt ``bestaetigt=true`` - die
Oberflaeche fragt vorher nach (Eiserne Regel 1). Lesen kostet nichts.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.integrations import shirtigo
from app.studio import shirtigo_auftrag

router = APIRouter(prefix="/api/v1/shirtigo", tags=["Shirtigo"])


class BestaetigtIn(BaseModel):
    bestaetigt: bool = False


def _ausfuehren(aufruf: Callable[[], Any]) -> Any:
    """Fehler lesbar weitergeben: Zustand/Daten (409/422/404) oder Shirtigo selbst (502)."""
    try:
        return aufruf()
    except shirtigo_auftrag.AuftragFehler as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    except shirtigo.ShirtigoFehler as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


def _bestaetigt(body: BestaetigtIn | None, was: str) -> None:
    if not (body and body.bestaetigt):
        raise HTTPException(status_code=400, detail=f"{was} nur mit Bestätigung.")


@router.get("/bestellungen/{order_id}")
def vorschau(order_id: int, db: Session = Depends(get_db)) -> dict:
    """Was an Shirtigo ginge - legt nichts an."""
    return _ausfuehren(lambda: shirtigo_auftrag.vorschau(db, order_id))


@router.post("/bestellungen/{order_id}", status_code=201)
def uebertragen(order_id: int, body: BestaetigtIn | None = None,
                db: Session = Depends(get_db)) -> dict:
    """Die Bestellung ANGEHALTEN bei Shirtigo anlegen - kostet nichts, im Cockpit sichtbar."""
    _bestaetigt(body, "Übertragen")
    ordner = Path(get_settings().studio_image_dir)
    return _ausfuehren(lambda: shirtigo_auftrag.anlegen(db, order_id, bildordner=ordner))


async def _bei_ebay_verschickt(db: Session, auftrag_id: int, *, mit_nummer: bool = False) -> str | None:
    """Nach der Freigabe die eBay-Bestellung als verschickt melden.

    Die Freigabe bei Shirtigo ist dann schon geschehen; scheitert eBay, darf sie nicht als
    gescheitert dastehen. Deshalb kein Fehler, sondern ein Hinweis fuer die Oberflaeche.
    """
    from app.integrations.ebay import RealEbayClient

    s = get_settings()
    if not (s.ebay_client_id and s.ebay_client_secret):
        return "Kein eBay-Zugang eingerichtet – bei eBay nicht als verschickt gemeldet."
    ebay = RealEbayClient(s)
    try:
        if mit_nummer:
            await shirtigo_auftrag.an_ebay_melden(db, auftrag_id, ebay=ebay)
        else:
            await shirtigo_auftrag.ebay_als_verschickt(db, auftrag_id, ebay=ebay)
        return None
    except shirtigo_auftrag.AuftragFehler as exc:
        return f"Bei eBay nicht als verschickt gemeldet: {exc}"
    except Exception as exc:  # noqa: BLE001 - eBay-Fehler lesbar weitergeben
        db.rollback()
        return f"eBay hat die Versandmeldung nicht angenommen: {str(exc)[:200]}"
    finally:
        if getattr(ebay, "_client", None) is not None:
            await ebay._client.aclose()


@router.post("/auftraege/{auftrag_id}/freigeben")
async def freigeben(auftrag_id: int, body: BestaetigtIn | None = None,
                    db: Session = Depends(get_db)) -> dict:
    """Druck starten und vom Wallet bezahlen - der zweite, bewusste Klick. Danach gilt die
    eBay-Bestellung als verschickt (Wunsch des Betreibers, 03.12.2026)."""
    _bestaetigt(body, "Freigeben")
    await run_in_threadpool(_ausfuehren, lambda: shirtigo_auftrag.freigeben(db, auftrag_id))
    hinweis = await _bei_ebay_verschickt(db, auftrag_id)
    return {**_ausfuehren(lambda: shirtigo_auftrag.kurz(shirtigo_auftrag._auftrag(db, auftrag_id))),
            "ebay_hinweis": hinweis}


@router.post("/auftraege/{auftrag_id}/stornieren")
def stornieren(auftrag_id: int, body: BestaetigtIn | None = None,
               db: Session = Depends(get_db)) -> dict:
    """Stornieren, solange Shirtigo noch nicht druckt."""
    _bestaetigt(body, "Stornieren")
    return _ausfuehren(lambda: shirtigo_auftrag.stornieren(db, auftrag_id))


@router.post("/auftraege/{auftrag_id}/an-ebay")
async def an_ebay(auftrag_id: int, body: BestaetigtIn | None = None,
                  db: Session = Depends(get_db)) -> dict:
    """Shirtigos Sendungsnummer an eBay melden - die Bestellung gilt dort dann als versandt."""
    from app.integrations.ebay import RealEbayClient

    _bestaetigt(body, "An eBay melden")
    s = get_settings()
    if not (s.ebay_client_id and s.ebay_client_secret):
        raise HTTPException(status_code=400, detail="Kein eBay-Zugang eingerichtet.")
    ebay = RealEbayClient(s)
    try:
        return await shirtigo_auftrag.an_ebay_melden(db, auftrag_id, ebay=ebay)
    except shirtigo_auftrag.AuftragFehler as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - eBay-Fehler lesbar weitergeben
        raise HTTPException(status_code=502,
                            detail=f"eBay hat die Meldung nicht angenommen: {str(exc)[:200]}") from exc
    finally:
        if getattr(ebay, "_client", None) is not None:
            await ebay._client.aclose()


@router.post("/auftraege/{auftrag_id}/abgleichen")
async def abgleichen(auftrag_id: int, db: Session = Depends(get_db)) -> dict:
    """Status und Sendungsnummer bei Shirtigo nachlesen - aendert dort nichts.

    Wurde inzwischen im Cockpit freigegeben, gilt die eBay-Bestellung ab jetzt als verschickt.
    """
    stand = await run_in_threadpool(_ausfuehren, lambda: shirtigo_auftrag.abgleichen(db, auftrag_id))
    if stand["status"] in ("freigegeben", "versandt") and not (
            stand.get("ebay_verschickt") or stand.get("an_ebay_gemeldet")):
        # Liegt die Sendungsnummer schon vor, geht sie gleich mit (an_ebay_melden) - sonst
        # entstuende eine Versandmeldung ohne Nummer, an die eBay keine zweite haengen mag.
        hinweis = await _bei_ebay_verschickt(db, auftrag_id, mit_nummer=bool(stand.get("sendungsnummer")))
        stand = {**shirtigo_auftrag.kurz(shirtigo_auftrag._auftrag(db, auftrag_id)),
                 "ebay_hinweis": hinweis}
    return stand
