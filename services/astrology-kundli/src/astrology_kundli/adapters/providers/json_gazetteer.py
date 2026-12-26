"""In-memory bundled Indian gazetteer adapter (zero external HTTP calls)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

from astrology_kundli.domain.entities import LocationCandidate, LocationResolution
from astrology_kundli.domain.errors import BoundaryReviewError, InvalidInputError

_PUNCT_RE = re.compile(r"[^\w\s]+")
_SPACE_RE = re.compile(r"\s+")

_STATE_ABBREVIATIONS: dict[str, str] = {
    "ap": "andhra pradesh",
    "ar": "arunachal pradesh",
    "as": "assam",
    "br": "bihar",
    "cg": "chhattisgarh",
    "ga": "goa",
    "gj": "gujarat",
    "hr": "haryana",
    "hp": "himachal pradesh",
    "jh": "jharkhand",
    "jk": "jammu and kashmir",
    "ka": "karnataka",
    "kl": "kerala",
    "mp": "madhya pradesh",
    "mh": "maharashtra",
    "mn": "manipur",
    "ml": "meghalaya",
    "mz": "mizoram",
    "nl": "nagaland",
    "od": "odisha",
    "or": "odisha",
    "orissa": "odisha",
    "pb": "punjab",
    "rj": "rajasthan",
    "sk": "sikkim",
    "tn": "tamil nadu",
    "ts": "telangana",
    "tr": "tripura",
    "uk": "uttarakhand",
    "uttaranchal": "uttarakhand",
    "up": "uttar pradesh",
    "wb": "west bengal",
}

# Indian states/UTs that are NOT city-states
# (Delhi, Chandigarh, Puducherry are cities too)
_STATE_ONLY_NAMES: frozenset[str] = frozenset(
    {
        "andhra pradesh",
        "arunachal pradesh",
        "assam",
        "bihar",
        "chhattisgarh",
        "goa",
        "gujarat",
        "haryana",
        "himachal pradesh",
        "jammu and kashmir",
        "jharkhand",
        "karnataka",
        "kerala",
        "ladakh",
        "lakshadweep",
        "madhya pradesh",
        "maharashtra",
        "manipur",
        "meghalaya",
        "mizoram",
        "nagaland",
        "odisha",
        "orissa",
        "punjab",
        "rajasthan",
        "sikkim",
        "tamil nadu",
        "telangana",
        "tripura",
        "uttar pradesh",
        "uttarakhand",
        "west bengal",
        "andaman and nicobar islands",
        "dadra and nagar haveli",
        "daman and diu",
    }
    | set(_STATE_ABBREVIATIONS.keys())
)

FUZZY_MIN_SIMILARITY = 0.82
MAX_CANDIDATES = 5


def _normalize(text: str) -> str:
    cleaned = _PUNCT_RE.sub(" ", text.lower())
    return _SPACE_RE.sub(" ", cleaned).strip()


def _normalize_state(state_hint: str) -> str:
    norm = _normalize(state_hint)
    return _STATE_ABBREVIATIONS.get(norm, norm)


@dataclass(frozen=True)
class _GazetteerEntry:
    candidate: LocationCandidate
    population: int
    norm_city: str
    norm_state: str
    norm_names: tuple[str, ...]


class JsonGazetteer:
    """In-memory Indian city/district gazetteer loaded from bundled JSON."""

    def __init__(self, gazetteer_path: Path | str) -> None:
        path = Path(gazetteer_path)
        raw_items = json.loads(path.read_text(encoding="utf-8"))
        entries: list[_GazetteerEntry] = []
        for item in raw_items:
            candidate = LocationCandidate(
                city=str(item["city"]),
                district=str(item["district"]),
                state=str(item["state"]),
                latitude=float(item["latitude"]),
                longitude=float(item["longitude"]),
                timezone="Asia/Kolkata",
            )
            norm_city = _normalize(candidate.city)
            norm_aliases = tuple(
                _normalize(str(alias)) for alias in item.get("aliases", [])
            )
            norm_names = tuple(dict.fromkeys((norm_city, *norm_aliases)))
            entries.append(
                _GazetteerEntry(
                    candidate=candidate,
                    population=int(item.get("population", 0)),
                    norm_city=norm_city,
                    norm_state=_normalize(candidate.state),
                    norm_names=norm_names,
                )
            )
        self._entries: tuple[_GazetteerEntry, ...] = tuple(entries)

    def resolve(
        self,
        query: str,
        state_hint: str | None = None,
    ) -> LocationResolution:
        norm_query = _normalize(query)
        if not norm_query:
            raise InvalidInputError(
                "Location query must not be blank",
                code="blank_query",
            )

        if norm_query in _STATE_ONLY_NAMES:
            raise BoundaryReviewError(
                f"'{query.strip()}' is an Indian state/UT; "
                "please provide a city or town",
                code="state_only",
            )

        pool = self._entries
        if state_hint is not None and state_hint.strip():
            norm_hint = _normalize_state(state_hint)
            filtered = tuple(e for e in pool if e.norm_state == norm_hint)
            if filtered:
                pool = filtered

        exact_matches = [e for e in pool if norm_query in e.norm_names]
        if len(exact_matches) == 1:
            resolved = exact_matches[0].candidate
            return LocationResolution(
                match_type="exact",
                resolved=resolved,
                candidates=[resolved],
            )
        if len(exact_matches) > 1:
            ranked = sorted(
                exact_matches,
                key=lambda e: (e.population, e.candidate.city == e.candidate.district),
                reverse=True,
            )[:MAX_CANDIDATES]
            return LocationResolution(
                match_type="ambiguous",
                resolved=None,
                candidates=[e.candidate for e in ranked],
            )

        # Bounded fuzzy match (similarity >= 0.82)
        fuzzy_scored: list[tuple[float, int, _GazetteerEntry]] = []
        for entry in pool:
            best_ratio = max(
                SequenceMatcher(None, norm_query, name).ratio()
                for name in entry.norm_names
            )
            if best_ratio >= FUZZY_MIN_SIMILARITY:
                fuzzy_scored.append((best_ratio, entry.population, entry))

        if fuzzy_scored:
            fuzzy_scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
            top = [item[2].candidate for item in fuzzy_scored[:MAX_CANDIDATES]]
            return LocationResolution(
                match_type="ambiguous",
                resolved=None,
                candidates=top,
            )

        raise BoundaryReviewError(
            f"Location '{query.strip()}' was not found in the bundled India gazetteer",
            code="not_found_in_india_gazetteer",
        )
