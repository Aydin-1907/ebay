# CLAUDE.md — POD Shop

## Was das ist

Print-on-Demand-System für **Medienwerk** (eingetragenes Einzelunternehmen).
Store-Marke bei eBay ist **Druckhelden**, das Projekt heißt **POD Shop**.

**Kein Dropshipping.** Verkauft werden eigene Motive, gedruckt auf Bestellung.
Es wird nichts eingekauft, nichts weiterverkauft und bei keinem Lieferanten
bestellt. Wer im Code noch einen Lieferanten-, Einkaufs- oder Bestellweg findet,
hat einen Rest gefunden — kein gültiges Muster.

Der Weg: Motiv entwerfen (`app/studio/`) → drucken lassen (Printify) →
verkaufen (eBay als „Druckhelden", Spreadshirt im Aufbau). Später geplant:
weitere Verkaufskanäle (Etsy und andere).

## Eigenständig

Dieses Projekt gehört **Medienwerk** und steht für sich. Es gibt kein
Mutterprojekt, keinen geteilten Server und keine fremden Konten.

Es gibt eine Vorgeschichte: Teile des Handelsteils und der Studio-Trakt stammen
aus früheren eigenen Arbeiten und sind hier erprobt weitergeführt worden. Was
davon übrig ist, steht in diesem Verzeichnis — sonst nirgends.

Daraus folgt eine Regel, die nicht verhandelbar ist: **keine fremden
Zugangsdaten, keine fremden Deploy-Ziele.** Wer in einer Datei einen Schlüssel,
einen Server oder einen Pfad findet, der nicht zu diesem Projekt gehört, hat
einen Rest gefunden — kein gültiges Ziel. Solche Funde gehören entfernt, nicht
benutzt.

## Start und Tests

- Umgebung: `.venv\Scripts\python.exe` (Python 3.11)
- **Port 8030.** 8000 und 8010 werden gemieden — dort lagen früher andere
  Server, ein Zahlendreher soll nicht im falschen Dienst landen.
- Start: `START-DASHBOARD.bat`
- Tests: `python -m pytest -q` — über 1400 Tests, müssen vor jedem Commit grün
  sein. Ein voller Lauf dauert rund 15 Minuten.

## Aufbau

- `app/` — FastAPI, SQLAlchemy, SQLite. Der Verkaufsteil: eBay-Anbindung,
  Preise, Belege, Bank. Erprobt, aber aus der Dropshipping-Zeit — hier stehen
  noch Reste, die nicht mehr gebraucht werden.
- `app/studio/` — der Kreativteil: eigene Motive, Bilderzeugung, Printify.
  Standardmäßig **ausgeschaltet** (`STUDIO_ENABLED`).
- `app/integrations/spreadshirt.py` — zweiter Verkaufskanal, nur lesend.
- `app/static/index.html` — die alte Oberfläche (5.800 Zeilen, ein Stück).
- `app/static/studio.html` — der erste Bereich im neuen Design. Weitere Bereiche
  werden nach und nach nachgezogen.
- `docs/BAUPLAN-STUDIO-ETAPPE1.md` — die 20 Stellen, an denen der Riegel
  zwischen Studio und Handel sitzen muss.

## Eiserne Regeln

1. **Propose-only.** Nichts geht ohne Klick eines Menschen live. Kein Angebot,
   keine Preisänderung, kein Druckauftrag.
2. **Niemals automatisch löschen** — weder Listings noch Produkte. Nur als
   „Aktion erforderlich" kennzeichnen.
3. **Keine Schätzungen.** Fehlt ein Wert, bleibt er leer. Lieber eine Lücke als
   eine erfundene Zahl.
4. **Der Riegel `is_studio()`** trennt den Studio-Weg vom alten Verkaufsteil.
   Solange dort noch Dropshipping-Reste sitzen, muss jede Automatik, die
   Angebote anfasst, ihn einhängen.
5. **Kostenbremse.** Bilderzeugung nur mit gesetztem Tagesbudget. Ohne Budget
   wird nichts erzeugt.
6. **Marken- und Rechteprüfung** vor der Erzeugung, nicht danach. Ein
   verworfenes Bild kostet trotzdem Geld.
7. **Keine fremden Keys.** Siehe „Eigenständig“ oben.
8. §19-Kleinbetragsrechnungen, Nummern im Format `MW-JJJJ-NNNN`.

## Offene Punkte

- **Hochskalierung fehlt.** Von den 48 Motiven sind 19 druckfähig (4500×5400),
  28 zu klein — 1024×1536 ergibt nur 51 DPI bei 15 Zoll Druckbreite. Der
  Umrechner (`app/studio/postprocess/umrechner.py`) bricht dann ab, statt
  heimlich hochzurechnen; das ist Absicht. Was fehlt, ist der Weg drumherum:
  ein Hochskalierer oder eine Neuerzeugung in Druckgröße.
- **Der Dropshipping-Ausbau läuft noch.** AliExpress-Kern und Bestellimport
  sind raus; in Preisen, Belegen, Modellen und Tests stehen noch Reste. Bis das
  fertig ist, ist die Testsuite nicht grün.
- **Preis & Bestand hängt am Bericht.** Verlust und dünne Marge kommen nicht aus
  `/dashboard/summary`, sondern aus dem materialisierten `reprice-report`, der
  veralten kann.
- Eigener Server für Nachtjobs und den Motiv-Radar (braucht einen Browser).
- LUCID-Registrierung und Rechtstexte vor dem ersten Verkauf.
- **Vor dem ersten Push nach außen:** Die Historie enthält in frühen Commits
  einen Ausweis-Scan und die Gewerbeanmeldung. Aus der Nachverfolgung sind sie
  raus, aus der Geschichte nicht. Entweder bereinigen oder das Archiv frisch
  aufsetzen.
- **Keine Sicherung außer Haus.** Weder dieses Projekt noch das gebündelte
  Vorprojekt (`docs/vorprojekt/pod-shop-historie.bundle`) liegen irgendwo sonst.

## Erledigt, damit es niemand doppelt sucht

- eBay-Entwurf ohne Veröffentlichen: `POST /api/v1/products/{id}/ebay-draft`,
  Knopf „eBay-Entwurf" in Liste und Detailfenster.
- Kategorie: Das native Backend ermittelt sie selbst (eBay-Vorschlag zum Titel)
  und meldet klar, wenn keine zu finden ist. Die „0" geht nirgends mehr raus.
- Der Live-Knopf verlangt `bestaetigt=true` und fragt vorher nach.
- 33 Motive aus dem Vorprojekt liegen in `studio_designs`; die einmaligen
  Übernahme-Skripte sind nach getaner Arbeit gelöscht.
- Spuren fremder Betriebe sind aus Oberfläche, Favicon, Code, Tests und
  Rechtstexten entfernt; der Kontist-Rückruf hat keine Vorgabe mehr.
- Startseite „Heute": Aufgabenband statt Jahresumsatz. Kacheln mit 0
  verschwinden, jede springt vorgefiltert an die zuständige Stelle.
- Der Probebetrieb (`MOCK_EBAY=true`) hält **jeden Schreibzugriff** auf eBay an,
  nicht nur die Knöpfe. Die Sperre sitzt im HTTP-Weg des echten Clients
  (`_NurLesenClient` in `app/integrations/ebay.py`), weil sie an den Aufrufstellen
  siebenmal fehlte — unter anderem in zwei Zeitplaner-Jobs, die **ohne Klick**
  laufen. Lesen bleibt echt (dafür gibt es den echten Client), die Anmeldung auch;
  sonst stürbe das Lesen mit. Die Kopfleiste zeigt den Zustand „Probebetrieb".
- Varianten-Werkbank unter Optimierung: Bericht, Trockenlauf, Sammelreparatur
  und Bildreparatur je Listing. Von den 15 Varianten-Adressen hatten vorher
  genau zwei einen Knopf.
- **Motiv-Radar** (`app/studio/radar/`): Shop-Link rein, Motiv-Ideen raus. Vier
  Stufen — Link erkennen, Browser ernten, Signal rechnen, eigenen Prompt
  entwerfen. Die Grenze ist eine Prüfung, keine Absicht:
  `signale.enthaelt_wortlaut()` weist jeden Entwurf ab, der ein Zitat oder vier
  Wörter am Stück aus dem fremden Titel trägt. Zwei Eigenarten der Seiten stehen
  in den Modulköpfen: `ebay.de/str/<shop>` ist nur ein Schaufenster (die Liste
  hängt am Verkäufernamen `_ssn`), und **ohne Anmeldung zeigt eBay keine
  Verkaufszahlen** — das Signal ist dann nur die Position.
- **Hype-Puls** (`app/studio/radar/hype_puls.py`, 20.11.2026): Google Trends
  „Jetzt im Trend“ (RSS), meistgelesene de.wikipedia-Artikel und ein lokaler
  Anlass-Kalender – kostenlos, ohne Key. Jeder Punkt bekommt eine Ampel
  (frei / geschützt / ungeeignet) und fließt als Auftrag in jeden Trend-Lauf
  (`TREND_HYPE_PULS_AKTIV`). Geschützte Hypes wie ein Spiele-Release werden nur
  über das Lebensgefühl genutzt, nie über Name, Cover oder Figuren. Nur Werte,
  die die Quelle selbst nennt. Ansicht im Studio unter Design-Empfehlungen.
- **Bildaufbau wechselt** (`Trend.aufbau`, 20.11.2026): „motiv“ (großes Motiv,
  darunter höchstens drei Wörter), „spruch“ (Text im Fokus) oder „nur_motiv“.
  Die Websuche muss abwechseln; der Prompt setzt die Gewichtung. Kostenlose
  Kollektion: `motiv_kollektion.py` (18 Motiv-Ideen). Eine Videospiel-Kollektion
  gab es kurz und wurde auf Wunsch des Betreibers wieder entfernt.
- **Nachbau: Spruch-Motive in Masse** (`app/studio/radar/nachbau.py`, 30.11.2026, übernommen
  aus Druckhelden/dkaky). Radar-Funde analysieren (`beschreibe_motiv`, jetzt auch Figur/Sprache/
  Rückseite) → Empfehlung (freier Spruch, keine Figur, kein Treffer in
  `safety/marken_schutz.py` – Liste aus 38 echten eBay-Abschaltungen; stärkstes Signal zuerst) →
  Spruch vorher auf Lesefehler prüfen → erzeugen → Text im Bild nachlesen, bis 4 Versuche,
  falsche archiviert → `schriftfarbe.helle_ware_fassung` (färbt nur die Schrift). Stufen `frei`
  (Standard) und `mittel`; `nah` (fremdes Foto als Vorlage) bewusst nicht übernommen. Die
  Wortlaut-Sperre aus `umwandlung` gilt hier absichtlich nicht. Start nur mit `bestaetigt=true`
  nach Kostenansage; Sammellauf im Hintergrund, Oberfläche unter Motiv-Radar.
- **Titel & Beschreibung nach dem Druckhelden-Regelwerk** (`app/studio/angebotstext.py`,
  30.11.2026). Titel: Zielgruppe zuerst (4 Vorlagen), sonst Spruch zuerst (Ende rotiert),
  langer Spruch als Stichworte, ohne Spruch rotiert die Form (Print/Bedruckt/Motiv zuerst …) –
  fest je Motiv+Produkt. Title Case, eine Stimmung, „Witzig/Lustig" nur mit Spruch.
  Beschreibung: Emoji-Blöcke mit rotierenden Köpfen, Pflegehinweis, Lieferumfang,
  Versand/Fragen – **ohne** §19-Satz (regelbesteuert).
- **Shirtigo: eBay-Bestellung per Klick** (`app/studio/shirtigo_auftrag.py`, 03.12.2026,
  Vorbild Druckhelden). Startseite → „Letzte Bestellungen" → „An Shirtigo": legt den Auftrag
  **angehalten** an (kostet nichts), freigegeben wird im Cockpit oder per zweitem Klick.
  Nur T-Shirts (Rohling `SHIRTIGO_ROHLING_SKU`, Standard B&C #E190), Motiv in voller Auflösung,
  weiße Ware mit dunkler Schrift, höchstens 3-fach vergrößert auf 150 dpi. Brustlogo-Lage
  über `SHIRTIGO_LOGO_OFFSET_*` – beim ersten Auftrag in der Cockpit-Vorschau prüfen.
  Ein laufender Auftrag je Bestellung, von der DB erzwungen (`uq_druckauftrag_aktiv`).
  „An eBay melden" schickt Shirtigos Sendungsnummer an eBay (Versanddienst aus der
  Tracking-Adresse, sonst `EBAY_SHIPPING_CARRIER_CODE`) – vorher live geprüft: Storno →
  nichts, Nummer schon bei eBay → nur vermerkt.
- **Liefertermine eBay ↔ Shirtigo** (`app/studio/liefertermine.py`, 03.12.2026): Startseite,
  Spalte „Lieferzeit" als kleine Vergleichstabelle (Bestellt / Druck ab / Versand / Ankunft).
  eBays Frist kommt je Position aus `lineItemFulfillmentInstructions` (in `positionen_json`).
  Shirtigos API nennt keine Lieferzeit – gerechnet wird mit `SHIRTIGO_PRODUKTION_WERKTAGE`
  (5) + `SHIRTIGO_VERSAND_WERKTAGE` (2), sichtbar als Annahme. **Maßgeblich ist nur die
  Ankunft** (✓/✗). Mit der Freigabe des Drucks (Knopf oder ↻ nach Cockpit-Freigabe) wird die
  eBay-Bestellung **ohne Sendungsnummer als verschickt** gemeldet (`ebay_als_verschickt`); die
  Nummer folgt per „Sendungsnr. an eBay". Ob eBay die zweite Meldung mit Nummer annimmt, ist
  beim ersten echten Auftrag zu prüfen. Shirtigo liefert die Sendung als EIN Objekt `shipping`.
  Postgres-Spalten ergänzt `_postgres_spalten_ergaenzen()` in `app/database.py`.
- **Vom Motiv zum Produkt gibt es einen Weg** (`app/studio/produktweg.py`):
  Druckcheck ohne Wirkung, dann Printify-Entwurf mit Bestätigung. Der Umrechner
  sitzt zwingend dazwischen — `erstelle_produkt` prüft die Auflösung selbst
  nicht und hätte ein 1024er Motiv klaglos für 4500 hochgeladen.
