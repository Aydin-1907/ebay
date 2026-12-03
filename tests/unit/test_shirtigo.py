"""Shirtigo: eBay-Bestellung per Klick angehalten uebertragen - ohne echten Aufruf, ohne Kosten."""
from __future__ import annotations

import json

import httpx
import pytest
from PIL import Image

from app.integrations import shirtigo
from app.studio import druckseiten, shirtigo_auftrag as sa
from app.studio.models import PodOrder, StudioDesign, StudioDruckauftrag

SCHLUESSEL = "test-schluessel-123"


# ---------------------------------------------------------------- Attrappe

def _rohling() -> dict:
    farben = [("White", "FFFFFF"), ("Black", "1B1B1B")]
    return {"colors": {"data": [
        {"color": name, "color_hex": hexwert, "sizes": [
            {"size": g, "base_product_sku": f"TU03T_{name}_{g}", "is_available": True}
            for g in ("S", "M", "L", "XL", "XXL")]}
        for name, hexwert in farben]}}


class _Shirtigo:
    """Merkt sich jeden Aufruf; legt nichts wirklich an."""

    def __init__(self, *, status: dict | None = None):
        self.hochgeladen: list[tuple[str, int]] = []
        self.bestellungen: list[dict] = []
        self.freigegeben: list[str] = []
        self.storniert: list[str] = []
        self.status = status or {}

    def basisprodukte(self, sku):
        return [_rohling()] if sku == "TU03T" else []

    def motiv_hochladen(self, png, name):
        self.hochgeladen.append((name, len(png)))
        return {"data": {"reference": f"D{len(self.hochgeladen)}"}}

    def bestellung_anlegen(self, bestellung):
        assert bestellung["is_onhold"] is True
        self.bestellungen.append(bestellung)
        return {"data": {"reference": "ORD-1", "status": "pending",
                         "gross_price": {"amount": 1485, "currency_factor": 100,
                                         "currency_code": "EUR"}}}

    def freigeben(self, referenz):
        self.freigegeben.append(referenz)

    def stornieren(self, referenz):
        self.storniert.append(referenz)

    def bestellung(self, referenz):
        return {"data": self.status}


def _motiv(db, tmp_path, *, groesse=(1024, 1024), titel="Erst Kaffee") -> StudioDesign:
    bild = Image.new("RGBA", groesse, (0, 0, 0, 0))
    for x in range(100, groesse[0] - 100):
        for y in (200, 201, 202):
            bild.putpixel((x, y), (255, 255, 255, 255))
    pfad = tmp_path / f"motiv-{groesse[0]}.png"
    bild.save(pfad)
    d = StudioDesign(title=titel, status="ready", image_url=f"/studio/bilder/{pfad.name}")
    db.add(d)
    db.commit()
    return d


def _bestellung(db, design, *, farbe="Schwarz", groesse="M", status="new",
                produktart="tshirt", kaeufer=None) -> PodOrder:
    o = PodOrder(channel="ebay", external_id="12-34567-89012", status=status,
                 positionen_json=json.dumps([{"titel": "T-Shirt Erst Kaffee", "menge": 1,
                                              "design_id": design.id, "produktart": produktart,
                                              "farbe": farbe, "groesse": groesse}]),
                 kaeufer_json=json.dumps(kaeufer if kaeufer is not None else {
                     "name": "Max Peter Muster", "strasse": "Musterweg 1", "plz": "12345",
                     "ort": "Musterstadt", "land": "de", "email": "kaeufer@example.com"}))
    db.add(o)
    db.commit()
    return o


# ---------------------------------------------------------------- Client

def test_client_schickt_bearer_und_verbirgt_den_schluessel():
    gesehen = {}

    def antwort(request: httpx.Request) -> httpx.Response:
        gesehen["auth"] = request.headers.get("Authorization")
        gesehen["pfad"] = request.url.path
        return httpx.Response(500, json={"message": f"kaputt {SCHLUESSEL}"})

    c = shirtigo.ShirtigoClient(SCHLUESSEL, http=httpx.Client(transport=httpx.MockTransport(antwort)))
    with pytest.raises(shirtigo.ShirtigoFehler) as fehler:
        c.freigeben("ORD-1")
    assert gesehen["auth"] == f"Bearer {SCHLUESSEL}"
    assert gesehen["pfad"] == "/api/order/ORD-1/release-onhold"        # Singular laut Doku
    assert SCHLUESSEL not in str(fehler.value)


def test_client_legt_nur_angehaltene_bestellungen_an():
    c = shirtigo.ShirtigoClient(SCHLUESSEL, http=httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(201, json={}))))
    with pytest.raises(shirtigo.ShirtigoFehler):
        c.bestellung_anlegen({"delivery": {}, "products": [{}], "is_onhold": False})
    with pytest.raises(shirtigo.ShirtigoFehler):
        shirtigo.ShirtigoClient("   ")


def test_euro_nur_aus_der_dokumentierten_form():
    assert shirtigo.euro({"amount": 1485, "currency_factor": 100}) == 14.85
    assert shirtigo.euro(1485) is None
    assert shirtigo.euro({"amount": 10, "currency_factor": 100, "currency_code": "USD"}) is None


# ---------------------------------------------------------------- Bausteine

def test_variante_nach_farbe_und_groesse():
    liste = sa.varianten(_rohling())
    assert sa.variante_fuer("Schwarz", "M", liste).sku == "TU03T_Black_M"
    assert sa.variante_fuer("Weiß", "2XL", liste).sku == "TU03T_White_XXL"
    assert sa.variante_fuer("Navy", "M", liste) is None
    assert sa.variante_fuer("Schwarz", "5XL", liste) is None


def test_druckmass_vergroessert_massvoll_und_lehnt_zu_kleines_ab():
    gross = sa.druckmass(1024, 1024, logo=False)
    assert gross["breite_mm"] == 280 and gross["offset_center_mm"] == 0 and gross["fehler"] is None
    assert gross["dpi"] >= sa.MIN_DPI and 1.0 < gross["faktor"] <= sa.MAX_VERGROESSERUNG
    assert sa.druckmass(400, 400, logo=False)["fehler"]
    hoch = sa.druckmass(1000, 2000, logo=False)
    assert hoch["breite_mm"] < 280                      # passt auf die Druckflaeche
    logo = sa.druckmass(600, 600, logo=True)
    assert logo["breite_mm"] == 50 and logo["genau"] is True
    assert logo["ziel_px"] == sa.MIN_PIXEL                # Shirtigo will mindestens 1000 px
    assert sa.druckmass(1200, 1200, logo=True)["faktor"] == 1.0


def test_lieferung_aus_der_ebay_anschrift(db, tmp_path):
    o = _bestellung(db, _motiv(db, tmp_path))
    daten, fehlt = sa.lieferung(o)
    assert (daten["firstname"], daten["lastname"]) == ("Max Peter", "Muster")
    assert daten["country"] == "DE" and fehlt == []
    leer = _bestellung(db, _motiv(db, tmp_path), kaeufer={"name": "Muster"})
    assert sa.lieferung(leer)[1] == ["Straße", "PLZ", "Ort", "Land"]


# ---------------------------------------------------------------- Uebertragen

def test_uebertragen_legt_angehalten_an_und_sperrt_doppelt(db, tmp_path):
    o = _bestellung(db, _motiv(db, tmp_path))
    c = _Shirtigo()

    a = sa.anlegen(db, o.id, bildordner=tmp_path, client=c)

    assert a["status"] == "angehalten" and a["referenz"] == "ORD-1" and a["preis_brutto_eur"] == 14.85
    b = c.bestellungen[0]
    assert b["is_onhold"] is True and b["external_reference"] == "12-34567-89012"
    assert b["delivery"]["lastname"] == "Muster" and b["delivery"]["street"] == "Musterweg 1"
    produkt = b["products"][0]
    assert produkt["base_product_sku"] == "TU03T_Black_M" and produkt["amount"] == 1
    druck = produkt["processings"][0]
    assert druck["processingarea_type"] == "front" and druck["width"] == 280
    assert druck["design_reference"] == "D1" and druck["offset_center"] == 0
    gespeichert = db.query(StudioDruckauftrag).one()
    notiz = json.loads(gespeichert.positionen)[0]
    assert notiz["helle_ware"] is False and notiz["drucke"][0]["vergroessert"] > 1.0
    assert "Muster" not in (gespeichert.positionen or "")          # keine Kundendaten hier

    with pytest.raises(sa.AuftragFehler) as zweimal:
        sa.anlegen(db, o.id, bildordner=tmp_path, client=c)
    assert zweimal.value.status == 409 and len(c.bestellungen) == 1


def test_weisses_shirt_bekommt_die_dunkle_schrift(db, tmp_path):
    o = _bestellung(db, _motiv(db, tmp_path), farbe="Weiß")
    c = _Shirtigo()
    sa.anlegen(db, o.id, bildordner=tmp_path, client=c)
    assert c.bestellungen[0]["products"][0]["base_product_sku"] == "TU03T_White_M"
    assert "helle-ware" in c.hochgeladen[0][0]
    assert any(p.name.endswith("-schwarzschrift.png") for p in tmp_path.iterdir())


def test_brustlogo_kommt_klein_und_genau(db, tmp_path):
    design = _motiv(db, tmp_path, groesse=(600, 600))
    druckseiten.setze(db, design, vorne=[{"design_id": design.id, **druckseiten.BRUSTLOGO}], hinten=[])
    o = _bestellung(db, design)
    c = _Shirtigo()
    sa.anlegen(db, o.id, bildordner=tmp_path, client=c)
    druck = c.bestellungen[0]["products"][0]["processings"][0]
    assert druck["width"] == 50 and druck["force_position"] is True
    assert druck["offset_top"] == 95 and druck["offset_center"] == 130


def test_rueckseite_geht_als_back_mit(db, tmp_path):
    vorn, hinten = _motiv(db, tmp_path), _motiv(db, tmp_path, groesse=(1200, 1200), titel="Rücken")
    druckseiten.setze(db, vorn, vorne=[{"design_id": vorn.id, **druckseiten.STANDARD}],
                      hinten=[{"design_id": hinten.id, **druckseiten.STANDARD}])
    c = _Shirtigo()
    sa.anlegen(db, _bestellung(db, vorn).id, bildordner=tmp_path, client=c)
    seiten = [d["processingarea_type"] for d in c.bestellungen[0]["products"][0]["processings"]]
    assert seiten == ["front", "back"] and len(c.hochgeladen) == 2


@pytest.mark.parametrize("status, text", [("pending", "nicht bezahlt"), ("cancelled", "storniert")])
def test_unbezahlt_oder_storniert_wird_nicht_uebertragen(db, tmp_path, status, text):
    o = _bestellung(db, _motiv(db, tmp_path), status=status)
    c = _Shirtigo()
    with pytest.raises(sa.AuftragFehler) as fehler:
        sa.anlegen(db, o.id, bildordner=tmp_path, client=c)
    assert text in str(fehler.value) and c.bestellungen == [] and c.hochgeladen == []


def test_kein_tshirt_wird_abgelehnt(db, tmp_path):
    o = _bestellung(db, _motiv(db, tmp_path), produktart="hoodie")
    with pytest.raises(sa.AuftragFehler) as fehler:
        sa.anlegen(db, o.id, bildordner=tmp_path, client=_Shirtigo())
    assert "kein T-Shirt" in str(fehler.value)


def test_zu_kleines_motiv_wird_vor_dem_anlegen_abgelehnt(db, tmp_path):
    o = _bestellung(db, _motiv(db, tmp_path, groesse=(300, 300)))
    c = _Shirtigo()
    with pytest.raises(sa.AuftragFehler):
        sa.anlegen(db, o.id, bildordner=tmp_path, client=c)
    assert c.bestellungen == []


def test_vorschau_schreibt_nichts(db, tmp_path):
    o = _bestellung(db, _motiv(db, tmp_path), groesse="2XL")
    c = _Shirtigo()
    v = sa.vorschau(db, o.id, client=c)
    assert v["sperre"] is None and v["positionen"][0]["sku"] == "TU03T_Black_XXL"
    assert c.bestellungen == [] and c.hochgeladen == [] and db.query(StudioDruckauftrag).count() == 0


# ---------------------------------------------------------------- Danach

def test_freigeben_nur_aus_angehalten(db, tmp_path):
    c = _Shirtigo()
    a = sa.anlegen(db, _bestellung(db, _motiv(db, tmp_path)).id, bildordner=tmp_path, client=c)
    assert sa.freigeben(db, a["auftrag_id"], client=c)["status"] == "freigegeben"
    assert c.freigegeben == ["ORD-1"]
    with pytest.raises(sa.AuftragFehler):
        sa.freigeben(db, a["auftrag_id"], client=c)


def test_abgleich_erkennt_cockpit_freigabe_und_sendung(db, tmp_path):
    c = _Shirtigo()
    a = sa.anlegen(db, _bestellung(db, _motiv(db, tmp_path)).id, bildordner=tmp_path, client=c)
    c.status = {"status": "in_production", "is_onhold": False}
    assert sa.abgleichen(db, a["auftrag_id"], client=c)["status"] == "freigegeben"
    c.status = {"status": "shipped", "shippings": {"data": [
        {"tracking_code": "00340434", "tracking_url": "https://example.com/t"}]}}
    neu = sa.abgleichen(db, a["auftrag_id"], client=c)
    assert neu["status"] == "versandt" and neu["sendungsnummer"] == "00340434"


def test_abgleich_liest_die_echte_einzelne_sendung(db, tmp_path):
    # So antwortet Shirtigo wirklich (orders/{ref}?include=products,shipping, 03.12.2026):
    # EIN Objekt „shipping" mit is_shipped - nicht die Liste „shippings".
    c = _Shirtigo()
    a = sa.anlegen(db, _bestellung(db, _motiv(db, tmp_path)).id, bildordner=tmp_path, client=c)
    c.status = {"status": "Versendet", "is_onhold": False, "shipping": {
        "is_shipped": True, "tracking_code": "00340434", "tracking_url": "https://example.com/t",
        "updated_at": "2026-12-04 14:30:00"}}
    neu = sa.abgleichen(db, a["auftrag_id"], client=c)
    assert neu["status"] == "versandt" and neu["sendungsnummer"] == "00340434"
    assert neu["versandt_am"].startswith("2026-12-04")


def test_noch_nicht_versendete_sendung_setzt_kein_versanddatum(db, tmp_path):
    c = _Shirtigo()
    a = sa.anlegen(db, _bestellung(db, _motiv(db, tmp_path)).id, bildordner=tmp_path, client=c)
    c.status = {"status": "In Produktion", "is_onhold": False, "shipping": {
        "is_shipped": False, "tracking_code": None, "updated_at": "2026-12-04 14:30:00"}}
    neu = sa.abgleichen(db, a["auftrag_id"], client=c)
    assert neu["status"] == "freigegeben" and neu["versandt_am"] is None


def test_storno_gibt_die_bestellung_wieder_frei(db, tmp_path):
    c = _Shirtigo()
    o = _bestellung(db, _motiv(db, tmp_path))
    a = sa.anlegen(db, o.id, bildordner=tmp_path, client=c)
    sa.stornieren(db, a["auftrag_id"], client=c)
    assert sa.sperre(db, o) is None
    assert sa.fuer_bestellung(db, o.id)["status"] == "storniert"


# ---------------------------------------------------------------- Review-Befunde 03.12.2026

def test_datenbank_sperrt_den_zweiten_laufenden_auftrag(db, tmp_path):
    o = _bestellung(db, _motiv(db, tmp_path))
    db.add(StudioDruckauftrag(pod_order_id=o.id, referenz="", status="anlegend"))
    db.commit()
    with pytest.raises(sa.AuftragFehler) as fehler:
        sa._vormerken(db, o)                     # derselbe Weg wie ein zweiter, schneller Klick
    assert fehler.value.status == 409


def test_fehlschlag_gibt_die_bestellung_wieder_frei(db, tmp_path):
    o = _bestellung(db, _motiv(db, tmp_path))

    class _Kaputt(_Shirtigo):
        def bestellung_anlegen(self, bestellung):
            raise shirtigo.ShirtigoFehler("Shirtigo antwortet 500")

    with pytest.raises(shirtigo.ShirtigoFehler):
        sa.anlegen(db, o.id, bildordner=tmp_path, client=_Kaputt())
    assert db.query(StudioDruckauftrag).one().status == "fehlgeschlagen"
    assert sa.anlegen(db, o.id, bildordner=tmp_path, client=_Shirtigo())["status"] == "angehalten"


def test_haengendes_anlegen_sperrt_nicht_ewig(db, tmp_path):
    from datetime import datetime, timedelta, timezone

    o = _bestellung(db, _motiv(db, tmp_path))
    alt = StudioDruckauftrag(pod_order_id=o.id, referenz="", status="anlegend")
    db.add(alt)
    db.commit()
    alt.created_at = datetime.now(timezone.utc) - timedelta(hours=1)
    db.commit()
    assert sa.anlegen(db, o.id, bildordner=tmp_path, client=_Shirtigo())["status"] == "angehalten"
    db.refresh(alt)
    assert alt.status == "fehlgeschlagen"


def test_freigabe_bei_shirtigo_aber_speicherfehler_wird_klar_gemeldet(db, tmp_path, monkeypatch):
    c = _Shirtigo()
    a = sa.anlegen(db, _bestellung(db, _motiv(db, tmp_path)).id, bildordner=tmp_path, client=c)
    from sqlalchemy.exc import OperationalError

    def _kaputt():
        raise OperationalError("COMMIT", {}, Exception("db weg"))

    monkeypatch.setattr(db, "commit", _kaputt)
    with pytest.raises(sa.AuftragFehler) as fehler:
        sa.freigeben(db, a["auftrag_id"], client=c)
    assert fehler.value.status == 502 and "Ref. ORD-1" in str(fehler.value)
    assert c.freigegeben == ["ORD-1"]


def test_sendungslink_nur_http(db, tmp_path):
    c = _Shirtigo()
    a = sa.anlegen(db, _bestellung(db, _motiv(db, tmp_path)).id, bildordner=tmp_path, client=c)
    c.status = {"shippings": [{"tracking_code": "1", "tracking_url": "javascript:alert(1)"}]}
    assert sa.abgleichen(db, a["auftrag_id"], client=c)["sendung_url"] is None


def test_422_nennt_nur_feldnamen_keine_kundendaten():
    def antwort(request):
        return httpx.Response(422, json={"errors": {"delivery.street": ["Musterweg 1 ungültig"]}})

    c = shirtigo.ShirtigoClient(SCHLUESSEL, http=httpx.Client(transport=httpx.MockTransport(antwort)))
    with pytest.raises(shirtigo.ShirtigoFehler) as fehler:
        c.stornieren("ORD-1")
    assert "delivery.street" in str(fehler.value) and "Musterweg" not in str(fehler.value)


# ---------------------------------------------------------------- Sendungsnummer an eBay

class _Ebay:
    """eBay-Ersatz: liest die Bestellung und merkt sich jede Meldung."""

    def __init__(self, *, storno="NONE_REQUESTED", vorhanden=(), versandstatus="NOT_STARTED"):
        self.storno, self.vorhanden, self.meldungen = storno, list(vorhanden), []
        self.versandstatus = versandstatus

    async def get_order_raw(self, ebay_order_id):
        return {"orderId": ebay_order_id, "cancelStatus": {"cancelState": self.storno},
                "orderFulfillmentStatus": self.versandstatus,
                "lineItems": [{"lineItemId": "1000", "quantity": 1},
                              {"lineItemId": "1001", "quantity": 2}]}

    async def get_shipping_fulfillments(self, ebay_order_id):
        return [{"tracking_number": n} for n in self.vorhanden]

    async def create_shipping_fulfillment(self, ebay_order_id, **daten):
        self.meldungen.append({"order": ebay_order_id, **daten})
        return "F1"


def _versandt(db, tmp_path, url="https://www.dhl.de/de/privatkunden.html?piececode=00340434"):
    c = _Shirtigo()
    o = _bestellung(db, _motiv(db, tmp_path))
    a = sa.anlegen(db, o.id, bildordner=tmp_path, client=c)
    c.status = {"shippings": [{"tracking_code": "00340434", "tracking_url": url}]}
    sa.abgleichen(db, a["auftrag_id"], client=c)
    return o, a["auftrag_id"]


async def test_sendung_geht_mit_allen_positionen_und_versanddienst_an_ebay(db, tmp_path):
    o, auftrag_id = _versandt(db, tmp_path)
    ebay = _Ebay()

    k = await sa.an_ebay_melden(db, auftrag_id, ebay=ebay)

    m = ebay.meldungen[0]
    assert m["order"] == "12-34567-89012" and m["tracking_number"] == "00340434"
    assert m["carrier_code"] == "DHL"
    assert m["line_items"] == [{"lineItemId": "1000", "quantity": 1},
                               {"lineItemId": "1001", "quantity": 2}]
    assert k["an_ebay_gemeldet"] is True and k["versanddienst"] == "DHL"
    db.refresh(o)
    assert o.status == "shipped"
    with pytest.raises(sa.AuftragFehler) as zweimal:
        await sa.an_ebay_melden(db, auftrag_id, ebay=ebay)
    assert zweimal.value.status == 409 and len(ebay.meldungen) == 1


async def test_schon_bei_ebay_hinterlegt_wird_nicht_doppelt_gemeldet(db, tmp_path):
    _, auftrag_id = _versandt(db, tmp_path, url="https://example.com/t")
    ebay = _Ebay(vorhanden=["00340434"])
    k = await sa.an_ebay_melden(db, auftrag_id, ebay=ebay)
    assert ebay.meldungen == [] and k["an_ebay_gemeldet"] is True and k["versanddienst"] == "Other"


async def test_storno_bei_ebay_blockiert_die_meldung(db, tmp_path):
    _, auftrag_id = _versandt(db, tmp_path)
    ebay = _Ebay(storno="CANCELED")
    with pytest.raises(sa.AuftragFehler):
        await sa.an_ebay_melden(db, auftrag_id, ebay=ebay)
    assert ebay.meldungen == []


async def test_ohne_sendungsnummer_wird_nichts_gemeldet(db, tmp_path):
    a = sa.anlegen(db, _bestellung(db, _motiv(db, tmp_path)).id, bildordner=tmp_path,
                   client=_Shirtigo())
    ebay = _Ebay()
    with pytest.raises(sa.AuftragFehler) as fehler:
        await sa.an_ebay_melden(db, a["auftrag_id"], ebay=ebay)
    assert "Sendungsnummer" in str(fehler.value) and ebay.meldungen == []


def test_versanddienst_aus_der_adresse():
    assert sa.versanddienst("https://tracking.dpd.de/x", vorgabe="Other") == "DPD"
    assert sa.versanddienst("https://www.myhermes.de/x", vorgabe="Other") == "Hermes"
    assert sa.versanddienst(None, vorgabe="Other") == "Other"


# ---------------------------------------------------------------- Schnittstelle

def test_router_verlangt_bestaetigung_und_dashboard_zeigt_den_auftrag(db, client, tmp_path):
    o = _bestellung(db, _motiv(db, tmp_path))
    assert client.post(f"/api/v1/shirtigo/bestellungen/{o.id}", json={}).status_code == 400
    assert client.post("/api/v1/shirtigo/auftraege/1/freigeben", json={}).status_code == 400
    assert client.post("/api/v1/shirtigo/auftraege/1/an-ebay", json={}).status_code == 400
    eintrag = next(x for x in client.get("/api/v1/pod/dashboard").json()["orders"] if x["id"] == o.id)
    assert "shirtigo" in eintrag and eintrag["shirtigo"] is None


# ---------------------------------------------------------------- Freigabe = bei eBay verschickt
# Wunsch des Betreibers (03.12.2026): Sobald der Druck bei Shirtigo bestellt ist, gilt die
# eBay-Bestellung als verschickt. Die Sendungsnummer kommt spaeter mit „An eBay melden".

def _freigegeben(db, tmp_path):
    c = _Shirtigo()
    o = _bestellung(db, _motiv(db, tmp_path))
    a = sa.anlegen(db, o.id, bildordner=tmp_path, client=c)
    sa.freigeben(db, a["auftrag_id"], client=c)
    return o, a["auftrag_id"], c


async def test_freigabe_meldet_die_bestellung_ohne_sendungsnummer_als_verschickt(db, tmp_path):
    o, auftrag_id, _ = _freigegeben(db, tmp_path)
    ebay = _Ebay()

    k = await sa.ebay_als_verschickt(db, auftrag_id, ebay=ebay)

    m = ebay.meldungen[0]
    assert m["order"] == "12-34567-89012" and m["tracking_number"] is None
    assert m["line_items"] == [{"lineItemId": "1000", "quantity": 1},
                               {"lineItemId": "1001", "quantity": 2}]
    assert m["shipped_date"]
    assert k["ebay_verschickt"] is True
    db.refresh(o)
    assert o.status == "shipped"
    await sa.ebay_als_verschickt(db, auftrag_id, ebay=ebay)       # zweiter Aufruf: nichts doppelt
    assert len(ebay.meldungen) == 1


async def test_angehaltener_auftrag_wird_nicht_als_verschickt_gemeldet(db, tmp_path):
    c = _Shirtigo()
    a = sa.anlegen(db, _bestellung(db, _motiv(db, tmp_path)).id, bildordner=tmp_path, client=c)
    ebay = _Ebay()
    with pytest.raises(sa.AuftragFehler) as fehler:
        await sa.ebay_als_verschickt(db, a["auftrag_id"], ebay=ebay)
    assert fehler.value.status == 409 and ebay.meldungen == []


async def test_bei_ebay_storno_wird_nichts_als_verschickt_gemeldet(db, tmp_path):
    _, auftrag_id, _ = _freigegeben(db, tmp_path)
    ebay = _Ebay(storno="IN_PROGRESS")
    with pytest.raises(sa.AuftragFehler):
        await sa.ebay_als_verschickt(db, auftrag_id, ebay=ebay)
    assert ebay.meldungen == []


async def test_schon_bei_ebay_verschickt_wird_nur_vermerkt(db, tmp_path):
    _, auftrag_id, _ = _freigegeben(db, tmp_path)
    ebay = _Ebay(versandstatus="FULFILLED")
    k = await sa.ebay_als_verschickt(db, auftrag_id, ebay=ebay)
    assert ebay.meldungen == [] and k["ebay_verschickt"] is True


async def test_sendungsnummer_folgt_nach_der_versandmeldung(db, tmp_path):
    o, auftrag_id, c = _freigegeben(db, tmp_path)
    ebay = _Ebay()
    await sa.ebay_als_verschickt(db, auftrag_id, ebay=ebay)
    c.status = {"shipping": {"is_shipped": True, "tracking_code": "00340434",
                             "tracking_url": "https://www.dhl.de/x", "updated_at": "2026-12-05 10:00:00"}}
    sa.abgleichen(db, auftrag_id, client=c)
    k = await sa.an_ebay_melden(db, auftrag_id, ebay=ebay)
    assert ebay.meldungen[-1]["tracking_number"] == "00340434" and k["an_ebay_gemeldet"] is True
