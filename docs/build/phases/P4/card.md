# Phase P4 — `astrology-kundli` Service

## Scope
- Complete `services/astrology-kundli/` (`:8005`, `db_astrology`): bundled `indian_gazetteer.json` + `ephe/*.se1`, Alembic migrations, `ProkeralaEngine` (15s timeout + `FakeProkeralaEngine`) & `SwissEphEngine` (`pyswisseph` Lahiri/Mean Node), normalized birth-fingerprint dedup to permanent `knd_*` snapshots (zero PII), D1/D9/Vimshottari Dasha/24 Yogas & Doshas, 30m Jupiter/Saturn & 48m top-2 marriage timing windows, `Pillow` `1080×1350` parchment North Indian PNG renderer + bundled Devanagari/Latin fonts, `MediaStorageClient` upload (`chart_images`, No Expiry), `00:05 IST` daily transit cache worker, `/v1/admin/*`, `Dockerfile` & Docker Compose wiring.

## Out of Scope
- User PII/profiles, astrological prose/remedies, Kundli Milan, Panchang/Rashifal, worldwide geocoding.

## Tasks (in order)
1. **2.1a** — Schema, Bundled Gazetteer, Prokerala + SwissEph Engines & Dedup
2. **2.1b** — D1/D9, Vimshottari Dasha, 24 Yogas/Doshas & Parity Validation
3. **2.2** — Transits, Pillow Chart Renderer, Admin & Daily Worker

## Contracts Used & Produced
- **Used:** `libs/shared/` (`P0`), `media-storage.yaml` (`P1`).
- **Produced:** `docs/tech/contracts/api/astrology-kundli.yaml` (`/v1/locations/resolve`, `/v1/kundlis`, `/v1/kundlis/{id}`, `/v1/kundlis/{id}/transits`, `/v1/kundlis/{id}/chart-image`, `/v1/admin/*`).

## Test Strategy
- **Unit:** Gazetteer disambiguation/India bounds, fingerprint dedup, `pyswisseph` parity (`≤0.01°` lon, `≤1 day` Dasha), 24 Yogas/Doshas, marriage window scoring, `quota_fallback_on_cap` (`D-024`), PNG dimensions (`1080×1350`) (`AT-ASTRO-01`–`AT-ASTRO-11`).
- **Contract:** Typed `KundliData` / `TransitsData` schemas and 9-status vocabulary against `astrology-kundli.yaml`.
- **Integration:** Real Postgres (`db_astrology`) + real `media-storage` (`P1`) chart-image upload & reuse verification.
- **Human:** Visual inspection of rendered `1080×1350` parchment North Indian chart PNG (Devanagari/Latin legibility).

## Integration Points with Earlier Phases
- Integrates with `P1` (`media-storage`) for storing and linking `chart_media_id` (`Chart Images`, No Expiry).

## Done Criteria
- `2.1a`, `2.1b`, `2.2` committed and `done`.
- `AT-ASTRO-01` through `AT-ASTRO-11` passing; zero PII in `db_astrology`; `astrology-kundli` container healthy in Docker Compose.
