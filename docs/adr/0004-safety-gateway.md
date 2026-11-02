# ADR-0004 — Genau ein Pfad zur Hardware

**Datum:** 2026-08-26 · **Status:** akzeptiert · **Spec:** §33, §34, §35, §36

## Kontext
KI soll Geräte steuern dürfen (Autonomie-Level 4/5), darf dabei aber nie
gefährliche Zustände erzeugen. Ein LLM mit direktem Geräte-Zugriff ist nicht
absicherbar.

## Entscheidung
1. Es gibt **ein** Actuation Gateway. Jede Aktoränderung — von Rule Engine, PID,
   Scheduler, AI oder Benutzer — läuft dort durch. Direkter Treiberzugriff aus
   anderen Modulen ist ein Bug, nicht eine Abkürzung.
2. Vor dem Gateway liegt die **Safety Policy Engine**, die gegen die Constraints aus
   §35 prüft und Aktionen clippt oder blockiert.
3. Das LLM erhält **nur** die Tools aus §33. Es gibt kein `set_fan(100)`.
   Ein KI-Wunsch ist ein *Proposal*, keine Aktion.
4. Blockierte Aktionen werden mit Begründung protokolliert, nie still verworfen.
5. Fällt der Hub aus, gehen Nodes in ein lokales Fail-Safe-Profil (§36, §37).

## Konsequenzen
Alle Aktorik ist an einer Stelle testbar und auditierbar; Explainability (§2) und
Wirkungsmessung (§51) hängen an genau diesem Punkt. Das Gateway ist damit ein
Single Point of Failure und braucht die höchste Testabdeckung im Projekt.
