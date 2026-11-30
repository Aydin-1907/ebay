"""Regelwerk Titel & Beschreibung (uebernommen aus Druckhelden): Vielfalt, Zielgruppe, Bloecke."""
from __future__ import annotations

import json
from types import SimpleNamespace

from app.config import Settings
from app.studio import angebotstext as at
from app.studio import ebay_weg


def _design(i: int, meta: dict, titel: str = "Motiv") -> SimpleNamespace:
    return SimpleNamespace(id=i, title=titel, meta_json=json.dumps(meta, ensure_ascii=False))


def _spruch(text: str, **mehr) -> dict:
    return {"radar": {"beschreibung": {"spruch": text, **mehr}}}


TSHIRT = ebay_weg.PRODUKTE["tshirt"]


# ---------------------------------------------------------------- Titel

def test_spruch_steht_vorn_in_title_case():
    t = ebay_weg.titel(_design(1, _spruch("ERST KAFFEE DANN CHARAKTER")), TSHIRT)
    assert t.startswith("Erst Kaffee Dann Charakter ")
    assert "KAFFEE" not in t and len(t) <= 80


def test_titel_variieren_je_angebot_und_bleiben_je_angebot_gleich():
    titel = {ebay_weg.titel(_design(i, _spruch("Angeln ist billiger als Therapie")), TSHIRT)
             for i in range(1, 13)}
    assert len(titel) >= 3                                  # Vielfalt ueber die Angebote
    eins = _design(7, _spruch("Angeln ist billiger als Therapie"))
    assert ebay_weg.titel(eins, TSHIRT) == ebay_weg.titel(eins, TSHIRT)   # fest je Angebot
    assert ebay_weg.titel(eins, TSHIRT) != ebay_weg.titel(eins, ebay_weg.PRODUKTE["hoodie"])


def test_spruch_enden_rotieren():
    st = at.TitelStoff(wort="T-Shirt", geschlecht="n", spruch="Ich bin im Urlaubsmodus")
    titel = [at.titel(st, zahl=z) for z in range(3)]
    assert any(t.startswith("Ich Bin Im Urlaubsmodus T-Shirt Mit Spruch") for t in titel)
    assert any(t.startswith("Ich Bin Im Urlaubsmodus Print T-Shirt") for t in titel)
    assert any(t.startswith("Ich Bin Im Urlaubsmodus T-Shirt ") and "Mit Spruch" not in t
               for t in titel)


def test_langer_spruch_erster_satz_vorn_sonst_stichworte():
    satz = at.TitelStoff(wort="T-Shirt", geschlecht="n",
                         spruch="Guten Morgen? Ganz dünnes Eis! Sprich mich erst nach dem dritten Kaffee an")
    assert at.titel(satz, zahl=0).startswith("Guten Morgen? Ganz Dünnes Eis! ")
    lang = at.TitelStoff(wort="T-Shirt", geschlecht="n",
                         spruch="Ich bin nicht faul ich bin im Energiesparmodus und das schon seit Jahren")
    t = at.titel(lang, zahl=0)
    assert "Faul Energiesparmodus" in t and not t.startswith("Ich Bin")


def test_zielgruppe_zuerst_mit_rotierenden_vorlagen():
    st = at.TitelStoff(wort="T-Shirt", geschlecht="n", spruch="So sieht ein richtig cooler Opa aus")
    titel = [at.titel(st, zahl=z) for z in range(4)]
    assert all(t.startswith("Opa ") for t in titel)
    assert any(t.startswith("Opa Spruch T-Shirt Witzig") for t in titel)
    assert any(t.startswith("Opa T-Shirt Für Opas Mit Spruch") for t in titel)
    assert any(t.startswith("Opa T-Shirt Mit Aufdruck") for t in titel)
    assert all("So Sieht Ein Richtig Cooler Opa Aus" in t for t in titel)
    mit_fueller = at.TitelStoff(wort="T-Shirt", geschlecht="n", fueller=("Lustig", "Geschenk"),
                                spruch="So sieht ein richtig cooler Opa aus")
    for z in range(4):
        t = at.titel(mit_fueller, zahl=z)
        assert sum(w in at.STIMMUNG for w in t.split()) == 1, t      # eine Stimmung, nicht zwei


def test_beginnt_der_spruch_mit_der_zielgruppe_steht_der_spruch_vorn():
    st = at.TitelStoff(wort="T-Shirt", geschlecht="n", spruch="Bester Chef der Welt")
    assert all(at.titel(st, zahl=z).startswith("Bester Chef Der Welt ") for z in range(6))


def test_objekt_ist_keine_zielgruppe():
    assert at.zielgruppe_im_spruch("Ich habe eine Tochter und eine Schaufel") is None
    assert at.zielgruppe_im_spruch("Ich bin nicht in Rente") is None
    assert at.zielgruppe_im_spruch("Mutter Natur ruft") is None
    assert at.zielgruppe_im_spruch("Der Chefkoch hat recht") is None
    assert at.zielgruppe_im_spruch("Meine Oma ist die Beste").name == "Oma"


def test_kinderware_bekommt_keine_eltern_vorlage():
    st = at.TitelStoff(wort="Kinder T-Shirt", geschlecht="n", spruch="Ich liebe meinen Papa",
                       kinder=True)
    assert all(at.titel(st, zahl=z).startswith("Ich Liebe Meinen Papa ") for z in range(4))


def test_ohne_spruch_rotiert_die_form_und_nie_witzig():
    st = at.TitelStoff(wort="Hoodie", geschlecht="m", kern="Bergpanorama",
                       fueller=("Geschenk", "Unisex"))
    titel = {at.titel(st, zahl=z) for z in range(5)}
    assert titel == {"Print Hoodie Bergpanorama Geschenk Unisex",
                     "Bedruckter Hoodie Bergpanorama Geschenk Unisex",
                     "Bergpanorama Hoodie Geschenk Unisex", "Bergpanorama Motiv Hoodie Geschenk Unisex",
                     "Hoodie Bergpanorama Geschenk Unisex"}
    design = _design(3, {"radar": {"thema": "Berge", "stichworte": ["Berge"]}}, "Bergpanorama")
    for p in ebay_weg.PRODUKTE.values():
        t = ebay_weg.titel(design, p)
        assert not {"Witzig", "Lustig", "Sprüche"} & set(t.split()), t


def test_weibliche_zielgruppe_ohne_herren():
    st = at.TitelStoff(wort="T-Shirt", geschlecht="n", spruch="Meine Oma ist die Beste",
                       fueller=("Herren", "Damen", "Geschenk"))
    for z in range(6):
        assert "Herren" not in at.titel(st, zahl=z)


def test_fremdsprachiger_spruch_kommt_nicht_in_den_titel():
    design = _design(2, _spruch("La vita è bella", sprache="andere"), "Sonne")
    assert "Vita" not in ebay_weg.titel(design, TSHIRT)


def test_nachbau_spruch_hat_vorrang():
    design = _design(4, {"nachbau": {"spruch": ["BESTE", "MAMA"]}, **_spruch("EESTE MAMA")})
    assert "Beste Mama" in ebay_weg.titel(design, TSHIRT)


def test_titel_nie_ueber_80_und_ohne_doppelte_woerter():
    lang = "Ich bin nicht faul ich bin im Energiesparmodus und das schon seit Jahren"
    for i in range(1, 9):
        t = ebay_weg.titel(_design(i, _spruch(lang)), TSHIRT)
        assert len(t) <= 80
        woerter = [w.lower() for w in t.split()]
        assert len(woerter) == len(set(woerter)), t


# ---------------------------------------------------------------- Beschreibung

def _text(i: int = 3, meta: dict | None = None, p=TSHIRT) -> str:
    return ebay_weg.beschreibung(_design(i, _spruch("Meine Oma ist die Beste") if meta is None
                                         else meta, "Oma"),
                                 p, Settings(), druck="Druck vorne: Brust mittig")


def test_beschreibung_hat_die_bloecke_des_regelwerks():
    text = _text()
    for kopf in ("🧺 Pflegehinweis", "📦 Lieferumfang", "🚚 Bearbeitung und Versand",
                 "📩 Fragen?", "Bei 30 °C auf links waschen"):
        assert kopf in text, kopf
    assert "„Meine Oma Ist Die Beste“" in text                     # Einstieg mit dem Spruch
    assert "• Material: 100 % Baumwolle" in text and "• Größen:" in text
    assert "Geschenk für Oma" in text and "fuer" not in text


def test_kein_paragraf_19_hinweis():
    text = _text()
    assert "Kleinunternehmer" not in text and "§ 19" not in text
    assert "inkl. 19 % MwSt." in text


def test_koepfe_und_einstieg_variieren_je_angebot():
    texte = {_text(i) for i in range(1, 25)}
    assert len(texte) >= 3


def test_tasse_ohne_pflegehinweis_und_ohne_groessen():
    text = _text(meta={}, p=ebay_weg.PRODUKTE["tasse"])
    assert "Pflegehinweis" not in text and "Größen:" not in text
    assert "• 1 × Tasse mit Aufdruck" in text


def test_beschreibung_escaped_und_ohne_gedankenstrich():
    text = _text(meta=_spruch("<b>Hallo</b> – Welt"))
    assert "<b>Hallo</b>" not in text and "&lt;b&gt;" in text
    assert " – " not in text
