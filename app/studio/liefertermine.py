"""Liefertermine: was eBay dem Käufer zusagt und was Shirtigo schafft.

eBay nennt je Bestellposition, bis wann verschickt sein muss (``shipByDate``) und
in welchem Fenster das Paket ankommen soll (``min/maxEstimatedDeliveryDate``).
Shirtigo nennt in der API weder eine Produktions- noch eine Lieferzeit, nur das
Anlagedatum und später die Sendung. Für die Vorhersage gelten deshalb die
eingestellten Höchstwerte (``SHIRTIGO_PRODUKTION_WERKTAGE``,
``SHIRTIGO_VERSAND_WERKTAGE``). Sie stehen sichtbar als Annahme neben dem Urteil.
Sobald Shirtigo versendet hat, zählt das echte Versanddatum.

Werktage sind Montag bis Freitag. Feiertage kennt die Rechnung nicht. Gerechnet
wird immer mit dem ungünstigsten Fall: Passt der, passt es.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")

#: Aufträge in diesen Zuständen laufen bei Shirtigo nicht (mehr).
_OHNE_WIRKUNG = ("storniert", "fehlgeschlagen")


@dataclass(frozen=True)
class EbayRahmen:
    versand_bis: date | None
    lieferung_von: date | None
    lieferung_bis: date | None


@dataclass(frozen=True)
class ShirtigoPlan:
    bestellt_am: date | None
    produktion_ab: date
    versand_bis: date
    ankunft_bis: date
    versandt: bool
    #: Kein laufender Auftrag: so sähe es aus, wenn heute bestellt würde.
    vorschau: bool


def tag(wert: Any) -> date | None:
    """Kalendertag in deutscher Zeit; leer bei leerem oder unlesbarem Wert."""
    if wert is None or wert == "":
        return None
    if isinstance(wert, datetime):
        zeit = wert
    elif isinstance(wert, date):
        return wert
    else:
        try:
            zeit = datetime.fromisoformat(str(wert).replace("Z", "+00:00"))
        except ValueError:
            return None
    if zeit.tzinfo is None:
        zeit = zeit.replace(tzinfo=ZoneInfo("UTC"))
    return zeit.astimezone(BERLIN).date()


def plus_werktage(start: date, werktage: int) -> date:
    """``werktage`` Werktage (Mo-Fr) nach ``start``."""
    tag_ = start
    rest = max(0, int(werktage))
    while rest:
        tag_ += timedelta(days=1)
        if tag_.weekday() < 5:
            rest -= 1
    return tag_


def aus_ebay_position(position: dict) -> dict:
    """Die Termine einer eBay-Bestellposition (``lineItems[]``), roh wie eBay sie liefert."""
    anweisung = position.get("lineItemFulfillmentInstructions") or {}
    return {"versand_bis": anweisung.get("shipByDate"),
            "lieferung_von": anweisung.get("minEstimatedDeliveryDate"),
            "lieferung_bis": anweisung.get("maxEstimatedDeliveryDate")}


def _fruehester(werte: list[date | None]) -> date | None:
    da = [w for w in werte if w is not None]
    return min(da) if da else None


def ebay_rahmen(positionen: list[dict]) -> EbayRahmen:
    """Der strengste Rahmen über alle Positionen: frühester Versand- und Liefertermin."""
    return EbayRahmen(
        _fruehester([tag(p.get("versand_bis")) for p in positionen]),
        _fruehester([tag(p.get("lieferung_von")) for p in positionen]),
        _fruehester([tag(p.get("lieferung_bis")) for p in positionen]),
    )


def shirtigo_plan(auftrag: dict | None, *, heute: date, produktion_werktage: int,
                  versand_werktage: int) -> ShirtigoPlan:
    """Bis wann Shirtigo verschickt und bis wann das Paket beim Kunden ist.

    Ein angehaltener Auftrag wird erst mit der Freigabe gedruckt, frühestens also heute.
    """
    laeuft = auftrag is not None and auftrag.get("status") not in _OHNE_WIRKUNG
    bestellt_am = tag(auftrag.get("angelegt_am")) if laeuft else None
    freigabe = tag(auftrag.get("freigegeben_am")) if laeuft else None
    produktion_ab = freigabe or heute
    versandt_am = tag(auftrag.get("versandt_am")) if laeuft else None
    versand_bis = versandt_am or plus_werktage(produktion_ab, produktion_werktage)
    return ShirtigoPlan(bestellt_am=bestellt_am, produktion_ab=produktion_ab,
                        versand_bis=versand_bis,
                        ankunft_bis=plus_werktage(versand_bis, versand_werktage),
                        versandt=versandt_am is not None, vorschau=not laeuft)


def _de(d: date | None) -> str:
    return d.strftime("%d.%m.") if d else "–"


def bewerte(rahmen: EbayRahmen, plan: ShirtigoPlan) -> dict:
    """Haken (True), Kreuz (False) oder kein Urteil (None, eBay nennt keine Termine)."""
    if rahmen.lieferung_bis is None:
        return {"passt": None, "gruende": ["eBay nennt für diese Bestellung keine Termine."]}
    # Massgeblich ist nur die Ankunft: Die eBay-Bestellung wird schon bei der Freigabe des
    # Drucks als verschickt gemeldet (Wunsch des Betreibers, 03.12.2026).
    gruende = []
    if rahmen.lieferung_bis and plan.ankunft_bis > rahmen.lieferung_bis:
        gruende.append(f"Ankunft bis {_de(plan.ankunft_bis)}, eBay sagt dem Käufer "
                       f"spätestens {_de(rahmen.lieferung_bis)} zu")
    return {"passt": not gruende, "gruende": gruende}


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


#: Bestellungen in diesen eBay-Zuständen brauchen keinen Druck mehr.
_ERLEDIGT = ("shipped", "cancelled", "refunded")


def fuer_bestellung(positionen: list[dict], auftrag: dict | None, *, heute: date,
                    produktion_werktage: int, versand_werktage: int,
                    bestellstatus: str | None = None) -> dict:
    """Alles, was die Bestellzeile zu den Terminen zeigt."""
    rahmen = ebay_rahmen(positionen)
    ebay = {"versand_bis": _iso(rahmen.versand_bis), "lieferung_von": _iso(rahmen.lieferung_von),
            "lieferung_bis": _iso(rahmen.lieferung_bis)}
    annahme = (f"Shirtigo: höchstens {produktion_werktage} Werktage Produktion + "
               f"{versand_werktage} Werktage Versand")
    laeuft = auftrag is not None and auftrag.get("status") not in _OHNE_WIRKUNG
    if bestellstatus in _ERLEDIGT and not laeuft:
        return {"ebay": ebay, "shirtigo": None, "passt": None,
                "gruende": ["Bereits ohne Shirtigo erledigt."], "annahme": annahme}
    plan = shirtigo_plan(auftrag, heute=heute, produktion_werktage=produktion_werktage,
                         versand_werktage=versand_werktage)
    return {
        "ebay": ebay,
        "shirtigo": {"bestellt_am": _iso(plan.bestellt_am), "produktion_ab": _iso(plan.produktion_ab),
                     "versand_bis": _iso(plan.versand_bis), "ankunft_bis": _iso(plan.ankunft_bis),
                     "versandt": plan.versandt, "vorschau": plan.vorschau},
        **bewerte(rahmen, plan),
        "annahme": annahme,
    }
