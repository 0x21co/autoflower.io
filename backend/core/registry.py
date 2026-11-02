"""Sammelimport aller ORM-Modelle.

Alembic und `Base.metadata` brauchen einen Ort, an dem jedes Modell sicher importiert
ist. Wer ein neues Modell anlegt, ergänzt es hier — sonst fehlt es in der Migration.
"""

from __future__ import annotations

from ai import acknowledgement as acknowledgement_models
from ai import digital_twin as digital_twin_models
from ai import forecasts as forecast_models
from ai import insights as insight_models
from ai import recommendations as recommendation_models
from alerts import models as notification_models
from auth import models as auth_models
from automation import models as automation_models
from core.database import Base
from devices import ac_infinity_account as ac_infinity_account_models
from devices import models as device_models
from grow import models as grow_models
from media import models as media_models
from observations import models as observation_models
from sensors import models as sensor_models

__all__ = [
    "Base",
    "ac_infinity_account_models",
    "acknowledgement_models",
    "auth_models",
    "automation_models",
    "device_models",
    "digital_twin_models",
    "forecast_models",
    "grow_models",
    "insight_models",
    "media_models",
    "notification_models",
    "observation_models",
    "recommendation_models",
    "sensor_models",
]
