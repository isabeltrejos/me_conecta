import re
from dataclasses import dataclass
from rapidfuzz import fuzz

from domain.enums import OrderType, Priority, PropertyType

HEIGHT_KEYWORDS = [
    "poste",
    "techo",
    "terraza",
    "fachada",
    "azotea",
    "escalera larga",
    "trabajo en alturas",
    "sin ducto",
    "3er piso",
    "tercer piso",
    "4to piso",
    "cuarto piso",
    "5to piso",
    "quinto piso",
]

VAN_KEYWORDS = [
    "escalera telescópica",
    "escalera pesada",
    "fibra pesada",
    "varios racks",
    "equipo grande",
    "local comercial",
    "bodega",
]

FLOOR_REGEX = re.compile(r"\b([3-9]|1\d)\s*(?:er|to|mo|vo|no|°|º)?\s*piso\b", re.IGNORECASE)


@dataclass(frozen=True)
class HintExtractionResult:
    suggests_heights: bool
    suggests_van: bool
    matched_hints: list[str]
    extra_risk_minutes: int


def parse_hints(observations: str | None, address_hint: str | None = None) -> HintExtractionResult:
    """Extractor determinístico (re + RapidFuzz) de pistas operativas sin usar LLM."""
    text = f"{observations or ''} {address_hint or ''}".strip().lower()
    if not text:
        return HintExtractionResult(
            suggests_heights=False,
            suggests_van=False,
            matched_hints=[],
            extra_risk_minutes=0,
        )

    matched: list[str] = []
    suggests_heights = False
    suggests_van = False

    if FLOOR_REGEX.search(text):
        suggests_heights = True
        matched.append("piso_alto")

    tokens = re.findall(r"[a-z0-9áéíóúñ]+", text)
    ngrams = tokens + [f"{tokens[i]} {tokens[i+1]}" for i in range(len(tokens) - 1)]

    for kw in HEIGHT_KEYWORDS:
        if kw in text or any(fuzz.ratio(kw, ng) >= 88 for ng in ngrams):
            suggests_heights = True
            if kw not in matched:
                matched.append(kw)

    for kw in VAN_KEYWORDS:
        if kw in text or any(fuzz.ratio(kw, ng) >= 88 for ng in ngrams):
            suggests_van = True
            if kw not in matched:
                matched.append(kw)

    extra_minutes = 0
    if suggests_heights:
        extra_minutes += 15
    if "sin ducto" in matched:
        extra_minutes += 10

    return HintExtractionResult(
        suggests_heights=suggests_heights,
        suggests_van=suggests_van,
        matched_hints=matched,
        extra_risk_minutes=extra_minutes,
    )


def resolve_default_priority(
    order_type: OrderType,
    property_type: PropertyType | None,
    requested_priority: Priority | None = None,
) -> Priority:
    """Aplica la regla del portal: Instalación -> Local/Pyme asigna vip_pyme por defecto."""
    if requested_priority is not None:
        return requested_priority
    if order_type == OrderType.INSTALLATION and property_type == PropertyType.LOCAL_PYME:
        return Priority.VIP_PYME
    return Priority.STANDARD


def estimate_duration_fallback(
    order_type: OrderType,
    requires_heights: bool = False,
    requires_van: bool = False,
    routers_needed: int = 1,
    extra_hint_minutes: int = 0,
) -> int:
    """Reglas base de duración cuando el modelo ML aún no está entrenado."""
    base_map = {
        OrderType.SUPPORT: 40,
        OrderType.INSTALLATION: 75,
        OrderType.RELOCATION: 60,
    }
    minutes = base_map[order_type]
    if requires_heights:
        minutes += 15
    if requires_van:
        minutes += 10
    if routers_needed > 1:
        minutes += (routers_needed - 1) * 10
    minutes += extra_hint_minutes
    return minutes
