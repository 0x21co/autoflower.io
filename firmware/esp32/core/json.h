#ifndef MOTHERPLANT_CORE_JSON_H
#define MOTHERPLANT_CORE_JSON_H

// Die beiden Bausteine, aus denen dieser Node JSON schreibt (WP-186a).
//
// **Warum eigenständig und nicht in `mqtt_codec.cpp`.** Dort standen sie bis zum 2026-09-06
// im anonymen Namensraum. Seit ADR-0026 schreibt der Node dieselben Zahlen auch in einen
// HTTPS-Stapel — und ein zweiter Zahlenformatierer daneben wäre genau die Drift, die dieses
// Repository an anderer Stelle schon einmal bezahlt hat: dieselbe Regel an zwei Orten, und
// nichts erzwingt, dass sie gleich bleiben.
//
// Hier steht ein **Schreiber**, kein Parser. Gelesen wird JSON weiterhin nur in
// `mqtt_codec.cpp`, und zwar mit den dortigen Annahmen (flache Objekte, keine
// Verschachtelung) — die gehören zu dem, was der Hub schickt, und nicht hierher.

#include <string>

namespace motherplant {

/// Eine Zahl als JSON.
///
/// `%g` rundet auf 6 signifikante Stellen — genug für Prozent- und Sensorwerte, und ohne die
/// Nachkommastellen-Wüste, die `%f` bei einem glatten Wert wie `55.0` erzeugen würde.
std::string JsonNumber(double value);

/// Eine Zeichenkette als JSON-Literal, **mit Anführungszeichen und maskiert**.
///
/// **Der Aufrufer soll die Anführungszeichen nicht selbst setzen.** Genau dort entsteht sonst
/// der Fehler, den niemand sieht: ein Wert mit `"` oder `\` ergibt ein Dokument, das der
/// Empfänger ablehnt — und beim Node sieht das aus wie „der Server nimmt meine Werte nicht",
/// nicht wie ein Zeichenproblem. Steuerzeichen unter 0x20 werden als `\u00xx` geschrieben.
std::string JsonString(const std::string& value);

}  // namespace motherplant

#endif  // MOTHERPLANT_CORE_JSON_H
