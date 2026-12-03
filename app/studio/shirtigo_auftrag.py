"""Eine eBay-Bestellung geht an Shirtigo: ansehen, angehalten anlegen, freigeben, stornieren.

Betreiber am 03.12.2026: „wenn eine Bestellung bei eBay reinkommt, dass man da per
Klick alles dann auf Shirtigo übertragen kann und dort dann quasi nur noch die
Bestellung durchführen muss." Vorbild ist die Strecke aus Druckhelden (dkaky,
``app/studio/shirtigo_auftrag.py``, 28.11.2026), umgebaut auf unsere Bestellliste
``pod_orders`` (``bestellimport``) statt der dortigen Verkaufstabelle.

Eiserne Regel 1 gilt doppelt: angelegt wird nur ANGEHALTEN (kostet nichts, im
Cockpit sichtbar), gedruckt und vom Wallet bezahlt wird erst nach der Freigabe - im
Cockpit oder per zweitem, bewusstem Klick hier.

Ein Auftrag umfasst alle T-Shirt-Positionen EINER eBay-Bestellung - ein Paket, einmal
Versand. Andere Produktarten (Hoodie, Tasse ...) fuehrt der Rohling nicht: die Strecke
sagt das, statt etwas anderes zu drucken.

Druckdatei ist die Motivdatei selbst, auf den Inhalt beschnitten; auf heller Ware die
Fassung mit dunkler Schrift (dieselbe Datei wie der Download in der Bestellansicht).
Lage: das grosse Motiv nach der Hausregel (28 cm, mittig), das Icon-Brustlogo klein
links nach den Massen des Betreibers (``SHIRTIGO_LOGO_*`` in der .env). Reicht die
Aufloesung nicht fuer 150 dpi, wird hoechstens um ``MAX_VERGROESSERUNG`` vergroessert
und der Faktor im Auftrag vermerkt - darueber wird abgelehnt (Eiserne Regel 3).

Kundendaten (Name, Adresse) gehen nur an Shirtigo und nie ins Log.
"""
from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from PIL import Image
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.integrations import shirtigo
from app.studio.models import DRUCKAUFTRAG_AKTIV, PodOrder, StudioDruckauftrag

logger = logging.getLogger("app.studio.shirtigo_auftrag")

#: Ein Auftrag in diesem Zustand sperrt einen zweiten fuer dieselbe Bestellung - die
#: Datenbank erzwingt das zusaetzlich (``uq_druckauftrag_aktiv``).
AKTIV = DRUCKAUFTRAG_AKTIV
#: So lange darf ein Auftrag „anlegend" haengen (Absturz mitten im Anlegen), dann gilt er
#: als gescheitert und sperrt nicht mehr.
ANLEGEN_HAENGT_NACH = timedelta(minutes=15)
#: Shirtigo verlangt 150-300 dpi und mindestens 1000 px (Doku „Place Orders").
MIN_DPI = 150
MIN_PIXEL = 1000
#: Darueber wird auch ein Flaechenmotiv sichtbar weich (``hochskalierer``).
MAX_VERGROESSERUNG = 3.0
#: Hoehe der Druckflaeche vorn beim B&C #E190 (Druckhelden, Konto-Abfrage 28.11.2026).
DRUCKFLAECHE_HOEHE_MM = 450
#: Brustlogo: 5 cm breit (Betreiber 30.11.2026).
LOGO_BREITE_MM = 50
#: Nur diese Produktart druckt der Rohling (T-Shirt).
PRODUKTARTEN = ("tshirt",)
_ENDE = ("cancelled", "refunded")


class AuftragFehler(ValueError):
    """Geht so nicht - mit HTTP-Status fuer die Oberflaeche (409 = Zustand, 422 = Daten)."""

    def __init__(self, text: str, status: int = 422) -> None:
        super().__init__(text)
        self.status = status


@dataclass(frozen=True)
class Variante:
    sku: str
    farbe: str
    groesse: str
    hex: str
    lieferbar: bool


def _jetzt() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------
# Rohling und Varianten
# --------------------------------------------------------------------------
def groesse_norm(groesse: str | None) -> str:
    """eBay sagt „2XL", Shirtigos Groessenfeld „XXL"."""
    g = (groesse or "").strip().upper()
    return {"2XL": "XXL", "XXXL": "3XL"}.get(g, g)


def varianten(produkt: dict) -> list[Variante]:
    """Alle Varianten des Rohlings - so, wie Shirtigo sie liefert."""
    raus = []
    for f in (produkt.get("colors") or {}).get("data") or []:
        for s in f.get("sizes") or []:
            if s.get("base_product_sku"):
                raus.append(Variante(sku=s["base_product_sku"], farbe=str(f.get("color") or ""),
                                     groesse=groesse_norm(s.get("size")),
                                     hex=str(f.get("color_hex") or ""),
                                     lieferbar=bool(s.get("is_available"))
                                     and not s.get("is_discontinued")))
    return raus


def variante_fuer(farbe: str | None, groesse: str | None, liste: list[Variante]) -> Variante | None:
    """Die Variante zur verkauften Farbe und Groesse - nur bei eindeutigem Treffer.

    Unsere Farben tragen den Herstellernamen mit („Weiß" -> „White"); verglichen wird
    ohne Gross-/Kleinschreibung. Kein Treffer: None - geraten wird nicht.
    """
    from app.studio import mockup_plan

    namen = {(farbe or "").strip().lower()}
    try:
        namen.add(mockup_plan.farbe(farbe or "").hersteller.lower())
    except ValueError:
        pass
    treffer = [v for v in liste
               if v.farbe.strip().lower() in namen and v.groesse == groesse_norm(groesse)]
    return treffer[0] if len(treffer) == 1 else None


def _rohling(c: shirtigo.ShirtigoClient) -> list[Variante]:
    from app.config import get_settings

    sku = get_settings().shirtigo_rohling_sku
    produkte = c.basisprodukte(sku)
    if not produkte:
        raise AuftragFehler(f"Shirtigo führt den Rohling {sku} nicht (mehr).", 502)
    return varianten(produkte[0])


# --------------------------------------------------------------------------
# Druckdatei und Lage
# --------------------------------------------------------------------------
def ist_brustlogo(ebene: Any) -> bool:
    """Ein kleines Motiv neben der Mitte ist das Brustlogo (``druckseiten.BRUSTLOGO``)."""
    return float(ebene.groesse) <= 0.12 and abs(float(ebene.mitte_x) - 0.5) > 0.05


def druckmass(breite_px: int, hoehe_px: int, *, logo: bool) -> dict:
    """Breite in mm, Lage und noetige Vergroesserung - mit Absage, wenn zu klein."""
    from app.config import get_settings

    s = get_settings()
    if logo:
        breite, oben, mitte, genau = (LOGO_BREITE_MM, s.shirtigo_logo_offset_top_mm,
                                      s.shirtigo_logo_offset_center_mm, True)
    else:
        oben, mitte, genau = shirtigo.STANDARD_OFFSET_TOP_MM, 0, False
        breite = shirtigo.STANDARD_BREITE_MM
        platz = DRUCKFLAECHE_HOEHE_MM - oben
        if breite * hoehe_px / breite_px > platz:      # hohes Motiv: schmaler, damit es passt
            breite = int(platz * breite_px / hoehe_px)
    noetig = max(MIN_PIXEL, math.ceil(breite / 25.4 * MIN_DPI))
    faktor = max(1.0, noetig / breite_px)
    fehler = None
    if faktor > MAX_VERGROESSERUNG:
        fehler = (f"Motiv ist für {breite / 10:.0f} cm Druckbreite zu klein ({breite_px} px, "
                  f"nötig {noetig} px) – mehr als {MAX_VERGROESSERUNG:.0f}-fach vergrößern "
                  "wird unscharf. Bitte in Druckgröße neu erzeugen.")
    return {"breite_mm": int(breite), "offset_top_mm": int(oben), "offset_center_mm": int(mitte),
            "genau": genau, "ziel_px": max(breite_px, noetig), "faktor": round(faktor, 2),
            "dpi": round(max(breite_px, noetig) / (breite / 25.4)), "fehler": fehler}


def _motivbild(design: Any, *, hell: bool, bildordner: Path) -> Image.Image:
    """Das beschnittene Motiv - auf heller Ware mit dunkler Schrift."""
    from app.studio import produktweg
    from app.studio.postprocess import schriftfarbe
    from app.studio.postprocess.umrechner import trimme

    try:
        pfad = produktweg.bildpfad(design, bildordner)
    except produktweg.MotivFehler as exc:
        raise AuftragFehler(str(exc)) from exc
    if hell:
        pfad = schriftfarbe.dunkle_fassung(pfad)
    with Image.open(pfad) as bild:
        return trimme(bild)


def druckdatei(design: Any, *, hell: bool, logo: bool, bildordner: Path) -> tuple[bytes, dict]:
    """(PNG, Mass) fuer diesen Druck - vergroessert, wenn noetig und vertretbar."""
    from app.studio.postprocess import hochskalierer

    motiv = _motivbild(design, hell=hell, bildordner=bildordner)
    mass = druckmass(motiv.width, motiv.height, logo=logo)
    if mass["fehler"]:
        raise AuftragFehler(mass["fehler"])
    if mass["faktor"] > 1.0:
        motiv = hochskalierer.vergroessere(motiv, ziel_breite=mass["ziel_px"]).bild
    puffer = BytesIO()
    motiv.save(puffer, "PNG", dpi=(mass["dpi"], mass["dpi"]))
    return puffer.getvalue(), mass


# --------------------------------------------------------------------------
# Bestellung lesen
# --------------------------------------------------------------------------
def _bestellung(db: Any, order_id: int) -> PodOrder:
    order = db.get(PodOrder, order_id)
    if order is None:
        raise AuftragFehler("Bestellung nicht gefunden.", 404)
    return order


def _json(text: str | None, leer: Any) -> Any:
    try:
        wert = json.loads(text or "")
    except ValueError:
        return leer
    return wert if isinstance(wert, type(leer)) else leer


def lieferung(order: PodOrder) -> tuple[dict, list[str]]:
    """Shirtigos ``delivery`` aus der eBay-Anschrift - und was daran fehlt.

    eBay liefert den Namen in einem Stueck; das letzte Wort wird der Nachname. Auf dem
    Etikett stehen beide hintereinander, es kommt also genau der eBay-Name an.
    """
    k = _json(order.kaeufer_json, {})
    name = " ".join(str(k.get("name") or "").split())
    vorname, _, nachname = name.rpartition(" ")
    daten = {"firstname": vorname, "lastname": nachname or name,
             "street": str(k.get("strasse") or "").strip(),
             "postcode": str(k.get("plz") or "").strip(), "city": str(k.get("ort") or "").strip(),
             "country": str(k.get("land") or "").strip().upper()}
    if k.get("email"):
        daten["email"] = str(k["email"]).strip()
    namen = {"lastname": "Name", "street": "Straße", "postcode": "PLZ", "city": "Ort",
             "country": "Land"}
    return daten, [namen[f] for f in namen if not daten[f]]


def aktiver_auftrag(db: Any, order_id: int) -> StudioDruckauftrag | None:
    return db.scalars(select(StudioDruckauftrag)
                      .where(StudioDruckauftrag.pod_order_id == order_id,
                             StudioDruckauftrag.status.in_(AKTIV))
                      .order_by(StudioDruckauftrag.id.desc())).first()


def sperre(db: Any, order: PodOrder) -> str | None:
    """Warum JETZT kein Auftrag angelegt werden darf - oder None."""
    if order.status in _ENDE:
        return "Bestellung storniert oder erstattet – nichts drucken."
    if order.status == "pending":
        return "Bestellung ist bei eBay noch nicht bezahlt."
    if aktiver_auftrag(db, order.id) is not None:
        return "Für diese Bestellung gibt es schon einen Shirtigo-Auftrag."
    return None


def _druckpositionen(order: PodOrder) -> list[dict]:
    """Die Positionen, die an Shirtigo gehen - oder eine Absage, warum nicht."""
    positionen = _json(order.positionen_json, [])
    if not positionen:
        raise AuftragFehler("Zu dieser Bestellung sind keine Positionen bekannt – erst "
                            "„Mit eBay abgleichen“.")
    for p in positionen:
        if not p.get("design_id"):
            raise AuftragFehler(f"„{p.get('titel') or 'Position'}“ gehört zu keinem Motiv im "
                                "Studio – bitte im Shirtigo-Cockpit von Hand bestellen.")
        if p.get("produktart") not in PRODUKTARTEN:
            raise AuftragFehler(f"„{p.get('titel') or p.get('produktart')}“ ist kein T-Shirt – "
                                "der Shirtigo-Rohling ist ein T-Shirt. Bitte von Hand bestellen.")
    return positionen


# --------------------------------------------------------------------------
# Ansehen, anlegen, freigeben, stornieren, abgleichen
# --------------------------------------------------------------------------
def kurz(a: StudioDruckauftrag | None) -> dict | None:
    """Was die Bestellzeile ueber den Auftrag zeigt."""
    if a is None:
        return None
    return {"auftrag_id": a.id, "status": a.status, "referenz": a.referenz,
            "preis_brutto_eur": a.preis_brutto_eur, "shirtigo_status": a.shirtigo_status,
            "sendungsnummer": a.sendungsnummer, "sendung_url": a.sendung_url,
            "cockpit_url": shirtigo.COCKPIT_URL,
            "an_ebay_gemeldet": a.an_ebay_gemeldet_am is not None,
            "ebay_verschickt": a.ebay_verschickt_am is not None,
            "versanddienst": a.versanddienst,
            "angelegt_am": a.created_at.isoformat() if a.created_at else None,
            "freigegeben_am": a.freigegeben_am.isoformat() if a.freigegeben_am else None,
            "versandt_am": a.versandt_am.isoformat() if a.versandt_am else None}


def fuer_bestellung(db: Any, order_id: int) -> dict | None:
    """Der juengste Auftrag zu dieser Bestellung (auch storniert)."""
    return kurz(db.scalars(select(StudioDruckauftrag)
                           .where(StudioDruckauftrag.pod_order_id == order_id)
                           .order_by(StudioDruckauftrag.id.desc())).first())


def _drucke_fuer(db: Any, design: Any, *, hell: bool, bildordner: Path,
                 c: shirtigo.ShirtigoClient, referenzen: dict) -> tuple[list[dict], list[dict]]:
    """Alle Drucke eines Motivs (vorne/hinten) samt Notiz fuer den Auftrag."""
    from app.studio import druckseiten

    seiten = druckseiten.lese(db, design)
    drucke, notiz = [], []
    for seite, bereich in (("vorne", "front"), ("hinten", "back")):
        ebenen = getattr(seiten, seite)
        if len(ebenen) > 1:
            raise AuftragFehler(f"Auf der {'Vorder' if seite == 'vorne' else 'Rück'}seite sitzen "
                                "mehrere Motive – das kann die Shirtigo-Strecke noch nicht. "
                                "Bitte im Cockpit von Hand bestellen.")
        if not ebenen:
            continue
        e = ebenen[0]
        logo = ist_brustlogo(e)
        png, mass = druckdatei(e.design, hell=hell, logo=logo, bildordner=bildordner)
        schluessel = (e.design.id, hell, mass["ziel_px"])
        if schluessel not in referenzen:
            antwort = c.motiv_hochladen(
                png, f"medienwerk-{e.design.id}-{'helle-ware' if hell else 'dunkle-ware'}") or {}
            ref = (antwort.get("data") or antwort).get("reference")
            if not ref:
                raise AuftragFehler("Shirtigo hat das Motiv angenommen, aber keine Referenz "
                                    "genannt.", 502)
            referenzen[schluessel] = str(ref)
        drucke.append(shirtigo.druck(design_reference=referenzen[schluessel], seite=bereich,
                                     breite_mm=mass["breite_mm"], offset_top_mm=mass["offset_top_mm"],
                                     offset_center_mm=mass["offset_center_mm"], genau=mass["genau"]))
        notiz.append({"seite": seite, "design_id": e.design.id, "brustlogo": logo,
                      "breite_mm": mass["breite_mm"], "dpi": mass["dpi"],
                      "vergroessert": mass["faktor"], "design_reference": referenzen[schluessel]})
    if not drucke:
        raise AuftragFehler("Dieses Motiv hat keine bedruckte Seite.")
    return drucke, notiz


def vorschau(db: Any, order_id: int, *, client: shirtigo.ShirtigoClient | None = None) -> dict:
    """Was rausginge - schreibt NICHTS, weder hier noch bei Shirtigo."""
    order = _bestellung(db, order_id)
    daten, fehlt = lieferung(order)
    raus = {"order_id": order.id, "ebay_order_id": order.external_id, "sperre": sperre(db, order),
            "lieferung_fehlt": fehlt, "land": daten["country"], "positionen": [],
            "auftrag": fuer_bestellung(db, order.id)}
    try:
        positionen = _druckpositionen(order)
    except AuftragFehler as exc:
        raus["sperre"] = raus["sperre"] or str(exc)
        return raus
    liste = _rohling(client or shirtigo.client())
    for p in positionen:
        v = variante_fuer(p.get("farbe"), p.get("groesse"), liste)
        raus["positionen"].append({"titel": p.get("titel"), "farbe": p.get("farbe"),
                                   "groesse": p.get("groesse"), "menge": int(p.get("menge") or 1),
                                   "sku": v.sku if v and v.lieferbar else None,
                                   "lieferbar": bool(v and v.lieferbar)})
    return raus


def _haengende_freigeben(db: Any, order_id: int) -> None:
    """Ein „anlegend", das seit ``ANLEGEN_HAENGT_NACH`` haengt, gilt als gescheitert."""
    grenze = _jetzt() - ANLEGEN_HAENGT_NACH
    for a in db.scalars(select(StudioDruckauftrag).where(
            StudioDruckauftrag.pod_order_id == order_id, StudioDruckauftrag.status == "anlegend")):
        erstellt = a.created_at if a.created_at and a.created_at.tzinfo else (
            a.created_at.replace(tzinfo=timezone.utc) if a.created_at else None)
        if erstellt is not None and erstellt < grenze:
            a.status = "fehlgeschlagen"
    db.commit()


def _vormerken(db: Any, order: PodOrder) -> StudioDruckauftrag:
    """Den Platz sichern, BEVOR Shirtigo etwas sieht - ein zweiter Klick scheitert hier."""
    a = StudioDruckauftrag(pod_order_id=order.id, ebay_order_id=order.external_id, referenz="",
                           status="anlegend")
    db.add(a)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise AuftragFehler("Für diese Bestellung läuft schon ein Shirtigo-Auftrag.", 409) from None
    return a


def _speichern(db: Any, was: str, referenz: str) -> None:
    """Nach einem erfolgreichen Shirtigo-Aufruf festhalten - scheitert das, klar sagen."""
    try:
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        logger.error("Shirtigo %s, aber nicht gespeichert", was,
                     extra={"referenz": referenz, "fehler": type(exc).__name__})
        raise AuftragFehler(f"Bei Shirtigo {was} (Ref. {referenz}), hier aber nicht gespeichert – "
                            "bitte im Cockpit prüfen.", 502) from exc


def anlegen(db: Any, order_id: int, *, bildordner: Path,
            client: shirtigo.ShirtigoClient | None = None) -> dict:
    """Den Auftrag ANGEHALTEN anlegen - danach im Cockpit pruefen und bestellen."""
    order = _bestellung(db, order_id)
    _haengende_freigeben(db, order.id)
    grund = sperre(db, order)
    if grund:
        raise AuftragFehler(grund, 409)
    daten, fehlt = lieferung(order)
    if fehlt:
        raise AuftragFehler("Lieferadresse unvollständig: " + ", ".join(fehlt) + " fehlt.")
    positionen = _druckpositionen(order)
    auftrag = _vormerken(db, order)
    try:
        rueck, notiert = _bei_shirtigo_anlegen(db, order, positionen, daten, bildordner=bildordner,
                                               c=client or shirtigo.client())
    except Exception:
        db.rollback()
        auftrag.status = "fehlgeschlagen"       # gibt die Bestellung fuer einen neuen Versuch frei
        db.commit()
        raise
    auftrag.referenz = str(rueck["reference"])
    auftrag.status = "angehalten"
    auftrag.positionen = json.dumps(notiert, ensure_ascii=False)
    auftrag.preis_brutto_eur = shirtigo.euro(rueck.get("gross_price"))
    auftrag.shirtigo_status = str(rueck.get("status") or "") or None
    _speichern(db, "angelegt", auftrag.referenz)
    logger.info("Shirtigo-Auftrag angehalten angelegt",
                extra={"auftrag_id": auftrag.id, "positionen": len(notiert)})
    return kurz(auftrag)


def _bei_shirtigo_anlegen(db: Any, order: PodOrder, positionen: list[dict], daten: dict, *,
                          bildordner: Path, c: shirtigo.ShirtigoClient) -> tuple[dict, list[dict]]:
    """Motive hochladen und die Bestellung angehalten anlegen - (Antwort, Notiz)."""
    from app.studio.models import StudioDesign
    from app.studio.postprocess import schriftfarbe

    liste = _rohling(c)
    referenzen: dict = {}
    produkte, notiert = [], []
    for p in positionen:
        v = variante_fuer(p.get("farbe"), p.get("groesse"), liste)
        if v is None or not v.lieferbar:
            raise AuftragFehler(f"Für „{p.get('farbe')} / {p.get('groesse')}“ gibt es beim Rohling "
                                "keine lieferbare Variante – bitte im Cockpit von Hand wählen.")
        design = db.get(StudioDesign, p["design_id"])
        if design is None:
            raise AuftragFehler(f"Motiv #{p['design_id']} gibt es im Studio nicht mehr.", 404)
        hell = schriftfarbe.ist_helle_farbe(v.hex)
        menge = int(p.get("menge") or 1)
        drucke, notiz = _drucke_fuer(db, design, hell=hell, bildordner=bildordner, c=c,
                                     referenzen=referenzen)
        produkte.append(shirtigo.position(base_product_sku=v.sku, menge=menge, drucke=drucke))
        notiert.append({"sku": v.sku, "farbe": v.farbe, "groesse": v.groesse, "menge": menge,
                        "helle_ware": hell, "drucke": notiz})
    antwort = c.bestellung_anlegen(shirtigo.bestellung_aus(
        lieferung=daten, positionen=produkte, externe_referenz=order.external_id)) or {}
    rueck = antwort.get("data") or antwort
    if not rueck.get("reference"):
        raise AuftragFehler("Shirtigo hat die Bestellung ohne Referenz beantwortet – bitte im "
                            "Cockpit nachsehen, bevor du es erneut versuchst.", 502)
    return rueck, notiert


def _auftrag(db: Any, auftrag_id: int) -> StudioDruckauftrag:
    a = db.get(StudioDruckauftrag, auftrag_id)
    if a is None:
        raise AuftragFehler("Auftrag nicht gefunden.", 404)
    return a


def freigeben(db: Any, auftrag_id: int, *, client: shirtigo.ShirtigoClient | None = None) -> dict:
    """Ab jetzt druckt Shirtigo und bucht vom Wallet ab. Nur aus „angehalten"."""
    a = _auftrag(db, auftrag_id)
    if a.status != "angehalten":
        raise AuftragFehler(f"Nur ein angehaltener Auftrag lässt sich freigeben (ist: {a.status}).",
                            409)
    (client or shirtigo.client()).freigeben(a.referenz)
    a.status, a.freigegeben_am = "freigegeben", _jetzt()
    _speichern(db, "freigegeben", a.referenz)
    logger.info("Shirtigo-Auftrag freigegeben", extra={"auftrag_id": a.id})
    return kurz(a)


def stornieren(db: Any, auftrag_id: int, *, client: shirtigo.ShirtigoClient | None = None) -> dict:
    """Stornieren - Shirtigo nimmt das nur an, solange nicht gedruckt wird."""
    a = _auftrag(db, auftrag_id)
    if a.status not in ("angehalten", "freigegeben"):
        raise AuftragFehler(f"Dieser Auftrag lässt sich nicht stornieren (ist: {a.status}).", 409)
    (client or shirtigo.client()).stornieren(a.referenz)
    a.status, a.storniert_am = "storniert", _jetzt()
    _speichern(db, "storniert", a.referenz)
    logger.info("Shirtigo-Auftrag storniert", extra={"auftrag_id": a.id})
    return kurz(a)


def _sichere_url(url: Any) -> str | None:
    """Nur http(s)-Adressen - ein ``javascript:``-Link wuerde im Dashboard ausgefuehrt."""
    text = str(url or "").strip()
    return text[:1024] if urlparse(text).scheme in ("http", "https") else None


def _sendungen(daten: dict) -> list[dict]:
    """Die Sendungen eines Auftrags. Shirtigo liefert mit ``include=shipping`` EIN Objekt
    ``shipping`` (03.12.2026 live gesehen); die Liste ``shippings`` bleibt als zweite Form."""
    einzeln = daten.get("shipping")
    if isinstance(einzeln, dict) and "data" not in einzeln:
        return [einzeln]
    roh = daten.get("shippings") or einzeln
    if isinstance(roh, dict):
        roh = roh.get("data")
    return [s for s in roh or [] if isinstance(s, dict)]


def _shirtigo_zeit(text: Any) -> datetime | None:
    """Shirtigo-Zeiten („2026-12-04 14:30:00") sind deutsche Ortszeit ohne Zone."""
    try:
        zeit = datetime.fromisoformat(str(text or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    zeit = zeit if zeit.tzinfo else zeit.replace(tzinfo=ZoneInfo("Europe/Berlin"))
    return zeit.astimezone(timezone.utc)      # SQLite verwirft die Zone - also UTC speichern


def abgleichen(db: Any, auftrag_id: int, *, client: shirtigo.ShirtigoClient | None = None) -> dict:
    """Status, Preis und Sendungsnummer bei Shirtigo nachlesen. Aendert dort nichts.

    Wer im Cockpit freigibt, sieht hier danach „freigegeben" bzw. „versandt".
    """
    a = _auftrag(db, auftrag_id)
    antwort = (client or shirtigo.client()).bestellung(a.referenz) or {}
    daten = antwort.get("data") or antwort
    a.shirtigo_status = str(daten.get("status") or "") or a.shirtigo_status
    preis = shirtigo.euro(daten.get("gross_price"))
    if preis is not None:
        a.preis_brutto_eur = preis
    if a.status == "angehalten" and daten.get("is_onhold") is False:
        a.status, a.freigegeben_am = "freigegeben", a.freigegeben_am or _jetzt()
    mit_nummer = [s for s in _sendungen(daten) if s.get("tracking_code")]
    if mit_nummer:
        a.sendungsnummer = str(mit_nummer[-1]["tracking_code"])[:120]
        a.sendung_url = _sichere_url(mit_nummer[-1].get("tracking_url")) or a.sendung_url
        if a.status in ("angehalten", "freigegeben"):
            a.status = "versandt"
    verschickt = [s for s in _sendungen(daten) if s.get("is_shipped") or s.get("tracking_code")]
    if verschickt and a.versandt_am is None:
        a.versandt_am = _shirtigo_zeit(verschickt[-1].get("updated_at")) or _jetzt()
    a.abgeglichen_am = _jetzt()
    db.commit()
    return kurz(a)


# --------------------------------------------------------------------------
# Sendungsnummer an eBay melden
# --------------------------------------------------------------------------
#: Versanddienst aus der Adresse der Sendungsverfolgung - eBays ``shippingCarrierCode``.
#: Unbekannt bleibt ``EBAY_SHIPPING_CARRIER_CODE`` (Vorgabe „Other"), geraten wird nicht.
_VERSANDDIENSTE = (("dhl.", "DHL"), ("deutschepost", "DeutschePost"), ("dpd.", "DPD"),
                   ("gls-", "GLS"), ("gls.", "GLS"), ("hermes", "Hermes"), ("ups.", "UPS"))
#: In diesen eBay-Zustaenden wird nichts gemeldet.
_EBAY_STORNO = ("CANCELED", "IN_PROGRESS")


def versanddienst(url: str | None, *, vorgabe: str) -> str:
    """eBays Code des Versanddienstes aus der Adresse - oder die Vorgabe."""
    host = (urlparse(str(url or "")).hostname or "").lower()
    return next((code for teil, code in _VERSANDDIENSTE if teil in host + "."), vorgabe)


def _vor_der_meldung(db: Any, a: StudioDruckauftrag) -> PodOrder:
    """Darf diese Sendung jetzt an eBay? Sonst eine Absage mit Grund."""
    if a.an_ebay_gemeldet_am is not None:
        raise AuftragFehler("Diese Sendungsnummer ist schon an eBay gemeldet.", 409)
    if not a.sendungsnummer:
        raise AuftragFehler("Shirtigo hat noch keine Sendungsnummer – erst mit ↻ nachlesen.", 409)
    if a.status not in ("freigegeben", "versandt"):
        raise AuftragFehler(f"Dieser Auftrag ist nicht verschickt (ist: {a.status}).", 409)
    order = _bestellung(db, a.pod_order_id)
    if order.status in _ENDE:
        raise AuftragFehler("Die Bestellung ist storniert oder erstattet – an eBay geht nichts.",
                            409)
    if not order.external_id:
        raise AuftragFehler("Ohne eBay-Bestellnummer lässt sich nichts melden.")
    return order


async def ebay_als_verschickt(db: Any, auftrag_id: int, *, ebay: Any) -> dict:
    """Die eBay-Bestellung als verschickt melden, sobald der Druck bei Shirtigo bestellt ist.

    Wunsch des Betreibers (03.12.2026): Mit der Freigabe gilt die Bestellung bei eBay als
    verschickt, noch ohne Sendungsnummer - die folgt mit :func:`an_ebay_melden`. Laeuft nur
    nach einem Klick (Freigeben oder ↻ nach einer Freigabe im Cockpit), nie im Hintergrund.
    Vorher LIVE gelesen: Storno -> nichts; bei eBay schon verschickt -> nur vermerken.
    """
    a = _auftrag(db, auftrag_id)
    if a.ebay_verschickt_am is not None or a.an_ebay_gemeldet_am is not None:
        return kurz(a)
    if a.status not in ("freigegeben", "versandt"):
        raise AuftragFehler(f"Erst nach der Freigabe des Drucks (ist: {a.status}).", 409)
    order = _bestellung(db, a.pod_order_id)
    if order.status in _ENDE:
        raise AuftragFehler("Die Bestellung ist storniert oder erstattet – an eBay geht nichts.",
                            409)
    if not order.external_id:
        raise AuftragFehler("Ohne eBay-Bestellnummer lässt sich nichts melden.")
    roh = await ebay.get_order_raw(order.external_id)
    storno = ((roh.get("cancelStatus") or {}).get("cancelState") or "").upper()
    if storno in _EBAY_STORNO:
        raise AuftragFehler("Bei eBay ist für diese Bestellung ein Storno offen oder durch – "
                            "nichts gemeldet.", 409)
    schon = str(roh.get("orderFulfillmentStatus") or "").upper() == "FULFILLED"
    if not schon:
        positionen = [{"lineItemId": p["lineItemId"], "quantity": int(p.get("quantity") or 1)}
                      for p in roh.get("lineItems") or [] if p.get("lineItemId")]
        if not positionen:
            raise AuftragFehler("eBay nennt zu dieser Bestellung keine Positionen – nichts "
                                "gemeldet.", 502)
        await ebay.create_shipping_fulfillment(
            order.external_id, tracking_number=None, line_items=positionen,
            shipped_date=_jetzt().strftime("%Y-%m-%dT%H:%M:%S.000Z"))
    a.ebay_verschickt_am = _jetzt()
    order.status = "shipped"
    _speichern(db, "bei eBay als verschickt gemeldet", a.referenz)
    logger.info("eBay-Bestellung als verschickt gemeldet",
                extra={"auftrag_id": a.id, "schon_verschickt": schon})
    return kurz(a)


async def an_ebay_melden(db: Any, auftrag_id: int, *, ebay: Any) -> dict:
    """Shirtigos Sendungsnummer an eBay melden - die Bestellung gilt dort dann als versandt.

    Vorher wird die Bestellung LIVE bei eBay gelesen: storniert -> nichts melden; schon mit
    genau dieser Nummer hinterlegt (z. B. von Hand eingetragen) -> nur hier vermerken, nicht
    doppelt melden. Alle Positionen gehen in EINE Meldung - es ist ein Paket.
    """
    from app.config import get_settings

    a = _auftrag(db, auftrag_id)
    order = _vor_der_meldung(db, a)
    roh = await ebay.get_order_raw(order.external_id)
    storno = ((roh.get("cancelStatus") or {}).get("cancelState") or "").upper()
    if storno in _EBAY_STORNO:
        raise AuftragFehler("Bei eBay ist für diese Bestellung ein Storno offen oder durch – "
                            "nichts gemeldet.", 409)
    vorhanden = {str(f.get("tracking_number") or "")
                 for f in await ebay.get_shipping_fulfillments(order.external_id)}
    dienst = versanddienst(a.sendung_url, vorgabe=get_settings().ebay_shipping_carrier_code)
    if a.sendungsnummer not in vorhanden:
        positionen = [{"lineItemId": p["lineItemId"], "quantity": int(p.get("quantity") or 1)}
                      for p in roh.get("lineItems") or [] if p.get("lineItemId")]
        if not positionen:
            raise AuftragFehler("eBay nennt zu dieser Bestellung keine Positionen – nichts "
                                "gemeldet.", 502)
        await ebay.create_shipping_fulfillment(order.external_id, tracking_number=a.sendungsnummer,
                                               line_items=positionen, carrier_code=dienst)
    a.an_ebay_gemeldet_am, a.versanddienst = _jetzt(), dienst
    order.status = "shipped"
    _speichern(db, "an eBay gemeldet", a.referenz)
    logger.info("Shirtigo-Sendung an eBay gemeldet",
                extra={"auftrag_id": a.id, "versanddienst": dienst,
                       "schon_vorhanden": a.sendungsnummer in vorhanden})
    return kurz(a)
