"""Playbooks für Agenten (ADR-0038): Abläufe und Regeln als Markdown, Deutsch und Englisch.

Die Dateien liegen in `api/mcp_playbooks/<schlüssel>.<sprache>.md` und werden mit dem Image
ausgeliefert. Der MCP-Server bietet jedes Playbook dreifach an — als Prompt, als Resource und
über das Werkzeug `playbook_get` —, weil nicht jeder Client alle drei nutzt (ChatGPT nach
unserem Kenntnisstand nur Werkzeuge). **Die Playbooks enthalten keine Zahlen**: Zielwerte
kommen aus den Phasen-Templates (CLAUDE.md §6).
"""

from __future__ import annotations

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
