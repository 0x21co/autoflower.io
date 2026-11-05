"""Playbooks für Agenten (ADR-0038): Abläufe und Regeln als Markdown, Deutsch und Englisch.

Die Dateien liegen in `api/mcp_playbooks/<schlüssel>.<sprache>.md` und werden mit dem Image
ausgeliefert. Der MCP-Server bietet jedes Playbook dreifach an — als Prompt, als Resource und
über das Werkzeug `playbook_get` —, weil nicht jeder Client alle drei nutzt (ChatGPT nach
unserem Kenntnisstand nur Werkzeuge). **Die Playbooks enthalten keine Zahlen**: Zielwerte
kommen aus den Phasen-Templates (CLAUDE.md §6).
"""

from __future__ import annotations

import re
from pathlib import Path

DIRECTORY = Path(__file__).parent / "mcp_playbooks"
LANGUAGES = ("de", "en")
DEFAULT_LANGUAGE = "de"

PLAYBOOKS: dict[str, dict[str, tuple[str, str]]] = {
    "rules": {
        "de": ("Regeln für Agenten", "Regeln, die bei jeder Aufgabe gelten. Zuerst lesen."),
        "en": ("Rules for agents", "Rules that apply to every task. Read first."),
    },
    "status": {
        "de": ("Status und Bericht", "Wie geht es meinem Grow (oder mehreren)?"),
        "en": ("Status and report", "How is my grow (or several) doing?"),
    },
    "history": {
        "de": ("Verlauf und Auswertung", "Was ist passiert, nach Urheber gruppiert."),
        "en": ("History and analysis", "What happened, grouped by origin."),
    },
    "diagnose": {
        "de": ("Fehler finden", "Konfigurations- und Anlagenfehler aufspüren."),
        "en": ("Find errors", "Track down configuration and installation problems."),
    },
    "setup": {
        "de": ("Anlage einrichten", "Einen Grow komplett einrichten, geführt im Gespräch."),
        "en": ("Set up an installation", "Set up a grow completely, guided in conversation."),
    },
    "karten": {
        "de": ("Karten (Anwendungsfälle)", "Fragen mit festem Ablauf: Beruhigung, Verstehen, Phasenwechsel, Notfall."),
        "en": ("Cards (use cases)", "Questions with a fixed flow: reassurance, understanding, phase change, emergency."),
    },
    "notizen": {
        "de": ("Notizen und Tagebuch", "Notiz per Satz anlegen, Tagebuch durchsuchen."),
        "en": ("Notes and diary", "Create a note from one sentence, search the diary."),
    },
}


def language_of(value: object) -> str:
    return value if isinstance(value, str) and value in LANGUAGES else DEFAULT_LANGUAGE


def read(key: str, language: object = None) -> str | None:
    """Der Text eines Playbooks, oder `None`, wenn es keines dieses Namens gibt."""
    if key not in PLAYBOOKS:
        return None
    path = DIRECTORY / f"{key}.{language_of(language)}.md"
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


# ── Einzelne Karten (aus `karten.<sprache>.md`) ───────────────────────────────

CARDS_KEY = "karten"
_CARD_HEAD = re.compile(r"^### (\d+\.\d+) (.+)$", re.MULTILINE)


def cards(language: object = None) -> dict[str, tuple[str, str]]:
    """Karten-Kennung (`"1.1"`) → (Titel, Text der Karte), in Dateireihenfolge."""
    text = read(CARDS_KEY, language) or ""
    heads = list(_CARD_HEAD.finditer(text))
    result: dict[str, tuple[str, str]] = {}
    for position, head in enumerate(heads):
        end = heads[position + 1].start() if position + 1 < len(heads) else len(text)
        body = text[head.start() : end]
        # Der nächste Gruppenkopf (`## 2. …`) gehört nicht mehr zur Karte.
        body = re.split(r"^## ", body, maxsplit=1, flags=re.MULTILINE)[0].rstrip()
        result[head.group(1)] = (head.group(2).strip().strip("„“\""), body)
    return result


def read_card(card: str, language: object = None) -> str | None:
    """Grundsätze der Karten plus der Ablauf **einer** Karte, oder `None`."""
    found = cards(language).get(card)
    if found is None:
        return None
    text = read(CARDS_KEY, language) or ""
    principles = text.split("\n---\n", 1)[0]
    return f"{principles.rstrip()}\n\n---\n\n{found[1]}\n"
