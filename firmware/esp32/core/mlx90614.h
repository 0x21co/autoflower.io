// Blatttemperatur eines MLX90614 am I2C-Bus, hier hinter dem M5Stack-NCIR-Sensor
// (WP-240c, Spec §7, docs/PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md PI-02).
//
// **Der Anlass:** ein M5Stack NCIR-Sensor an einem M5Stack Atom (Lite oder AtomS3 Lite).
// Darin sitzt ein **MLX90614** — ein kontaktloser Infrarot-Temperaturfuehler, kein
// Klimasensor mit Kontakt zur Luft. Er misst die Objekttemperatur dessen, worauf er
// zeigt: bei diesem Node ein Blatt. Das ist der physische Punktsensor-Pfad aus WP-240c,
// die einfachere Alternative zur maskierten Thermalkamera-Matrix (WP-240b, ENTFALLEN).
//
// **Warum das hier steht und nicht in main.cpp** (ADR-0014, wie sht3x.h): das ist die
// Logik, die falsch sein kann — Dekodierung und Umrechnung —, und sie ist ohne Arduino
// nativ pruefbar. Die Busanbindung selbst (`Wire`) bleibt in src/, sie ist Hardware.
//
// **Bewusst ohne PEC-Pruefung** (SMBus Packet Error Code, ein CRC-8 mit Startwert 0x00
// und Polynom 0x07 — ein anderes Polynom als beim SHT3x-CRC, 0x31, und darum keine
// gemeinsame Funktion mit `Sht3xCrc8`). Der Grund ist keine Bequemlichkeit, sondern eine
// Abwaegung ohne echte Hardware zum Gegenpruefen (Stand 2026-09-25, wie schon
// `hal_thermal.cpp` fuer die Vorgabe-Pins "noch nicht an echter Hardware gemessen"
// vermerkt hat): eine SMBus-PEC-Implementierung, die nur am Papier entstand und nie
// gegen ein echtes Bauteil lief, waere ein zweiter unbewiesener Baustein neben der
// eigentlichen Formel — und ein Fehler darin saehe genauso aus wie ein Sensor, der
// niemals eine gueltige PEC liefert: staendiges Schweigen statt einer Messung. Der Ersatz
// ist derselbe wie beim SHT3x der `kOutOfRange`-Fall: ein eng gefasster Plausibilitaets-
// bereich fuer eine Blatttemperatur. Ein wackliger Grove-Stecker ergibt damit zwar nicht
// immer einen erkennbaren Fehler wie mit PEC, aber ein grob falscher Wert (Bus-Rauschen,
// falsch gelesenes Byte) faellt ausserhalb dieses Bereichs heraus. Sollte sich das an
// echter Hardware als zu grobmaschig erweisen, ist PEC hier gezielt nachruestbar, ohne
// den Aufrufer (main.cpp) zu aendern.
#pragma once

#include <cstdint>

namespace motherplant {

// Die I2C-Adresse des MLX90614 (Datenblatt, SMBus-Adresse ab Werk).
//
// **Fest und nicht konfigurierbar** — dieselbe Begruendung wie bei `kSht3xAddress`: KISS,
// keine Loetbruecke am Grove-Stecker des M5Stack-NCIR-Sensors vorgesehen, und ein
// Konfigurationsfeld dafuer waere ein Schalter fuer einen Fall, den bisher niemand hat.
inline constexpr std::uint8_t kMlx90614Address = 0x5A;

// SMBus-Read-Word, Register 0x07 — TOBJ1, die Objekttemperatur (Datenblatt 8.3.1). Das
// ist die aus der Ferne gemessene Blatttemperatur, nicht die Umgebungstemperatur am Chip.
inline constexpr std::uint8_t kMlx90614RegisterObjectTemperature = 0x07;

// Wie viele Bytes eine Messung liefert: zwei Datenbytes. **Kein drittes Byte fuer PEC** —
// diese Datei liest und prueft keine PEC (Begruendung oben), darum wird sie auch nicht
// angefragt.
inline constexpr std::size_t kMlx90614FrameSize = 2;

struct Mlx90614Reading {
  double object_temperature_c = 0.0;
};

// Warum eine Messung nicht benutzbar war. **Getrennt von „kein Sensor da"** — dieselbe
// Unterscheidung wie bei `Sht3xError`: ein NACK auf dem Bus ist ein Verdrahtungsfehler,
// ein Wert ausserhalb des Plausibilitaetsbereichs ein defekter Sensor oder eine gestoerte
// Leitung (ohne PEC nicht weiter unterscheidbar). Zwei Ursachen statt drei, weil die
// Pruefsumme hier fehlt — siehe Kommentar oben.
enum class Mlx90614Error {
  kNone,
  kOutOfRange,
};

// Wandelt die zwei gelesenen Bytes (16 Bit, little-endian, Datenblatt 8.3.1) in eine
// Objekttemperatur in Grad Celsius.
//
// **Die Formel aus dem Datenblatt:** roh * 0,02 K - 273,15 = °C (0,02 K Aufloesung je
// LSB, Nullpunkt bei absolutem Nullpunkt). Bit 15 des Rohworts ist ein Fehlerflag fuer
// einen Bereichs-Ueberlauf im Sensor selbst (Datenblatt 8.3.1) — ist es gesetzt, ist der
// Wert nicht der Rest von 15 Bit, sondern ungueltig; das faellt hier unter denselben
// `kOutOfRange`-Fall wie ein Wert ausserhalb des Plausibilitaetsbereichs, weil beides zum
// selben Handeln fuehrt: nichts veroeffentlichen.
//
// `false` heisst: **nichts veroeffentlichen.** Der Fehlergrund steht in `error`.
bool DecodeMlx90614Measurement(const std::uint8_t* frame, std::size_t length,
                                Mlx90614Reading* out, Mlx90614Error* error);

// Plausibilitaetsbereich fuer eine **Blatttemperatur**, nicht der volle Chip-Messbereich
// (der reicht laut Datenblatt bis weit unter 0 °C und ueber 100 °C — das waere fuer die
// Kalibrierung an gefrorenem Fleisch gedacht, nicht fuer ein Pflanzenblatt). Ein Blatt in
// einem Zelt bewegt sich nicht ausserhalb dessen, was die Zone erzeugen kann: ein
// Wachstumsraum betreibt kein Heizgeraet auf 100 °C, und Frosttemperaturen sind ein
// abgeschaltetes Grow, kein laufendes. -10 °C bis 60 °C laesst reichlich Rand fuer die
// Randfaelle „Node steht in einem kalten Aufbewahrungsraum" oder „Sensor zeigt direkt auf
// ein Lampengehaeuse" — und faengt trotzdem den Fall ab, in dem eine gestoerte Leitung
// oder ein falsch gelesenes Byte einen Wert weit ausserhalb jeder realen Blatttemperatur
// ergibt. Werte daneben sind kein Blatt, sondern ein Defekt oder eine gestoerte Leitung —
// und ein Wert aus einem gestoerten Bus ist schlimmer als keiner, weil VPD/Delta darauf
// reagieren (WP-240a).
inline constexpr double kMlx90614MinLeafTemperatureC = -10.0;
inline constexpr double kMlx90614MaxLeafTemperatureC = 60.0;

}  // namespace motherplant
