"""Zusammenbau der API v1.

Die Endpunktgruppen aus Spec §44 werden hier eingehängt, sobald das jeweilige
Arbeitspaket sie liefert. Was fehlt, ist unten als Kommentar mit WP-Nummer vermerkt —
so ist der Umfang jederzeit ablesbar.
"""

from __future__ import annotations

from fastapi import APIRouter

from api.v1 import (
    ac_infinity,
    acknowledgements,
    agent_proposals,
    ai_mode,
    alerts,
    audit,
    auth,
    automation_wizard,
    automations,
    backup,
    betriebsart,
    cameras,
    costs,
    devices,
    digital_twin,
    edge_cameras,
    events,
    export,
    firmware,
    forecasts,
    grows,
    health,
    images,
    ingest,
    measurements,
    metrics,
    monitoring,
    nodes,
    notifications,
    phase_templates,
    plugins,
    profiles,
    provisioning,
    realtime,
    recommendations,
    safety,
    sensors,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(grows.router)
api_router.include_router(ai_mode.router)
api_router.include_router(agent_proposals.router)
api_router.include_router(monitoring.router)
api_router.include_router(phase_templates.router)
api_router.include_router(profiles.router)
api_router.include_router(provisioning.router)
api_router.include_router(events.router)
api_router.include_router(sensors.router)
api_router.include_router(nodes.router)
api_router.include_router(firmware.router)
api_router.include_router(devices.router)
api_router.include_router(ac_infinity.router)
api_router.include_router(digital_twin.router)
api_router.include_router(betriebsart.router)
api_router.include_router(backup.router)
api_router.include_router(cameras.router)
api_router.include_router(edge_cameras.router)
api_router.include_router(images.router)
api_router.include_router(acknowledgements.router)
api_router.include_router(recommendations.router)
api_router.include_router(forecasts.router)
api_router.include_router(costs.router)
api_router.include_router(export.router)
api_router.include_router(measurements.router)
api_router.include_router(ingest.router)
api_router.include_router(metrics.router)
api_router.include_router(automations.router)
api_router.include_router(automation_wizard.router)
api_router.include_router(safety.router)
api_router.include_router(audit.router)
api_router.include_router(alerts.router)
api_router.include_router(notifications.router)
api_router.include_router(plugins.router)
api_router.include_router(realtime.router)

# Spec §44 ist vollstaendig eingehaengt. Hier stand bis WP-063a eine Liste "noch offen"
# mit /devices und /recommendations — beide gibt es laengst (12 bzw. 7 Endpunkte). Eine
# Liste offener Punkte, die niemand nachzieht, ist schlimmer als keine: sie liest sich wie
# ein Befund und ist eine Behauptung.
