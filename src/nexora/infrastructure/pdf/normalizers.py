"""Normalizadores deterministicos para horas, fechas, docentes, aulas y grupos Academusoft."""

from __future__ import annotations

import re
import unicodedata
from datetime import date

from nexora.domain.enums.domain_enums import GroupCategory, LocationZone
from nexora.domain.value_objects.group_classification import GroupClassification
from nexora.domain.value_objects.time_range import ClassTimeRange

TIME_RANGE_RE = re.compile(r"^(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})$")
DATE_DMY_RE = re.compile(r"^(\d{2})-(\d{2})-(\d{4})$")
PERIOD_RE = re.compile(r"^\s*(\d)\s*[-/]\s*(\d{4})\s*$")
PERIOD_REV_RE = re.compile(r"^\s*(\d{4})\s*[-/]\s*(\d)\s*$")
GROUP_PREFIX_RE = re.compile(r"^Grupo\s*:\s*", re.IGNORECASE)
GROUP_NUM_LABEL_RE = re.compile(r"^0*(\d{1,3})\s*(?:[-–—.]\s*|\s+)?(.*)$")

_ADMIN_KEYWORDS = ("CAMBIAR", "CAMBIARSE", "NO MATRICULAR", "CANCELAD", "ANULAD")
_REGIONAL_KEYWORDS = (
    "PLATO",
    "BANCO",
    "COPEY",
    "MAGDALENA",
    "AGUACHICA",
    "CHIRIGUANA",
    "BOSCONIA",
    "CURUMANI",
    "PAILITAS",
    "CODAZZI",
    "BECERRIL",
    "LA JAGUA",
    "ASTREA",
    "TAMALAMEQUE",
    "PELAYA",
    "PAZ",
)
_VIRTUAL_KEYWORDS = ("VIRTUAL", "REMOT", "VIDEOCONF", "VIRTUALTECA", "ONLINE")
_BELLAS_ARTES_KEYWORDS = (
    "BELLAS ARTES",
    "LIC.ARTES",
    "LIC ARTES",
    "TEATRO",
    "DANZA",
    "MUSICA",
    "DIBUJO",
    "CERAMICA",
    "PINTURA",
    "CORO",
    "BANDA",
    "GUITARRA",
    "PIANO",
    "ACORDEON",
    "CANTO",
    "FOLCLOR",
    "FOTOGRAFIA",
    "ESCULTURA",
    "ORALIDAD",
    "CUENTERIA",
    "MANUALIDAD",
    "ARTESANIA",
    "TUNA",
    "ORQUESTA",
    "VALLENATO",
    "PERCUSION",
    "VIENTO",
    "CUERDA",
)
_VALLENATA_KEYWORDS = ("VALLENATA", "VALLENA")
_SPORT_KEYWORDS = (
    "FUTBOL",
    "MICROFUTBOL",
    "FUTSALA",
    "FUTSAL",
    "VOLEIBOL",
    "BALONCESTO",
    "BASQUET",
    "RUGBY",
    "ATLETISMO",
    "NATACION",
    "PISCINA",
    "KARATE",
    "TAEKWONDO",
    "AJEDREZ",
    "TENIS",
    "SOFTBOL",
    "BEISBOL",
    "ULTIMATE",
    "PORRISMO",
    "PESAS",
    "LEVANTAMIENTO",
    "JUDO",
    "LUCHA",
    "BOXEO",
    "CICLISMO",
    "PATINAJE",
    "GIMNASIA",
    "GIMNASIO",
    "COLISEO",
    "CANCHA",
    "DEPORT",
    "AEROBIC",
    "RUMBA",
    "YOGA",
    "PING PONG",
    "HALTEROFILIA",
    "BALONMANO",
)
_GENERIC_LABELS = frozenset(
    {
        "",
        "CAMPUS",
        "PRIMER SEMESTRE",
        "PRESENCIAL",
        "SABANAS",
        "ING SISTEMAS",
        "ING.SISTEMAS",
        "INGENIERIA DE SISTEMAS",
        "NREF",
    }
)


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def normalize_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def normalize_teacher_name(name: str) -> str:
    """Elimina puntos sueltos y espacios duplicados preservando acentos/Ñ."""
    cleaned = re.sub(r"\s*\.\s*$", "", name.strip())
    cleaned = re.sub(r"\s+\.\s+", " ", cleaned)
    return normalize_whitespace(cleaned).upper()


def parse_period_code(raw: str) -> tuple[str, int, int]:
    """Convierte '1 - 2027' o '2027-1' a ('2027-1', 2027, 1)."""
    text = normalize_whitespace(raw)
    m = PERIOD_RE.match(text)
    if m:
        sem, year = int(m.group(1)), int(m.group(2))
        return f"{year}-{sem}", year, sem
    m2 = PERIOD_REV_RE.match(text)
    if m2:
        year, sem = int(m2.group(1)), int(m2.group(2))
        return f"{year}-{sem}", year, sem
    # Busqueda parcial dentro de una cadena mayor
    m3 = re.search(r"\b([12])\s*[-/]\s*(20\d{2})\b", text)
    if m3:
        sem, year = int(m3.group(1)), int(m3.group(2))
        return f"{year}-{sem}", year, sem
    m4 = re.search(r"\b(20\d{2})\s*[-/]\s*([12])\b", text)
    if m4:
        year, sem = int(m4.group(1)), int(m4.group(2))
        return f"{year}-{sem}", year, sem
    return text or "DESCONOCIDO", 0, 0


def parse_academusoft_date(raw: str) -> date | None:
    """Parsea fecha DD-MM-YYYY."""
    m = DATE_DMY_RE.match(raw.strip())
    if not m:
        return None
    day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_time_range(raw: str) -> ClassTimeRange | None:
    """Normaliza franjas Academusoft: :59 -> +1 min (:00), preservando finales atipicos como :39."""
    text = normalize_whitespace(raw)
    m = TIME_RANGE_RE.match(text)
    if not m:
        return None
    sh, sm, eh, em = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
    start_min = sh * 60 + sm
    end_min = eh * 60 + em
    is_atypical = False

    if em == 59:
        end_min += 1
    elif em != 0:
        # Ej. 18:00 - 19:39 en UPC23 G07 (2026-2): respetar minuto exacto y advertir
        is_atypical = True

    if not (0 <= start_min < end_min <= 1440):
        return None

    return ClassTimeRange(
        start_min=start_min,
        end_min=end_min,
        raw_text=text,
        is_atypical_end=is_atypical,
    )


def normalize_location(raw: str) -> tuple[str, LocationZone, bool]:
    """Normaliza aulas/escenarios, unifica alias conocidos y clasifica zona/sede."""
    text = normalize_whitespace(raw)
    upper = strip_accents(text).upper()
    upper = re.sub(r"\s*-\s*", "-", upper)
    upper = re.sub(r"\.+$", "", upper).strip()

    if not upper or upper == "NREF":
        return "NREF", LocationZone.SIN_RECURSO, True

    # Alias conocidos de la auditoria de los 4 PDF reales
    canonical = upper
    canonical = re.sub(r"\bBLOQ\b", "BLQ", canonical)
    canonical = re.sub(r"\bBLQ\s+([A-Z])\b", r"BLQ-\1", canonical)
    canonical = re.sub(r"^(\d{3})([A-Z])-CAMPUS$", r"\1-BLQ-\2-CAMPUS", canonical)
    canonical = re.sub(r"\bINFORMATI\b", "INFORMATICA", canonical)
    canonical = re.sub(r"^P\.?\s*LA\s+VALLENATA$", "PARQUE LA VALLENATA", canonical)
    canonical = re.sub(r"\s+", " ", canonical).strip()

    if any(kw in canonical for kw in _VALLENATA_KEYWORDS):
        return canonical, LocationZone.PARQUE_LA_VALLENATA, False
    if any(kw in canonical for kw in _BELLAS_ARTES_KEYWORDS):
        return canonical, LocationZone.BELLAS_ARTES, False
    if any(kw in canonical for kw in _VIRTUAL_KEYWORDS):
        return canonical, LocationZone.VIRTUAL, False
    if any(kw in canonical for kw in _SPORT_KEYWORDS):
        return canonical, LocationZone.DEPORTIVO_INTERNO, False

    return canonical, LocationZone.CAMPUS_PRINCIPAL, False


def _detect_discipline(label_upper: str, location_canonical: str, subject_code: str) -> str | None:
    """Detecta nombre de deporte (UPC08) o disciplina cultural/artistica (UPC09)."""
    code = subject_code.upper()
    if code == "UPC08":
        for kw in _SPORT_KEYWORDS:
            if kw in label_upper:
                return label_upper
        if label_upper not in _GENERIC_LABELS and not any(
            k in label_upper for k in (*_REGIONAL_KEYWORDS, *_ADMIN_KEYWORDS, "CAMPUS")
        ):
            return label_upper
        if any(kw in location_canonical for kw in _SPORT_KEYWORDS):
            return location_canonical
    elif code == "UPC09":
        for kw in _BELLAS_ARTES_KEYWORDS:
            if kw in label_upper:
                return label_upper
        if label_upper not in _GENERIC_LABELS and not any(
            k in label_upper for k in (*_REGIONAL_KEYWORDS, *_ADMIN_KEYWORDS, "CAMPUS")
        ):
            return label_upper
        if location_canonical != "NREF" and location_canonical not in _GENERIC_LABELS:
            return location_canonical
    return None


def classify_group(
    raw_group_header: str,
    *,
    subject_code: str = "",
    location_zone: LocationZone = LocationZone.CAMPUS_PRINCIPAL,
    location_canonical: str = "",
) -> GroupClassification:
    """Extrae identidad canonica (numero + etiqueta normalizada) y categoria del grupo."""
    cleaned = GROUP_PREFIX_RE.sub("", normalize_whitespace(raw_group_header)).strip()
    upper = strip_accents(cleaned).upper()

    m = GROUP_NUM_LABEL_RE.match(upper)
    if m:
        num_int = int(m.group(1))
        numero = f"{num_int:02d}"
        etiqueta_raw = m.group(2).strip(" -–—.")
    else:
        numero = "00"
        etiqueta_raw = upper

    etiqueta = re.sub(r"\s*-\s*", "-", normalize_whitespace(etiqueta_raw))
    codigo_canonico = f"{numero}-{etiqueta}" if etiqueta else numero

    combined = f"{etiqueta} {location_canonical}".upper()

    if any(kw in upper for kw in _ADMIN_KEYWORDS):
        category = GroupCategory.ADMINISTRATIVO
    elif any(kw in upper for kw in _REGIONAL_KEYWORDS):
        category = GroupCategory.REGIONAL
    elif any(kw in upper for kw in _VIRTUAL_KEYWORDS) or location_zone == LocationZone.VIRTUAL:
        category = GroupCategory.VIRTUAL_REMOTO
    elif (
        location_zone == LocationZone.BELLAS_ARTES
        or any(kw in combined for kw in _BELLAS_ARTES_KEYWORDS)
    ):
        category = GroupCategory.BELLAS_ARTES
    elif (
        location_zone in (LocationZone.DEPORTIVO_INTERNO, LocationZone.PARQUE_LA_VALLENATA)
        or any(kw in upper for kw in _SPORT_KEYWORDS)
        or (subject_code.upper() == "UPC08" and etiqueta not in _GENERIC_LABELS)
    ):
        category = GroupCategory.DEPORTIVO
    else:
        category = GroupCategory.CAMPUS

    disciplina = _detect_discipline(etiqueta, location_canonical, subject_code)
    return GroupClassification(
        raw_label=cleaned,
        numero_grupo=numero,
        etiqueta_sede=etiqueta,
        codigo_canonico=codigo_canonico,
        categoria=category,
        disciplina_detectada=disciplina,
    )
