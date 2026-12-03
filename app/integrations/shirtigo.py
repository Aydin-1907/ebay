"""Shirtigo Cockpit - Druck und Versand der eigenen Motive (REST-Schnittstelle).

Uebernommen aus Druckhelden (dkaky, ``app/integrations/shirtigo.py``, 28.11.2026).
Betreiber Medienwerk am 03.12.2026: eBay-Bestellungen sollen per Klick an Shirtigo
gehen, dort wird nur noch die Bestellung ausgeloest.

Formate aus der offiziellen Doku (https://cockpit.shirtigo.com/docs, /docs/rest-api,
/docs/getting-started/place-order):

* Basis ``https://cockpit.shirtigo.com/api/``, ``Authorization: Bearer <Key>``
  (andere Schreibweisen ergeben 401), 60 Anfragen je Minute.
* Motiv: ``POST designs/file`` (Multipart-Feld ``file``) -> ``reference``.
* Bestellung: ``POST orders`` mit ``delivery`` und ``products``; je Produkt
  ``base_product_sku`` + ``amount`` + ``processings`` (Masse in mm).
* ``is_onhold`` haelt eine Bestellung an; frei gibt ``PUT order/{ref}/release-onhold``
  (Pfad im Singular), storniert ``POST orders/{ref}/cancel`` - nur vor der Produktion.
* ``external_reference`` (die eBay-Bestellnummer) laesst Shirtigo Doppelte abweisen.

Eiserne Regel 1 (propose-only): ``bestellung_anlegen`` nimmt NUR angehaltene
Bestellungen an. Gedruckt und bezahlt wird erst nach der Freigabe. Eine Sandbox gibt
es nicht. Der Schluessel steht in keiner Meldung und in keinem Log.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger("app.integrations.shirtigo")

BASIS_URL = "https://cockpit.shirtigo.com/api/"
COCKPIT_URL = "https://cockpit.shirtigo.com/"

#: Grosses Brustmotiv (Hausregel aus Druckhelden): 28 cm breit, 6 cm von oben, mittig.
STANDARD_BREITE_MM = 280
STANDARD_OFFSET_TOP_MM = 60


class ShirtigoFehler(RuntimeError):
    """Shirtigo hat abgelehnt oder war nicht erreichbar - mit lesbarem Grund."""


class ShirtigoClient:
    """Duenne Schicht ueber die REST-Schnittstelle. Jede Methode ist EIN Aufruf."""

    def __init__(self, api_key: str, *, http: httpx.Client | None = None,
                 timeout: float = 60.0) -> None:
        if not (api_key or "").strip():
            raise ShirtigoFehler("Kein Shirtigo-Schlüssel gesetzt (SHIRTIGO_API_KEY in der .env).")
        self._key = api_key.strip()
        self._http = http or httpx.Client(timeout=timeout)

    def _klartext(self, antwort: httpx.Response) -> str:
        try:
            daten = antwort.json()
        except ValueError:
            daten = {}
        if antwort.status_code == 401:
            return "Shirtigo hat den Schlüssel abgelehnt (401). SHIRTIGO_API_KEY prüfen."
        if antwort.status_code == 403 and isinstance(daten, dict) and daten.get("required_scopes"):
            return "Dem Schlüssel fehlen Rechte: " + ", ".join(map(str, daten["required_scopes"]))
        if antwort.status_code == 422 and isinstance(daten, dict) and daten.get("errors"):
            # Nur die Feldnamen: Shirtigo spiegelt in den Fehlern die abgelehnten Werte -
            # Name, Anschrift, E-Mail des Kaeufers gehoeren nicht in eine Meldung.
            fehler = daten["errors"]
            felder = ", ".join(map(str, fehler)) if isinstance(fehler, (dict, list)) else "unbekannt"
            return f"Shirtigo lehnt die Angaben ab (422) – betroffen: {felder[:300]}"
        if antwort.status_code == 429:
            return "Zu viele Anfragen an Shirtigo (429) - eine Minute warten."
        nachricht = daten.get("message") if isinstance(daten, dict) else None
        return f"Shirtigo antwortet {antwort.status_code}: {str(nachricht or '')[:200] or 'ohne Text'}"

    def _anfrage(self, methode: str, pfad: str, *, json: dict | None = None,
                 params: dict | None = None, files: dict | None = None) -> Any:
        kopf = {"Authorization": f"Bearer {self._key}", "Accept": "application/json",
                "User-Agent": "Medienwerk-Dashboard"}
        try:
            antwort = self._http.request(methode, BASIS_URL + pfad.lstrip("/"), json=json,
                                         params=params, files=files, headers=kopf)
        except httpx.HTTPError as exc:
            raise ShirtigoFehler(f"Shirtigo nicht erreichbar: {type(exc).__name__}") from exc
        if antwort.status_code == 204:
            return None
        if not antwort.is_success:
            # Der Schluessel steht nie in der Meldung - auch nicht, wenn die Gegenseite
            # ihn zurueckspiegelt.
            raise ShirtigoFehler(self._klartext(antwort).replace(self._key, "[Schlüssel]"))
        try:
            return antwort.json()
        except ValueError as exc:
            raise ShirtigoFehler("Shirtigo lieferte keine lesbare Antwort.") from exc

    # --- Lesen -----------------------------------------------------------------
    def basisprodukte(self, sku: str) -> list[dict]:
        """Rohlinge, deren Variante die SKU enthaelt - samt Farben und Groessen."""
        antwort = self._anfrage("GET", "base-products", params={"sku": sku})
        return list((antwort or {}).get("data") or [])

    def bestellung(self, referenz: str) -> dict:
        """Status und Sendungen einer Bestellung (``shippings`` -> ``tracking_code``)."""
        return self._anfrage("GET", f"orders/{referenz}", params={"include": "products,shipping"})

    # --- Schreiben ---------------------------------------------------------------
    def motiv_hochladen(self, png: bytes, name: str) -> dict:
        """Druckdatei hochladen (PNG, transparent). Die Antwort traegt ``reference``."""
        dateiname = name if name.lower().endswith(".png") else f"{name}.png"
        return self._anfrage("POST", "designs/file", files={"file": (dateiname, png, "image/png")})

    def bestellung_anlegen(self, bestellung: dict) -> dict:
        """Eine Bestellung anlegen - NUR angehalten. Freigegeben wird getrennt."""
        if bestellung.get("is_onhold") is not True:
            raise ShirtigoFehler("Bestellungen entstehen nur angehalten (is_onhold). "
                                 "Freigegeben wird getrennt, per Klick.")
        return self._anfrage("POST", "orders", json=bestellung)

    def freigeben(self, referenz: str) -> None:
        """Angehaltene Bestellung freigeben: ab jetzt wird gedruckt UND bezahlt."""
        self._anfrage("PUT", f"order/{referenz}/release-onhold")

    def stornieren(self, referenz: str) -> None:
        """Stornieren - geht nur, solange die Bestellung nicht in Produktion ist."""
        self._anfrage("POST", f"orders/{referenz}/cancel")


def druck(*, design_reference: str, seite: str = "front", breite_mm: int = STANDARD_BREITE_MM,
          offset_top_mm: int = STANDARD_OFFSET_TOP_MM, offset_center_mm: int = 0,
          genau: bool = False) -> dict:
    """EIN Druck (processing) auf einer Seite. ``genau`` = ``force_position``: ohne sie
    erlaubt Shirtigo eine Toleranz von ±20 mm - fuer ein 5-cm-Logo zu viel."""
    if seite not in ("front", "back"):
        raise ShirtigoFehler(f"Unbekannte Druckseite: {seite}")
    # KEIN ``processingposition``: „chest-center" lehnt Shirtigo fuer den E190 ab (422,
    # Druckhelden 28.11.2026). Lage und Groesse stehen in width/offset_top/offset_center.
    return {"processingarea_type": seite, "processingmethod": "dtg",
            "design_reference": design_reference, "width": int(breite_mm),
            "offset_top": int(offset_top_mm), "offset_center": int(offset_center_mm),
            "force_position": bool(genau)}


def position(*, base_product_sku: str, menge: int, drucke: list[dict]) -> dict:
    """EIN bedrucktes Shirt-Modell (Variante + Menge + Drucke)."""
    if menge < 1:
        raise ShirtigoFehler("Menge muss mindestens 1 sein.")
    if not drucke:
        raise ShirtigoFehler("Ein Shirt braucht mindestens einen Druck.")
    return {"base_product_sku": base_product_sku, "amount": int(menge),
            "processings": [dict(d) for d in drucke]}


def bestellung_aus(*, lieferung: dict, positionen: list[dict],
                   externe_referenz: str | None = None) -> dict:
    """Eine Bestellung mit allen Positionen EINER Sendung - immer angehalten."""
    if not positionen:
        raise ShirtigoFehler("Eine Bestellung braucht mindestens eine Position.")
    bestellung: dict[str, Any] = {"delivery": dict(lieferung),
                                  "products": [dict(p) for p in positionen],
                                  "is_onhold": True}
    if externe_referenz:
        bestellung["external_reference"] = str(externe_referenz)
    return bestellung


def euro(betrag: Any) -> float | None:
    """Ein Shirtigo-Betrag ``{"amount": 1485, "currency_factor": 100, ...}`` in Euro.

    Nur diese dokumentierte Form wird gelesen. Eine nackte Zahl bleibt ``None`` - ob
    Cent oder Euro, stuende nirgends (Eiserne Regel 3: keine Schaetzung).
    """
    if not isinstance(betrag, dict):
        return None
    menge, faktor = betrag.get("amount"), betrag.get("currency_factor")
    if (betrag.get("currency_code") or "EUR") != "EUR":
        return None
    try:
        return round(float(menge) / float(faktor), 2) if faktor else None
    except (TypeError, ValueError):
        return None


def client() -> ShirtigoClient:
    """Der Client mit dem Schluessel aus der ``.env``."""
    from app.config import get_settings

    return ShirtigoClient(getattr(get_settings(), "shirtigo_api_key", ""))
