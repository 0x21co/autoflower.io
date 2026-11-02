"""Prüfung der `driver_config` gegen das Schema des Treibers (Spec §10, §60).

Ohne diese Prüfung nimmt die Registry beliebiges JSON an, und ein Tippfehler
(`min_ouput`) fällt erst auf, wenn das Gerät nicht so läuft wie gedacht.

Die Prüfung ist bewusst schlicht: Pflichtfelder, Typen, unbekannte Felder. Kein
vollständiges JSON-Schema — ein Treiber, der mehr braucht, prüft im Konstruktor
weiter, so wie `MqttDriver` es mit `grow` tut.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

TYPE_MAP: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "number": (int, float),
    "integer": (int,),
    "boolean": (bool,),
    "object": (dict,),
    "array": (list,),
}


@dataclass(frozen=True, slots=True)
class ConfigProblem:
    field: str
    problem: str


@dataclass(frozen=True, slots=True)
class ConfigCheck:
    """Ergebnis einer Prüfung."""

    problems: tuple[ConfigProblem, ...] = ()
    defaults: dict[str, Any] = field(default_factory=dict)
    """Werte, die das Schema vorgibt und die in der Konfiguration fehlen. Der Aufrufer
    kann sie übernehmen, damit gespeicherte Geräte vollständig sind."""

    @property
    def ok(self) -> bool:
        return not self.problems

    def message(self) -> str:
        return "; ".join(f"{item.field}: {item.problem}" for item in self.problems)


def check_driver_config(
    config: dict[str, Any], schema: dict[str, Any], *, strict: bool = True
) -> ConfigCheck:
    """Prüft eine Treiberkonfiguration.

    `strict=False` erlaubt unbekannte Felder — sinnvoll für Treiber, die ihr Schema
    nur teilweise beschreiben. Standardmäßig wird ein unbekanntes Feld gemeldet: es ist
    fast immer ein Tippfehler.
    """
    problems: list[ConfigProblem] = []
    defaults: dict[str, Any] = {}

    for name, definition in schema.items():
        if not isinstance(definition, dict):
            continue
        required = bool(definition.get("required", False))
        has_default = "default" in definition

        if name not in config:
            if required:
                problems.append(ConfigProblem(field=name, problem="Pflichtfeld fehlt"))
            elif has_default:
                defaults[name] = definition["default"]
            continue

        expected = definition.get("type")
        if not isinstance(expected, str) or expected not in TYPE_MAP:
            continue
        value = config[name]
        # Bool ist in Python ein int — ohne diese Ausnahme wäre `True` eine gültige Zahl.
        if expected in ("number", "integer") and isinstance(value, bool):
            problems.append(
                ConfigProblem(field=name, problem=f"erwartet {expected}, erhalten boolean")
            )
            continue
        if not isinstance(value, TYPE_MAP[expected]):
            problems.append(
                ConfigProblem(
                    field=name,
                    problem=f"erwartet {expected}, erhalten {type(value).__name__}",
                )
            )

    if strict:
        for name in config:
            if name not in schema:
                problems.append(
                    ConfigProblem(
                        field=name,
                        problem="unbekanntes Feld — Tippfehler? Erlaubt: "
                        + ", ".join(sorted(schema)),
                    )
                )

    return ConfigCheck(problems=tuple(problems), defaults=defaults)
