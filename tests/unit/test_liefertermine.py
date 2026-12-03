from datetime import date

from app.studio import liefertermine as lt


# ---------------------------------------------------------------- Werktage
def test_werktage_ueberspringen_das_wochenende():
    # Do 03.12.2026 + 2 Werktage = Mo 07.12.2026
    assert lt.plus_werktage(date(2026, 12, 3), 2) == date(2026, 12, 7)


def test_werktage_ab_samstag_zaehlen_ab_montag():
    assert lt.plus_werktage(date(2026, 12, 5), 1) == date(2026, 12, 7)


def test_null_werktage_ist_der_tag_selbst():
    assert lt.plus_werktage(date(2026, 12, 3), 0) == date(2026, 12, 3)


# ---------------------------------------------------------------- eBay
def test_ebay_zeit_wird_als_deutscher_kalendertag_gelesen():
    # 23:59:59 deutscher Zeit am 07.12. steht bei eBay als 22:59:59Z.
    assert lt.tag("2026-12-07T22:59:59.000Z") == date(2026, 12, 7)


def test_ebay_rahmen_nimmt_die_strengste_position():
    rahmen = lt.ebay_rahmen([
        {"versand_bis": "2026-12-08T22:59:59.000Z", "lieferung_von": "2026-12-09T08:00:00.000Z",
         "lieferung_bis": "2026-12-12T08:00:00.000Z"},
        {"versand_bis": "2026-12-07T22:59:59.000Z", "lieferung_von": "2026-12-08T08:00:00.000Z",
         "lieferung_bis": "2026-12-11T08:00:00.000Z"},
    ])
    assert rahmen == lt.EbayRahmen(date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 11))


def test_ebay_rahmen_ohne_angaben_bleibt_leer():
    assert lt.ebay_rahmen([{"titel": "Shirt"}]) == lt.EbayRahmen(None, None, None)


def test_termine_aus_der_ebay_position():
    pos = {"lineItemFulfillmentInstructions": {
        "shipByDate": "2026-12-07T22:59:59.000Z",
        "minEstimatedDeliveryDate": "2026-12-08T08:00:00.000Z",
        "maxEstimatedDeliveryDate": "2026-12-11T08:00:00.000Z"}}
    assert lt.aus_ebay_position(pos) == {
        "versand_bis": "2026-12-07T22:59:59.000Z",
        "lieferung_von": "2026-12-08T08:00:00.000Z",
        "lieferung_bis": "2026-12-11T08:00:00.000Z"}


# ---------------------------------------------------------------- Shirtigo
HEUTE = date(2026, 12, 3)   # Donnerstag


def _plan(auftrag):
    return lt.shirtigo_plan(auftrag, heute=HEUTE, produktion_werktage=5, versand_werktage=2)


def test_ohne_auftrag_rechnet_die_vorschau_ab_heute():
    plan = _plan(None)
    assert plan.vorschau is True
    assert plan.versand_bis == date(2026, 12, 10)     # Do + 5 Werktage
    assert plan.ankunft_bis == date(2026, 12, 14)     # + 2 Werktage


def test_angehaltener_auftrag_startet_erst_mit_der_freigabe():
    plan = _plan({"status": "angehalten", "angelegt_am": "2026-12-01T10:00:00+00:00"})
    assert plan.vorschau is False
    assert plan.bestellt_am == date(2026, 12, 1)
    assert plan.versand_bis == date(2026, 12, 10)


def test_freigegebener_auftrag_rechnet_ab_der_freigabe():
    plan = _plan({"status": "freigegeben", "angelegt_am": "2026-11-30T10:00:00+00:00",
                  "freigegeben_am": "2026-12-01T09:00:00+00:00"})
    assert plan.versand_bis == date(2026, 12, 8)
    assert plan.ankunft_bis == date(2026, 12, 10)


def test_versandter_auftrag_nimmt_das_echte_versanddatum():
    plan = _plan({"status": "versandt", "freigegeben_am": "2026-12-01T09:00:00+00:00",
                  "versandt_am": "2026-12-02T15:00:00+00:00"})
    assert plan.versandt is True
    assert plan.versand_bis == date(2026, 12, 2)
    assert plan.ankunft_bis == date(2026, 12, 4)


def test_stornierter_auftrag_zaehlt_wie_keiner():
    assert _plan({"status": "storniert", "angelegt_am": "2026-11-01T10:00:00+00:00"}).vorschau is True


# ---------------------------------------------------------------- Urteil
RAHMEN = lt.EbayRahmen(date(2026, 12, 10), date(2026, 12, 11), date(2026, 12, 15))


def test_im_rahmen_gibt_einen_haken():
    urteil = lt.bewerte(RAHMEN, _plan(None))
    assert urteil["passt"] is True
    assert urteil["gruende"] == []


def test_massgeblich_ist_nur_die_ankunft_nicht_der_versand():
    # Wunsch des Betreibers (03.12.2026): Die eBay-Bestellung wird schon bei der Freigabe als
    # verschickt gemeldet - zaehlt nur, ob das Paket rechtzeitig beim Kunden ist.
    rahmen = lt.EbayRahmen(date(2026, 12, 8), date(2026, 12, 9), date(2026, 12, 15))
    urteil = lt.bewerte(rahmen, _plan(None))
    assert urteil["passt"] is True and urteil["gruende"] == []


def test_zu_spaete_ankunft_gibt_ein_kreuz():
    rahmen = lt.EbayRahmen(date(2026, 12, 10), date(2026, 12, 11), date(2026, 12, 12))
    assert lt.bewerte(rahmen, _plan(None))["passt"] is False


def test_ohne_ebay_termine_gibt_es_kein_urteil():
    assert lt.bewerte(lt.EbayRahmen(None, None, None), _plan(None))["passt"] is None


def test_gruende_enden_ohne_doppelten_punkt():
    rahmen = lt.EbayRahmen(date(2026, 12, 4), date(2026, 12, 4), date(2026, 12, 10))
    for grund in lt.bewerte(rahmen, _plan(None))["gruende"]:
        assert ".." not in grund


def test_schon_versandte_bestellung_ohne_auftrag_bekommt_kein_urteil():
    aus = lt.fuer_bestellung(
        [{"versand_bis": "2026-12-01T22:59:59.000Z", "lieferung_bis": "2026-12-07T08:00:00.000Z"}],
        None, heute=HEUTE, produktion_werktage=5, versand_werktage=2, bestellstatus="shipped")
    assert aus["passt"] is None
    assert aus["shirtigo"] is None
    assert aus["gruende"] == ["Bereits ohne Shirtigo erledigt."]


def test_zusammenfassung_fuer_die_bestellzeile():
    aus = lt.fuer_bestellung(
        [{"versand_bis": "2026-12-09T22:59:59.000Z", "lieferung_von": "2026-12-10T08:00:00.000Z",
          "lieferung_bis": "2026-12-15T08:00:00.000Z"}],
        None, heute=HEUTE, produktion_werktage=5, versand_werktage=2)
    assert aus["ebay"] == {"versand_bis": "2026-12-09", "lieferung_von": "2026-12-10",
                           "lieferung_bis": "2026-12-15"}
    assert aus["shirtigo"]["versand_bis"] == "2026-12-10"
    assert aus["shirtigo"]["vorschau"] is True
    assert aus["passt"] is True          # Ankunft 14.12. <= 15.12.
    assert aus["annahme"] == "Shirtigo: höchstens 5 Werktage Produktion + 2 Werktage Versand"
