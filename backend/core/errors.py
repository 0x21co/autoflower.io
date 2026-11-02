"""Fehlerhierarchie.

Jeder Fehler trägt einen stabilen `code`, damit Frontend und API-Clients auf
Zeichenketten statt auf HTTP-Status oder Meldungstexte reagieren können.
"""

from __future__ import annotations

from typing import Any


class AutoFlowerError(Exception):
    """Basisklasse aller fachlichen Fehler."""

    code = "internal_error"
    status_code = 500

    def __init__(self, message: str, **details: Any) -> None:
        super().__init__(message)
        self.message = message
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": self.details}


class NotFoundError(AutoFlowerError):
    code = "not_found"
    status_code = 404


class ValidationError(AutoFlowerError):
    code = "validation_error"
    status_code = 422


class ForbiddenError(AutoFlowerError):
    """Angemeldet, aber nicht berechtigt (Spec §57).

    Eigene Klasse und nicht `ValidationError`: die verwendete `_require_owner` in
    `api/v1/auth.py` und antwortete damit mit **422** — „Eingabe ungültig". Für einen
    Client ist das von einem Tippfehler im Feld nicht zu unterscheiden, und die Oberfläche
    kann nicht entscheiden, ob sie das Formular oder die Anmeldung anfassen muss
    (Review P2-7).
    """

    code = "forbidden"
    status_code = 403


class ConflictError(AutoFlowerError):
    code = "conflict"
    status_code = 409


class TooManyError(AutoFlowerError):
    """Zu viel auf einmal — abgewiesen, damit die Anlage weiterläuft (WP-183b).

    **Nicht `ValidationError`.** Der Stapel ist in Ordnung; es ist nur zu viel davon in zu
    kurzer Zeit. Ein 422 hiesse für den Node „reparier deine Nachricht", und er würde es
    versuchen — 429 heisst „warte", und das ist die einzige richtige Antwort.
    """

    code = "too_many"
    status_code = 429


class DriverError(AutoFlowerError):
    """Ein Gerätetreiber konnte eine Operation nicht ausführen."""

    code = "driver_error"
    status_code = 502


class DeviceUnavailableError(DriverError):
    code = "device_unavailable"
    status_code = 503


class ConfigurationError(AutoFlowerError):
    code = "configuration_error"
    status_code = 500
