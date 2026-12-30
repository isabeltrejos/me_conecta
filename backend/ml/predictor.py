from dataclasses import dataclass

from domain.enums import OrderType
from domain.rules import estimate_duration_fallback, parse_hints


@dataclass(frozen=True)
class DurationPrediction:
    estimated_duration_min: int
    p80_duration_min: int
    model_used: str  # "rules_fallback" | "lightgbm"


class DurationPredictor:
    """
    Predictor de duración de órdenes.
    En Fases 1-2 usa el fallback determinístico por tipo/complejidad;
    en Fase 3 carga el artefacto LightGBM serializado con joblib.
    """

    def __init__(self, model_path: str | None = None) -> None:
        self.model_path = model_path
        self._model = None

    def predict(
        self,
        order_type: OrderType,
        requires_heights: bool = False,
        requires_van: bool = False,
        routers_needed: int = 1,
        observations: str | None = None,
        address_hint: str | None = None,
        tech_speed_factor: float = 1.0,
    ) -> DurationPrediction:
        hints = parse_hints(observations, address_hint)
        effective_heights = requires_heights or hints.suggests_heights
        # estimate_duration_fallback ya suma +15 min por requires_heights;
        # sumamos solo el riesgo extra no cubierto por alturas (ej. "sin ducto").
        extra_non_height_min = max(
            0, hints.extra_risk_minutes - (15 if hints.suggests_heights else 0)
        )
        base_min = estimate_duration_fallback(
            order_type=order_type,
            requires_heights=effective_heights,
            requires_van=requires_van,
            routers_needed=routers_needed,
            extra_hint_minutes=extra_non_height_min,
        )
        adjusted = max(20, int(round(base_min * tech_speed_factor)))
        p80 = int(round(adjusted * 1.15))
        return DurationPrediction(
            estimated_duration_min=adjusted,
            p80_duration_min=p80,
            model_used="rules_fallback",
        )
