"""Aufgaben-Werkzeuge des MCP-Servers (ADR-0038): Status, Report, Verlauf, Diagnose, Einrichtung.

**Sie bündeln, sie rechnen nicht.** Jedes Werkzeug ruft die vorhandenen Endpunkte (durch
`AuthGuardMiddleware`, also mit Rolle, Umfang und Sperren des Aufrufers) und gibt deren Antworten
zusammengestellt zurück. Ein Agent braucht so einen Aufruf statt zehn, und die Fachlogik bleibt dort,
wo sie getestet ist. Die einzige eigene Logik sind die **benannten Prüfungen** in `diagnose` und
`setup_checklist`; jede steht mit Schlüssel und Begründung da und erfindet keine Zahlen.

Ein Teilaufruf, der scheitert, bricht das Werkzeug nicht ab: sein Abschnitt enthält dann
`{"error": <Status>, "detail": …}`, damit der Agent sieht, was fehlt, statt auf ein Teilbild zu
vertrauen.
"""

# ruff: noqa: E501 — die benannten Hinweise sind Klartext-Zeilen, die man als Ganzes lesen soll

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

Call = Callable[..., Awaitable[tuple[int, Any]]]
"""`await call(method, path, params=None, body=None) -> (status, json)`."""

MAX_GROWS = 5
HISTORY_DEFAULT_DAYS = 7
HISTORY_MAX = 300
ACTOR_ORDER = ("user", "automation", "ai", "agent", "system")


async def _get(call: Call, path: str, params: dict[str, Any] | None = None) -> Any:
    status, payload = await call("GET", path, params=params)
    if status == 200:
        return payload
    detail = payload.get("message") if isinstance(payload, dict) else payload
    return {"error": status, "detail": detail}


def _failed(value: Any) -> bool:
    return isinstance(value, dict) and "error" in value and "detail" in value


async def _gather(**parts: Awaitable[Any]) -> dict[str, Any]:
    names = list(parts)
    results = await asyncio.gather(*parts.values())
    return dict(zip(names, results, strict=True))


async def resolve_grows(call: Call, grow_ids: Any) -> list[dict[str, Any]] | dict[str, Any]:
    """Die gemeinten Grows: die genannten (höchstens 5) oder alle aktiven."""
    if isinstance(grow_ids, list) and grow_ids:
        grows = await asyncio.gather(
            *[_get(call, f"/api/v1/grows/{gid}") for gid in grow_ids[:MAX_GROWS]]
        )
        return list(grows)
    active = await _get(call, "/api/v1/grows", {"status": "active", "limit": MAX_GROWS})
    return active if isinstance(active, list) else active


async def _one_status(call: Call, grow: dict[str, Any]) -> dict[str, Any]:
    if _failed(grow):
        return grow
    gid = grow["id"]
    parts = await _gather(
        monitoring=_get(call, f"/api/v1/monitoring/{gid}"),
        current=_get(call, "/api/v1/measurements/current", {"grow_id": gid}),
        devices=_get(call, "/api/v1/devices/status", {"grow_id": gid}),
        open_alerts=_get(
            call, "/api/v1/alerts", {"grow_id": gid, "only_open": "true", "limit": 20}
        ),
        stale_sensors=_get(call, "/api/v1/sensors/stale", {"grow_id": gid}),
    )
    return {"grow": grow, **parts}


async def grow_status(call: Call, args: dict[str, Any]) -> Any:
    """Aktueller Zustand eines oder mehrerer Grows: Phase, Ampel, Sensoren, Geräte, Alarme."""
    grows = await resolve_grows(call, args.get("grow_ids"))
    if isinstance(grows, dict):
        return grows
    if not grows:
        return {"grows": [], "hinweis": "Es gibt keinen aktiven Grow."}
    return {"grows": await asyncio.gather(*[_one_status(call, g) for g in grows])}


async def grow_report(call: Call, args: dict[str, Any]) -> Any:
    """Der ausführlichere Bericht: Status plus Phasen mit Zielbereichen, Regeln, Empfehlungen."""
    grows = await resolve_grows(call, args.get("grow_ids"))
    if isinstance(grows, dict):
        return grows
    reports = []
    for grow in grows:
        if _failed(grow):
            reports.append(grow)
            continue
        gid = grow["id"]
        status, extra = await asyncio.gather(
            _one_status(call, grow),
            _gather(
                phases=_get(call, f"/api/v1/grows/{gid}/phases"),
                zones=_get(call, f"/api/v1/grows/{gid}/zones"),
                safety=_get(call, f"/api/v1/safety/{gid}"),
                automations=_get(call, "/api/v1/automations", {"grow_id": gid}),
                open_recommendations=_get(
                    call,
                    "/api/v1/recommendations",
                    {"grow_id": gid, "open_only": "true", "limit": 20},
                ),
                pending_proposals=_get(
                    call, "/api/v1/agent-proposals", {"grow_id": gid, "status": "pending"}
                ),
            ),
        )
        automations = extra.get("automations")
        if isinstance(automations, list):
            extra["automations"] = [
                {k: a.get(k) for k in ("id", "name", "enabled", "priority", "last_triggered_at")}
                for a in automations
            ]
        reports.append({**status, **extra, "pdf": f"/api/v1/export/{gid}/report.pdf"})
    return {"reports": reports}


def _slim_audit(entry: dict[str, Any]) -> dict[str, Any]:
    keys = ("occurred_at", "actor_id", "subject_type", "subject_id", "action", "outcome", "reason")
    slim = {k: entry.get(k) for k in keys}
    slim["value_after"] = entry.get("value_after")
    return slim


async def grow_history(call: Call, args: dict[str, Any]) -> Any:
    """Was passiert ist: Audit-Log nach Akteur gruppiert, dazu die Timeline (Notizen, Ereignisse)."""
    gid = args.get("grow_id")
    if not isinstance(gid, str) or not gid:
        return {"error": 422, "detail": "grow_id fehlt."}
    since = args.get("since")
    if not isinstance(since, str) or not since:
        since = (datetime.now().astimezone() - timedelta(days=HISTORY_DEFAULT_DAYS)).isoformat()
    limit = min(int(args.get("limit") or 100), HISTORY_MAX)
    parts = await _gather(
        audit=_get(call, "/api/v1/audit", {"grow_id": gid, "since": since, "limit": limit}),
        timeline=_get(call, f"/api/v1/events/timeline/{gid}"),
    )
    audit, timeline = parts["audit"], parts["timeline"]
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if isinstance(audit, list):
        for entry in audit:
            groups[str(entry.get("actor_type", "system")).lower()].append(_slim_audit(entry))
    ordered = {k: groups[k] for k in ACTOR_ORDER if k in groups} | {
        k: v for k, v in groups.items() if k not in ACTOR_ORDER
    }
    result: dict[str, Any] = {
        "grow_id": gid,
        "since": since,
        "actions_by_actor": ordered,
        "counts": {k: len(v) for k, v in ordered.items()},
    }
    if isinstance(timeline, list):
        notes = [e for e in timeline if e.get("source") == "manual"]
        others = [e for e in timeline if e.get("source") != "manual"]
        result["notes_and_manual_events"] = notes[-limit:]
        result["other_events"] = others[-limit:]
    else:
        result["timeline"] = timeline
    if _failed(audit):
        result["audit_error"] = audit
    return result


def _current_phase(phases: Any) -> dict[str, Any] | None:
    if not isinstance(phases, list):
        return None
    running = [p for p in phases if p.get("started_at") and not p.get("ended_at")]
    return running[-1] if running else None


def _finding(severity: str, key: str, who: str, text: str) -> dict[str, str]:
    return {"severity": severity, "key": key, "who": who, "text": text}


async def grow_diagnose(call: Call, args: dict[str, Any]) -> Any:
    """Befunde zu einem Grow: Rohdaten der Prüfungen plus benannte Hinweise."""
    gid = args.get("grow_id")
    if not isinstance(gid, str) or not gid:
        return {"error": 422, "detail": "grow_id fehlt."}
    d = await _gather(
        monitoring=_get(call, f"/api/v1/monitoring/{gid}"),
        consistency=_get(call, "/api/v1/automations/consistency-check", {"grow_id": gid}),
        target_usage=_get(call, f"/api/v1/ai-mode/{gid}/target-usage"),
        preflight=_get(call, f"/api/v1/ai-mode/{gid}/preflight"),
        stale=_get(call, "/api/v1/sensors/stale", {"grow_id": gid}),
        roles=_get(call, f"/api/v1/devices/roles/{gid}"),
        safety=_get(call, f"/api/v1/safety/{gid}"),
        phases=_get(call, f"/api/v1/grows/{gid}/phases"),
    )
    findings: list[dict[str, str]] = []
    mon, safety, roles = d["monitoring"], d["safety"], d["roles"]
    if isinstance(mon, dict) and not _failed(mon):
        if mon.get("overall") != "ok":
            findings.append(_finding("warning", "monitoring", "agent", str(mon.get("summary", ""))))
        for item in mon.get("out_of_range") or []:
            findings.append(
                _finding("warning", "out_of_range", "agent", f"Außerhalb des Zielbereichs: {item}")
            )
        for item in mon.get("without_sensor") or []:
            findings.append(
                _finding("warning", "without_sensor", "human", f"Kein Sensor für: {item}")
            )
    if isinstance(d["stale"], list) and d["stale"]:
        findings.append(
            _finding(
                "warning",
                "stale_sensors",
                "human",
                f"{len(d['stale'])} Sensor(en) ohne aktuelle Werte.",
            )
        )
    if isinstance(safety, dict) and safety.get("configured") is False:
        findings.append(
            _finding(
                "high",
                "safety_not_configured",
                "proposal",
                "Keine Sicherheitsgrenzen gesetzt: der Grow läuft ungeschützt. Als Vorschlag anlegen (propose_change).",
            )
        )
    if isinstance(safety, dict) and safety.get("breach"):
        findings.append(_finding("high", "safety_breach", "human", str(safety["breach"])))
    if isinstance(roles, dict) and roles.get("missing_required"):
        findings.append(
            _finding(
                "high",
                "missing_roles",
                "human",
                f"Pflichtrollen ohne Gerät: {', '.join(roles['missing_required'])}",
            )
        )
    cons = d["consistency"]
    if isinstance(cons, dict) and isinstance(cons.get("findings"), list):
        for f in cons["findings"]:
            findings.append(
                _finding(
                    str(f.get("severity", "info")),
                    f"consistency:{f.get('code')}",
                    "agent",
                    str(f.get("message", "")),
                )
            )
    phase = _current_phase(d["phases"])
    if phase is None and isinstance(d["phases"], list):
        findings.append(
            _finding(
                "warning",
                "no_active_phase",
                "agent",
                "Keine laufende Phase: ohne sie gibt es keine Zielbereiche.",
            )
        )
    elif phase is not None:
        if not phase.get("targets"):
            findings.append(
                _finding(
                    "high",
                    "phase_without_targets",
                    "agent",
                    f"Phase '{phase.get('name')}' hat keine Zielbereiche.",
                )
            )
        if not phase.get("light_schedule"):
            findings.append(
                _finding(
                    "info",
                    "phase_without_light_schedule",
                    "agent",
                    f"Phase '{phase.get('name')}' hat keinen Lichtplan.",
                )
            )
    order = {"high": 0, "warning": 1, "info": 2}
    findings.sort(key=lambda f: order.get(f["severity"], 3))
    return {"grow_id": gid, "findings": findings, "raw": d}


def _item(key: str, ok: bool, who: str, detail: str) -> dict[str, Any]:
    return {"key": key, "ok": ok, "who": who, "detail": detail}


async def setup_checklist(call: Call, args: dict[str, Any]) -> Any:
    """Was zu einer vollständigen Einrichtung noch fehlt — und wer es erledigt."""
    gid = args.get("grow_id")
    if not isinstance(gid, str) or not gid:
        return {
            "complete": False,
            "items": [
                _item(
                    "grow",
                    False,
                    "agent",
                    "Noch kein Grow. Zuerst anlegen (POST /api/v1/grows, mit Zonen und Phasen).",
                )
            ],
            "next": ["grow"],
        }
    d = await _gather(
        grow=_get(call, f"/api/v1/grows/{gid}"),
        zones=_get(call, f"/api/v1/grows/{gid}/zones"),
        phases=_get(call, f"/api/v1/grows/{gid}/phases"),
        sensors=_get(call, "/api/v1/sensors", {"grow_id": gid}),
        stale=_get(call, "/api/v1/sensors/stale", {"grow_id": gid}),
        devices=_get(call, "/api/v1/devices", {"grow_id": gid}),
        roles=_get(call, f"/api/v1/devices/roles/{gid}"),
        automations=_get(call, "/api/v1/automations", {"grow_id": gid}),
        safety=_get(call, f"/api/v1/safety/{gid}"),
        proposals=_get(call, "/api/v1/agent-proposals", {"grow_id": gid, "status": "pending"}),
    )
    if _failed(d["grow"]):
        return {"complete": False, "error": d["grow"]}
    items: list[dict[str, Any]] = []
    zones, phases = d["zones"], d["phases"]
    items.append(
        _item(
            "zones",
            isinstance(zones, list) and len(zones) >= 1,
            "agent",
            f"{len(zones) if isinstance(zones, list) else '?'} Zone(n)",
        )
    )
    items.append(
        _item(
            "phases",
            isinstance(phases, list) and len(phases) >= 1,
            "agent",
            f"{len(phases) if isinstance(phases, list) else '?'} Phase(n)",
        )
    )
    if isinstance(phases, list) and phases:
        no_targets = [p.get("name") for p in phases if not p.get("targets")]
        no_light = [p.get("name") for p in phases if not p.get("light_schedule")]
        items.append(
            _item(
                "phase_targets",
                not no_targets,
                "agent",
                "Zielbereiche fehlen in: " + ", ".join(map(str, no_targets))
                if no_targets
                else "Alle Phasen haben Zielbereiche.",
            )
        )
        items.append(
            _item(
                "light_schedules",
                not no_light,
                "agent",
                "Lichtplan fehlt in: " + ", ".join(map(str, no_light))
                if no_light
                else "Alle Phasen haben einen Lichtplan.",
            )
        )
    sensors = d["sensors"]
    items.append(
        _item(
            "sensors",
            isinstance(sensors, list) and len(sensors) >= 1,
            "human",
            f"{len(sensors) if isinstance(sensors, list) else '?'} Sensor(en) zugeordnet",
        )
    )
    if isinstance(d["stale"], list) and d["stale"]:
        items.append(
            _item(
                "sensors_fresh",
                False,
                "human",
                f"{len(d['stale'])} Sensor(en) ohne aktuelle Werte.",
            )
        )
    devices = d["devices"]
    items.append(
        _item(
            "devices",
            isinstance(devices, list) and len(devices) >= 1,
            "human",
            f"{len(devices) if isinstance(devices, list) else '?'} Gerät(e)",
        )
    )
    roles = d["roles"]
    if isinstance(roles, dict) and not _failed(roles):
        items.append(
            _item("device_roles", bool(roles.get("ok")), "agent", str(roles.get("summary", "")))
        )
    automations = d["automations"]
    items.append(
        _item(
            "automations",
            isinstance(automations, list) and len(automations) >= 1,
            "agent",
            "Regelvorschläge: GET /api/v1/automation-wizard/{grow_id}/suggestions, dann POST …/apply.",
        )
    )
    safety = d["safety"]
    pending = d["proposals"] if isinstance(d["proposals"], list) else []
    pending_kinds = {p.get("kind") for p in pending}
    configured = isinstance(safety, dict) and safety.get("configured") is True
    items.append(
        _item(
            "safety_limits",
            configured,
            "proposal",
            "Gesetzt."
            if configured
            else (
                "Vorschlag wartet auf Freigabe."
                if "safety_limits" in pending_kinds
                else "Fehlt. Als Vorschlag anlegen (propose_change, kind=safety_limits); freigeben muss ein Mensch."
            ),
        )
    )
    level = d["grow"].get("autonomy_level")
    items.append(
        _item(
            "autonomy_level",
            level not in (None, 0),
            "proposal",
            f"Aktuell Stufe {level}."
            + (
                " Vorschlag wartet auf Freigabe."
                if "autonomy_level" in pending_kinds
                else " Stufe 0 steuert nichts; eine höhere ist ein Vorschlag (propose_change)."
            ),
        )
    )
    agent_items = [i for i in items if i["who"] == "agent"]
    return {
        "grow_id": gid,
        "complete": all(i["ok"] for i in items),
        "agent_part_complete": all(i["ok"] for i in agent_items),
        "items": items,
        "next": [i["key"] for i in items if not i["ok"]],
        "pending_proposals": pending,
        "legend": {
            "agent": "der Agent erledigt es",
            "human": "ein Mensch (Hardware, Zuordnung)",
            "proposal": "der Agent schlägt vor, ein Mensch gibt frei",
        },
    }


async def propose_change(call: Call, args: dict[str, Any]) -> Any:
    """Legt einen Vorschlag für Sicherheitsgrenzen oder Autonomie-Level an (wirkt nichts)."""
    status, payload = await call(
        "POST",
        "/api/v1/agent-proposals",
        body={
            "grow_id": args.get("grow_id"),
            "kind": args.get("kind"),
            "payload": args.get("payload"),
            "reason": args.get("reason"),
        },
    )
    if status == 201:
        return {
            "proposed": True,
            "proposal": payload,
            "hinweis": "Der Vorschlag wirkt noch nichts. Ein Admin gibt ihn in der Oberfläche frei "
            "(Einstellungen → System → Vorschläge von Agenten).",
        }
    return {"proposed": False, "status": status, "detail": payload}


# ── Markdown-Ausgabe (ADR-0038: `format: "markdown"`) ─────────────────────────


def _num(value: Any, unit: str | None = None) -> str:
    if value is None:
        return "–"
    text = f"{value:g}" if isinstance(value, int | float) else str(value)
    return f"{text} {unit}".strip() if unit else text


def _cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def _quantities_table(monitoring: Any) -> list[str]:
    quantities = monitoring.get("quantities") if isinstance(monitoring, dict) else None
    if not isinstance(quantities, list) or not quantities:
        return ["_Keine Messgrößen mit Zielbereich._"]
    lines = ["| Größe | Wert | Zielbereich (min / Ziel / max) | Zustand |", "|---|---|---|---|"]
    for q in quantities:
        unit = q.get("unit")
        target = " / ".join(_num(q.get(k)) for k in ("target_min", "target", "target_max"))
        lines.append(
            f"| {_cell(q.get('label') or q.get('quantity'))} | {_cell(_num(q.get('value'), unit))} "
            f"| {_cell(target)} | {_cell(q.get('state'))} |"
        )
    return lines


def _section_error(value: Any) -> str | None:
    return (
        f"_Nicht verfügbar: {value.get('detail')} ({value.get('error')})_"
        if _failed(value)
        else None
    )


def render_grow_markdown(entry: dict[str, Any]) -> str:
    """Ein Grow als lesbarer Abschnitt. Fehlt etwas, steht es als Hinweis da, nicht als Lücke."""
    grow = entry.get("grow") or {}
    if _failed(grow):
        return f"## Grow\n\n{_section_error(grow)}"
    lines = [f"## {grow.get('name', grow.get('id'))} (Nr. {grow.get('number', '?')})"]
    mon = entry.get("monitoring")
    if _failed(mon) or not isinstance(mon, dict):
        lines += ["", _section_error(mon) or "_Keine Überwachungsdaten._"]
    else:
        phase = mon.get("phase") or {}
        light = mon.get("light") or {}
        lines += [
            "",
            f"**Ampel:** {mon.get('overall')} — {mon.get('summary')}",
            f"**Phase:** {phase.get('name') or '–'}"
            + (f", Tag {phase.get('day')}" if phase.get("day") else "")
            + (f" von {phase.get('planned_days')}" if phase.get("planned_days") else ""),
            f"**Licht:** {'an' if light.get('lights_on') else 'aus'} — {light.get('description', '')}",
            "",
            *_quantities_table(mon),
        ]
        if mon.get("out_of_range"):
            lines += [
                "",
                "**Außerhalb des Zielbereichs:** " + ", ".join(map(str, mon["out_of_range"])),
            ]
        if mon.get("without_sensor"):
            lines += ["", "**Ohne Sensor:** " + ", ".join(map(str, mon["without_sensor"]))]
    devices = entry.get("devices")
    lines += ["", "### Geräte"]
    if isinstance(devices, list) and devices:
        lines += ["| Gerät | Typ | Rolle | Zustand |", "|---|---|---|---|"]
        for d in devices:
            state = d.get("state")
            shown = (
                state
                if not isinstance(state, dict)
                else ", ".join(f"{k}={v}" for k, v in state.items())
            )
            on = "" if d.get("enabled", True) else " (abgeschaltet)"
            lines.append(
                f"| {_cell(d.get('name'))}{on} | {_cell(d.get('type'))} | {_cell(d.get('role') or '–')} | {_cell(shown)} |"
            )
    else:
        lines.append(_section_error(devices) or "_Keine Geräte._")
    alerts = entry.get("open_alerts")
    lines += ["", "### Offene Alarme"]
    if isinstance(alerts, list) and alerts:
        lines += [
            f"- **{a.get('severity')}** {a.get('message')} (seit {a.get('raised_at')})"
            for a in alerts
        ]
    else:
        lines.append(_section_error(alerts) or "_Keine._")
    stale = entry.get("stale_sensors")
    if isinstance(stale, list) and stale:
        lines += ["", f"### Sensoren ohne aktuelle Werte ({len(stale)})"]
        lines += [f"- {s.get('name') or s.get('id')}" for s in stale]
    return "\n".join(lines)


def render_status_markdown(payload: dict[str, Any]) -> str:
    entries = payload.get("grows") or []
    if not entries:
        return str(payload.get("hinweis") or "Keine Grows.")
    return "\n\n---\n\n".join(render_grow_markdown(e) for e in entries)


def render_report_markdown(payload: dict[str, Any]) -> str:
    parts = []
    for report in payload.get("reports") or []:
        text = render_grow_markdown(report)
        phases = report.get("phases")
        if isinstance(phases, list) and phases:
            text += "\n\n### Phasen und Zielbereiche\n"
            for p in phases:
                targets = p.get("targets") or {}
                shown = "; ".join(
                    f"{k}: {_num(v.get('min'))} / {_num(v.get('target'))} / {_num(v.get('max'))}"
                    for k, v in targets.items()
                    if isinstance(v, dict)
                )
                light = p.get("light_schedule") or {}
                text += f"- **{p.get('name')}**" + (
                    f" — {shown}" if shown else " — keine Zielbereiche"
                )
                text += (
                    f"; Licht {light.get('on')}–{light.get('off')}\n"
                    if light
                    else "; kein Lichtplan\n"
                )
        automations = report.get("automations")
        if isinstance(automations, list):
            text += f"\n### Automationen ({len(automations)})\n"
            text += "\n".join(
                f"- {a.get('name')} — {'aktiv' if a.get('enabled') else 'aus'}" for a in automations
            )
        safety = report.get("safety")
        if isinstance(safety, dict) and not _failed(safety):
            text += f"\n\n**Sicherheitsgrenzen:** {'gesetzt' if safety.get('configured') else 'NICHT gesetzt'}; Autonomie-Level {safety.get('autonomy_level')}."
        proposals = report.get("pending_proposals")
        if isinstance(proposals, list) and proposals:
            text += f"\n\n**Wartende Vorschläge von Agenten:** {len(proposals)}"
        text += f"\n\nPDF-Report: `{report.get('pdf')}`"
        parts.append(text)
    return "\n\n---\n\n".join(parts) if parts else "Keine Grows."


MARKDOWN = {"grow_status": render_status_markdown, "grow_report": render_report_markdown}
