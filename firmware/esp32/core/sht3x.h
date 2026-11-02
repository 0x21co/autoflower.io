// Temperatur und Luftfeuchte eines SHT3x am I2C-Bus (WP-220, Spec §7, §14).
//
// **Der Anlass:** ein M5Stack Atom Lite mit einer ENV-III-Einheit am Grove-Stecker. Darin
// sitzt ein **SHT30**, und die Firmware kannte bis hierher nur den DHT22 — einen Sensor an
// einer einzelnen Datenleitung. `sensor.dht.enabled 1` haette den ENV III nicht
// angesprochen, sondern endlos „Lesefehler" gemeldet: an einem I2C-Sensor ist kein
// DHT-Protokoll zu lesen. Keine Konfiguration konnte das heilen, es fehlte der Treiber.
//
// **Warum das hier steht und nicht in main.cpp** (ADR-0014, wie soil_moisture.h): das ist
// die Logik, die falsch sein kann — Prüfsumme und Umrechnung —, und sie ist ohne Arduino
// nativ prüfbar. Die Busanbindung selbst (`Wire`) bleibt in src/, sie ist Hardware.
//
// **Die Prüfsumme ist der Grund, warum dieser Sensor kein stiller Lügner ist.** Der SHT3x
// schickt zu jedem Messwort ein CRC-8 mit. Ein wackliger Grove-Stecker oder eine zu lange
// Leitung ergeben dann nicht eine plausible falsche Zahl, sondern einen erkennbaren
// Fehler — vorausgesetzt, jemand prüft es. Genau das tut diese Datei.
#pragma once

#include <cstdint>

namespace motherplant {

// Die I2C-Adresse der ENV-III-Einheit und jedes SHT3x mit ADDR auf GND.
//
// **Fest und nicht konfigurierbar.** Die zweite Adresse (0x45) entsteht nur, wenn man den
// ADDR-Pin selbst auf 3V3 legt; am Grove-Stecker ist das nicht vorgesehen. Ein
// Konfigurationsfeld dafuer waere ein Schalter fuer einen Fall, den bisher niemand hat
// (KISS) — und einer, den man beim Suchen eines stummen Sensors zuerst falsch stellt.
inline constexpr std::uint8_t kSht3xAddress = 0x44;

// Einzelmessung, hohe Wiederholgenauigkeit, **ohne Clock Stretching** (Datenblatt 4.3).
//
// Ohne Clock Stretching quittiert der Sensor eine zu fruehe Leseanfrage mit einem NACK,
// statt die Leitung festzuhalten. Das ist die Variante, die sich mit einem gewoehnlichen
// `Wire`-Treiber und einer Wartezeit sauber benutzen laesst; die haltende Variante haengt
// vom Verhalten des I2C-Kerns ab, und das ist auf einem ESP32 nichts, worauf man einen
// Sensor stuetzen will.
inline constexpr std::uint16_t kSht3xMeasureHighRepeatability = 0x2400;

// Wie lange eine Messung mit hoher Wiederholgenauigkeit hoechstens braucht (Datenblatt:
// 15 ms). Fuenf Millisekunden Zuschlag, damit ein Exemplar am Rand der Spezifikation nicht
// als „antwortet nicht" gilt.
inline constexpr std::uint32_t kSht3xMeasureDelayMs = 20;

// Wie viele Bytes eine Messung liefert: zwei Woerter mit je einer Pruefsumme.
inline constexpr std::size_t kSht3xFrameSize = 6;

struct Sht3xReading {
  double temperature_c = 0.0;
  double humidity_pct = 0.0;
};

// Warum eine Messung nicht benutzbar war. **Getrennt von „kein Sensor da"**: ein NACK auf
// dem Bus ist ein Verdrahtungsfehler, eine falsche Pruefsumme eine gestoerte Leitung, und
// ein Wert ausserhalb des Messbereichs ein defekter Sensor. Drei Ursachen, drei Handlungen.
enum class Sht3xError {
  kNone,
  kChecksum,
  kOutOfRange,
};

// Die Pruefsumme des SHT3x: CRC-8, Polynom 0x31, Startwert 0xFF, MSB zuerst, kein
// Abschluss-XOR (Datenblatt 4.4).
std::uint8_t Sht3xCrc8(const std::uint8_t* data, std::size_t length);

// Wandelt die sechs gelesenen Bytes in Temperatur und Feuchte.
//
// **Beide Pruefsummen werden geprueft, nicht eine.** Feuchte und Temperatur kommen als
// getrennte Woerter; eine gestoerte Leitung trifft nicht zuverlaessig beide. Wer nur die
// erste prueft, veroeffentlicht irgendwann eine geprueft richtige Temperatur neben einer
// ungeprueften Feuchte.
//
// `false` heisst: **nichts veroeffentlichen.** Der Fehlergrund steht in `error`, damit die
// serielle Ausgabe sagen kann, was zu tun ist.
bool DecodeSht3xMeasurement(const std::uint8_t* frame, std::size_t length, Sht3xReading* out,
                            Sht3xError* error);

// Der Messbereich des Bauteils (Datenblatt 1). Werte daneben sind kein Klima, sondern ein
// Defekt — und eine Zahl aus einem defekten Sensor ist schlimmer als keine, weil die
// Regelung darauf reagiert.
inline constexpr double kSht3xMinTemperatureC = -40.0;
inline constexpr double kSht3xMaxTemperatureC = 125.0;

}  // namespace motherplant
