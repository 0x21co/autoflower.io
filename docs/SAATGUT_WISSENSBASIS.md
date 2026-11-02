# Saatgutbezogene Wissensbasis

**Stand:** 2026-09-09 · **Planung:** WP-255 (ursprünglich als WP-252 angelegt, beim
Zusammenführen dreier Branches am 2026-09-10 umnummeriert, s. `docs/STATUS.md`) ·
**Status:** Produktidee aufgenommen; Umsetzung offen.

## Produktziel

Der Nutzer wählt seinen Samen aus und erhält das relevante verfügbare Wissen mit
Quellen, Grenzen und Bezug zu seiner eigenen Pflanze — bereits bevor Sensordaten vorliegen.
Der Einstiegskunde bleibt der ambitionierte private Indoor-Grower.

Einstieg: **Hersteller/Züchter → Sorte → genaue Produktvariante bestätigen → Saatgutprofil
mit dem Grow verknüpfen.** Eine Verpackungsaufnahme kann später Kandidaten vorschlagen;
sie ersetzt keine Bestätigung bei mehrdeutigen Treffern.

„Alles, was du wissen musst“ ist die Nutzerabsicht, keine Zusicherung vollständigen Wissens.
Unbekannte Eigenschaften bleiben unbekannt. Ein Sortenname ist kein nachgewiesener
Genotyp; das Produkt heisst daher zunächst Sorten- und Saatgutprofil. Genotypdaten können
später als eigenständige, tatsächlich gemessene Quelle ergänzt werden.

## Drei Wissensebenen

| Ebene | Inhalt | Pflege |
|---|---|---|
| Grundwissen | Pflanzenbiologie, Messgrössen, allgemeine Zusammenhänge | Selten, fachlich geprüft und versioniert |
| Saatgutprofil | Züchter, Produktidentität, Variante, deklarierte Abstammung und Eigenschaften; Charge nur wenn bekannt | Neue Produkte, geänderte Angaben oder neue Evidenz gezielt einpflegen |
| Eigene Pflanze | Beobachtungen, tatsächlicher Verlauf, Ereignisse und Abweichungen | Fortlaufend aus dem Grow; keine automatische Verallgemeinerung |

Die Erwartung aus einem Saatgutprofil ist ein Ausgangspunkt, keine Diagnose und kein
automatisch gesetzter Sollwert. Individuelle Beobachtungen werden separat geführt.

## LLM und Wissenspflege

Die dauerhafte Wissensquelle ist eine strukturierte, versionierte Datenbank. Ein LLM kann
passende Einträge und Grow-Kontext abrufen (Retrieval-Augmented Generation/RAG), erklären
und mit Quellen darstellen. Aktualisierte Einträge benötigen kein erneutes Training des
Sprachmodells. Fine-Tuning ist keine Voraussetzung dieses Vorhabens.

Rechercheergebnisse werden einmal geprüft, gespeichert und wiederverwendet; nicht bei
jeder Nutzerfrage erneut recherchiert. Jede Aussage braucht Herkunft, Abruf-/Prüfdatum,
Gültigkeitsbereich und eine Version. Änderungen an Quellen erzeugen einen prüfbaren
Änderungsvorschlag statt einer stillen Überschreibung. Prüfintervalle sind quellenabhängig;
es gibt weder eine Pflicht zu täglichem Vollimport noch das Versprechen „nie aktualisieren“.

Ein Profil muss ohne LLM und ohne Internet aus dem lokal verfügbaren Bestand lesbar sein.
Cloud-Modelle und externe Bildverarbeitung folgen den bestehenden Freigaben. Ein LLM darf
fehlende Fakten nicht ergänzen, Quellenkonflikte nicht verdecken und keine Geräte steuern.

## Herkunft und Evidenz

Jede Aussage zeigt getrennt **Quellentyp** und **Prüfstatus**. Vorgesehene verständliche
Kennzeichnungen sind:

- Herstellerangabe.
- Wissenschaftlich belegt, mit Studie und deren Gültigkeitsbereich.
- In vergleichbaren Grows beobachtet, mit Fallzahl und Vergleichsbedingungen.
- Für deine Pflanze beobachtet beziehungsweise bestätigt.
- Unbekannt oder widersprüchlich.

Herstellerangaben werden nicht durch Wiederholung zu wissenschaftlichen Belegen. Eine
Nutzerbestätigung ist keine genetische Messung. Widersprechende Aussagen bleiben mit ihren
Quellen erhalten. Übernommene Inhalte benötigen dokumentierte Nutzungsrechte; keine
ungeprüfte Übernahme fremder Kataloge oder Bilder. Es wurde noch kein Datenanbieter gewählt.

## MVP-Vertrag (WP-255, konkretisiert 2026-09-10)

Geprüfte Wiederverwendung, bevor etwas Neues entsteht (Umfang #1): `grow.models.Grow`
trägt bereits `genetics: str | None` — freier Text, keine strukturierte Identität, bleibt
als Anzeige-Fallback unverändert bestehen. `GrowProfile` ist ein Rezept für eine **Anlage**
(Zonen, Sicherheitsgrenzen, Spec §13) und beantwortet damit eine andere Frage als ein
Saatgutprofil — dieselbe Abgrenzung, aus demselben Grund, die ADR-0020 schon einmal für
`PhaseTemplate` gegen `GrowProfile` getroffen hat: eine gemeinsame Tabelle mit einem
`kind`-Unterschied liest dasselbe Feld je nach Zeile verschieden. Das Saatgutprofil bekommt
deshalb eigene Tabellen, kein `ProfileKind.SEED`. Der beleggebundene Assistant (`ai/
assistant.py::Evidence`, `ai/herkunft.py::Herkunft`, WP-024/153) liefert bereits die Form
für „Aussage plus Beleg plus Herkunft" — die Wissensaussage hier übernimmt dieselbe Form,
statt eine dritte Fläche zu erfinden (genau die Wiederholung, die WP-153 selbst schon
einmal aufgelöst hat).

### 1. Datenmodell (neues Modul `backend/seed_knowledge/models.py`, WP-256)

**`SeedIdentity`** (`UUIDPrimaryKey`, `Timestamped`, `HasMetadata`) — die Saatgutidentität:

| Feld | Typ | Bemerkung |
|---|---|---|
| `breeder` | `str \| None` | Züchter/Hersteller. `None` heisst „nicht bekannt", nicht „egal". |
| `name` | `str` | Sortenname, z. B. „Testsorte #4" (Fixture) — kein Genotypnachweis. |
| `variant` | `str \| None` | z. B. „Feminized", „Auto", Produktlinie. |
| `aliases` | `JSONB list[str]` | Für die Suche; ersetzt nicht `name`. |
| `batch` | `str \| None` | Optional, Umfang #2 der Idee oben — nie Pflicht. |

Kein Unique-Constraint auf `(breeder, name, variant)`: zwei Züchter dürfen exakt denselben
Sortennamen führen (Akzeptanz #2), und das ist beabsichtigt unterscheidbar, nicht ein
Datenfehler. Ein Trigram- oder einfacher `ILIKE`-Index auf `name`/`aliases` genügt für die
Suche der Kandidaten (WP-256, keine Volltextsuche als Vorbedingung).

**`Source`** (`UUIDPrimaryKey`, `Timestamped`) — die Quelle einer Aussage:

| Feld | Typ | Bemerkung |
|---|---|---|
| `publisher` | `str` | Herausgeber/Autor. |
| `reference` | `str \| None` | URL oder Zitat-Referenz. |
| `published_at` | `date \| None` | Publikationsdatum, falls bekannt. |
| `checked_at` | `datetime` | Wann zuletzt geprüft — Grundlage für Prüfintervalle. |
| `usage_rights` | `Enum SourceRights` | `PUBLIC`, `LICENSED_EXCERPT`, `SUMMARY_ONLY`,
  `INTERNAL_NOTE` — bestimmt, ob ein Ausschnitt oder nur eine Zusammenfassung gespeichert
  werden darf. Kein `usage_rights`, keine Speicherung (Umfang #4/„Herkunft und Evidenz"). |

**`KnowledgeClaim`** (`UUIDPrimaryKey`, `Timestamped`) — eine einzelne Wissensaussage,
sowohl für Grundwissen (`seed_identity_id = NULL`) als auch für ein Saatgutprofil:

| Feld | Typ | Bemerkung |
|---|---|---|
| `seed_identity_id` | `FK SeedIdentity, NULL, ON DELETE CASCADE` | `NULL` = Grundwissen. |
| `property_key` | `str` | z. B. `flowering_time_days`, `photoperiod_sensitivity`. Offene Menge wie bei `GrowPhase.targets` — nie eine Enum-Liste, die eine Migration für jede neue Eigenschaft braucht. |
| `value` | `JSONB` | `{"min":.., "max":.., "unit":..}` oder `{"text":..}` — Spanne oder Freitext, wie bei den bestehenden Zielwert-Strukturen. |
| `scope` | `str \| None` | Gültigkeitsbereich, z. B. „Indoor, gemässigte Breiten". |
| `evidence_type` | `Enum EvidenceType` | `MANUFACTURER`, `SCIENTIFIC`, `COMMUNITY_OBSERVED`, `USER_CONFIRMED`, `UNKNOWN_OR_CONFLICTING` — exakt die fünf Kennzeichnungen aus „Herkunft und Evidenz" oben. |
| `review_status` | `Enum ReviewStatus` | `DRAFT`, `PENDING_REVIEW`, `APPROVED`, `REJECTED`, `SUPERSEDED`. Nur `APPROVED` und nicht `SUPERSEDED` ist über die Lese-API sichtbar. |
| `version` | `int` | Fortlaufend je `(seed_identity_id, property_key, source_id)`-Faden. |
| `supersedes_id` | `FK KnowledgeClaim, NULL` | Verweist auf die Vorversion; die alte bleibt in der Historie, verschwindet nur aus der aktuellen Ansicht. |
| `source_id` | `FK Source, NOT NULL` | **Jede Aussage braucht eine Quelle** — DB-Constraint, keine Konvention. Eine „für deine Pflanze beobachtet"-Aussage bekommt eine `Source` mit `publisher = "Grow #<n>"`, `usage_rights = INTERNAL_NOTE`. |

Herstellerangaben werden nicht durch `review_status = APPROVED` zu wissenschaftlichen
Belegen — `evidence_type` und `review_status` sind zwei getrennte Achsen (Umfang #2: „Prüf­
status" heisst redaktionell geprüft/freigegeben, nicht inhaltlich validiert).

**Konflikte** entstehen nicht als eigenes Feld, sondern strukturell: zwei `APPROVED`-Claims
mit gleichem `(seed_identity_id, property_key)` und unterschiedlichem `value` **beide**
bleiben stehen; die Lese-API (§3) gibt beide zurück statt eines gemittelten oder zuletzt
geschriebenen Werts. Das ist Absicht (Umfang #5, Akzeptanz #3), keine Lücke.

**Grow-Zuordnung** — kein neues Vertrags-Objekt, zwei neue Spalten auf `Grow` (Umfang #1,
vorhandenes Feld genutzt statt verdoppelt):

- `Grow.seed_identity_id: str | None`, `FK SeedIdentity, ON DELETE SET NULL` — analog zu
  `Grow.profile_id`. `NULL` ist der Normalzustand für „unbekannt", blockiert nichts
  (Akzeptanz #2). `Grow.genetics` bleibt unverändert als Freitext-Fallback, z. B. wenn nur
  ein Name ohne bestätigte Identität eingetragen wird.
- `Grow.seed_identity_confirmed_at: datetime | None` — Zeitpunkt der Bestätigung. Zusammen
  mit `KnowledgeClaim.created_at`/`supersedes_id` ergibt das die „nachvollziehbare Version"
  aus Umfang #4: `WHERE created_at <= confirmed_at AND (supersedes_id IS NULL OR
  <Nachfolger>.created_at > confirmed_at)` liefert den Wissensstand zum Bestätigungszeit­
  punkt, ohne eine eigene Versionsnummer auf `SeedIdentity` zu pflegen.

**ADR-0025 berücksichtigt:** keine der drei Tabellen setzt eine mandantenübergreifende
Produktionsdatenbank voraus. Jede Kundeninstanz pflegt ihren eigenen Bestand; ein
kuratierter Export/Import (Umfang #6 unten) ist der einzige Weg, Einträge zwischen
Instanzen zu teilen — kein gemeinsamer Katalog-Server.

### 2. API-Vertrag (`backend/api/v1/seed_profiles.py`, Präfix `/seed-profiles`, WP-256)

| Endpunkt | Zweck | Zustände, die er explizit benennt |
|---|---|---|
| `GET /seed-profiles/search?q=` | Kandidaten nach Name/Alias/Züchter. | Kein Treffer → `{"results": [], "known": false}`, kein Fehler. Mehrere Treffer → `ambiguous: true`, **keine** automatische Zusammenführung. |
| `GET /seed-profiles/{id}` | Identität + gruppierte Aussagen je `property_key`, optional `?as_of=<datetime>`. | Eigenschaft ohne freigegebene Aussage fehlt einfach in der Antwort (kein erfundenes `null`). Widersprüchliche Aussagen: beide im selben Eintrag, `conflict: true`. |
| `GET /seed-profiles/{id}/claims/{claim_id}/evidence` | Volle Quellenangabe einer einzelnen Aussage. | 404 bei `SUPERSEDED`/`REJECTED` über diesen Weg — Historie ist ein separater, admin-seitiger Zugriff, nicht Teil der Produktoberfläche. |
| `POST /grows/{grow_id}/seed-assignment` | `{"seed_identity_id": str \| null}` einem Grow zuordnen. | `null` ist ein gültiger, ausdrücklicher „bleibt unbekannt"-Aufruf, keine Fehlermeldung. Setzt `seed_identity_confirmed_at`. |
| `POST /admin/seed-knowledge/import` | Kuratierten Stapel `Source` + `KnowledgeClaim` als `DRAFT` einspielen. | Kein LLM beteiligt; reiner Dateneinspielweg (CSV/JSON), Umfang #6. |
| `POST /admin/seed-knowledge/claims/{id}/review` | `{"status": "approved" \| "rejected", "note": str}`. | Nur so wird eine Aussage lesbar (`APPROVED`) — kein Import ist automatisch freigegeben. |

Alle sechs oben genannten Lese-Endpunkte funktionieren ohne KI-Anbieter — reine
Datenbankabfragen. Eine spätere `POST /seed-profiles/{id}/ask` (RAG-Erklärung) ist
ausdrücklich **kein** Teil dieses Vertrags, sondern WP-258.

### 3. Kuratierter Import ohne LLM-Neutraining (Umfang #4)

Import (`/admin/seed-knowledge/import`) legt `Source` und `KnowledgeClaim` mit
`review_status = DRAFT` an. Ein Mensch prüft und setzt `APPROVED`/`REJECTED`
(`/admin/seed-knowledge/claims/{id}/review`) — dasselbe Zwei-Schritt-Muster wie
Recommendations in Spec §55 (`new` → `accepted`/`rejected`). Eine geänderte Quelle erzeugt
einen **neuen** `KnowledgeClaim` mit `supersedes_id` auf den alten, nie ein Überschreiben
(„prüfbarer Änderungsvorschlag statt stiller Überschreibung", wie oben im Dokument
gefordert). Ein Sprachmodell wird an keiner Stelle dieses Ablaufs befragt oder verändert —
Wissenspflege ist reine Datenbankarbeit; ein LLM liest später nur, was hier freigegeben
wurde (Umfang #7).

### 4. Testvertrag (Umfang #5) — Verhalten, nicht Implementierung

Alle Fixtures erfunden (`Testzüchter`, `Testsorte`), keine reale Züchter- oder Sortendaten:

1. `test_same_name_different_breeder_stays_distinct` — zwei `SeedIdentity` mit gleichem
   `name`, verschiedenem `breeder`; Suche liefert beide, keine Zusammenführung.
2. `test_unknown_seed_does_not_block_grow` — `Grow` mit `seed_identity_id=None` lässt sich
   anlegen, starten und fortführen wie jeder andere.
3. `test_ambiguous_search_is_not_auto_resolved` — mehrdeutiger Treffer setzt `ambiguous`,
   keine Seite wählt selbstständig einen Kandidaten aus.
4. `test_conflicting_approved_claims_are_both_returned` — zwei `APPROVED`-Aussagen zu
   derselben Eigenschaft mit unterschiedlichem `evidence_type` erscheinen beide, `conflict`
   gesetzt.
5. `test_claim_without_source_is_rejected` — `KnowledgeClaim` ohne `source_id` scheitert an
   der DB-Constraint, nicht erst an einer Anwendungsprüfung.
6. `test_manufacturer_evidence_is_not_upgraded_by_review` — `APPROVED` ändert nie
   `evidence_type`; eine Herstellerangabe bleibt eine Herstellerangabe.
7. `test_superseded_claim_hidden_from_profile_kept_in_history` — `GET /seed-profiles/{id}`
   zeigt nur den Nachfolger; die Vorversion bleibt per `supersedes_id`-Kette auffindbar.
8. `test_as_of_returns_state_at_confirmation_time` — `?as_of=<confirmed_at>` liefert exakt
   den Stand, der beim Zuordnen sichtbar war, auch nachdem neuere Claims hinzukamen.
9. `test_missing_property_is_absent_not_null` — eine nie belegte Eigenschaft fehlt im
   Antwortobjekt vollständig, statt als `null`/`"unbekannt"`-Platzhalter aufzutauchen.
10. `test_llm_explainer_degrades_without_provider` — (WP-258, hier als Anforderung
    vorgemerkt) fällt ein Anbieter aus, liefert die Erklärung dieselben freigegebenen
    Aussagen unformatiert zurück, exakt das Muster aus `ai/assistant.py::Herkunft`
    (`erzeugt_von = REGEL`), nie einen Fehler ohne Dateninhalt.

### 5. Folgepakete (Umfang #6)

| WP | Titel | Abhängigkeit | Umfang |
|---|---|---|---|
| WP-256 | Saatgut-Wissensbasis: Datenmodell und API | 255 | Migration, `seed_knowledge`-Modul, Endpunkte und Tests aus §1–§4 oben. Kein Hardware-Feature — kein Simulation Driver nötig (§74 gilt nur für Hardware). |
| WP-257 | Saatgutprofil in der Produktoberfläche | 256 | Ablauf Hersteller→Sorte→Variante bestätigen→Grow-Zuordnung; getrennte Darstellung der Evidenztypen; Konfliktanzeige. |
| WP-258 | Beleggebundene LLM-Erklärung für Saatgutprofile (optional) | 256 | Nur lesend über freigegebene Aussagen + erlaubten Grow-Kontext, `ai/assistant.py`-Muster (Evidence/Herkunft) wiederverwendet, Fallback ohne Anbieter Pflicht. |

Verpackungs-Bilderkennung und automatisierte Web-Recherche bleiben unnummerierte
Backlog-Ideen ohne Akzeptanzkriterien — sie brauchen zuerst eine Anbieter-/Rechteentscheidung
des Benutzers, bevor daraus ein WP wird.

## Abgrenzung

WP-255 definiert den ersten umsetzbaren Schnitt. Laufzeitcode, umfassender Sortenkatalog,
Verpackungserkennung, automatische Webrecherche, Modelltraining und Lernen über fremde
Grows sind Folgepakete. Kein Genotypnachweis aus einem Handelsnamen, keine Diagnose- oder
Ertragsgarantie und kein Aktorpfad. Bestehende Pflanzenintelligenz- und Safety-Grenzen bleiben.

Der langfristige Wert ist die überprüfbare Verbindung von Saatgutwissen und tatsächlichen
Verläufen, nicht eine reine Sortenenzyklopädie. Anlagenübergreifende Erkenntnisse benötigen
später Einwilligung, geeignete Vergleichsfälle und gesonderte Validierung.

## Wissenschaftliche Grundlage für die Identitätsgrenze

- Schwabe & McGlaughlin: [Genetic tools weed out misconceptions of strain reliability in
  Cannabis sativa](https://pmc.ncbi.nlm.nih.gov/articles/PMC7815053/), 2019.
  Handelsnamen sind keine verlässliche eindeutige genetische Identität.
- [Genomic and Chemical Diversity of Commercially Available High-CBD Industrial Hemp
  Accessions](https://pmc.ncbi.nlm.nih.gov/articles/PMC8293613/), 2021.
  Genetische und phänotypische Konsistenz muss geprüft werden; Samen- und Klonmaterial
  dürfen nicht als identisch behandelt werden.

Quellen dienen der Begriffsabgrenzung, nicht als validierter Saatgutkatalog.
