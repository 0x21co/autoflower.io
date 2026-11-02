"""Simulationsmodus (Spec §49, §50).

Die komplette Plattform muss ohne echte Hardware laufen — sonst lassen sich Regeln,
API und Oberfläche nicht automatisch testen, und die Entwicklung hängt an
Bauteilen.

Aufteilung:

* `model` — physikalisches Modell einer Growbox
* `scenario` — Szenariodefinition, geladen aus YAML
* `runner` — fährt ein Szenario und speist Messwerte in die Plattform

Warum das Modell im Backend liegt und nicht in `simulations/`: es ist Teil der
Laufzeit (Betriebsmodus `SIMULATION`) und muss mit dem übrigen Code getestet und
typgeprüft werden. In `simulations/` liegen die Szenariodateien und eigenständige
Skripte.

Die Umrechnungen zwischen Temperatur, Feuchte und VPD liegen in
`core.psychrometrics` — die Derived Metrics Engine braucht sie ebenso.
"""
