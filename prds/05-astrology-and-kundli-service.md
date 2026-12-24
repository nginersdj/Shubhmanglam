# Product Requirements Document (PRD): Astrology & Kundli Service

**Version:** 1.0  
**Status:** Finalized (v1 Self-Sufficient — Greenfield v1; Standalone Without Admin Service; Sync REST APIs with Controller / Caller / Worker Layering)  
**Scope:** Core Birth-Chart Data (`Kundli ID`), Bundled Indian Birthplace Gazetteer (Zero External API Calls), Divisional Navamsa (D9), Vimshottari Dasha, All 24 Classical Yogas & Doshas, Modular Transits & Timing Windows, Built-In Automatic Backup Standard, and Branded Chart Image Visual Specification — User-Agnostic & Provider-Agnostic

---

## 1. Overview & Vision

The **Astrology & Kundli Service** is the single authoritative source of **accurate Vedic astrological chart details and Kundli chart visuals** for the application. Its primary job in v1 is to supply the **Conversation & Pandit Brain Service** with reliable, consistent chart facts so Pandit ji can ask grounded listening questions and deliver accurate free and paid consultations.

Four guiding principles define this service:
- **100% Provider-Agnostic Interface:** Calling services (**Conversation & Pandit Brain Service** in v1, and future services post-v1) invoke sync REST APIs (with strict internal **Controller / Caller / Worker** separation) and never know where chart data comes from. In v1, the service uses **Prokerala** as its primary external data provider—fetching **only the minimal essential planetary positions** needed to assemble an accurate chart so external API costs stay low—backed by an **independent built-in Vedic calculation backup** if the primary provider is unavailable. Any external provider can be swapped or added later with zero impact on calling services.
- **Standalone & Future-Admin Ready:** Operates cleanly without an Admin service using safe defaults and a pluggable alert sink, while exposing admin-ready configuration and usage endpoints.
- **100% User-Agnostic & `Kundli ID`-Driven:** This service knows **nothing about the user** (no user identity, phone number, account, or relationship history). Every unique set of birth details is saved once under an opaque **`Kundli ID`**, which the calling service stores as its reference. Repeat lookups—whether by the same birth inputs or by `Kundli ID`—return the exact same saved chart without making another external API call.
- **Modular & Isolated by Design:** Core birth-chart details, modular timing/transit enrichments, and chart image generation are cleanly separated so a failure or future change in one capability never disrupts the others. Adding future capabilities (such as Compatibility Matching, Panchang, Muhurat, or additional divisional charts) requires no changes to existing callers.
- **Zero External Image-API Cost:** Birth-chart visuals are never fetched from Prokerala or any external chart-rendering vendor. The service generates the branded North Indian Kundli image directly from the saved chart details according to the visual specification in §4.5, stores it once in the **Media & Storage Service**, and returns its **`Media ID`** for tracking and reuse.

---

## 2. Scope & Capabilities

| Capability | v1 Status | What Is Expected |
| :--- | :--- | :--- |
| **Bundled Indian Birthplace Gazetteer** | **Included (v1)** | Resolves Indian city/district names, spelling variations, and ambiguous cities to verified latitude/longitude (`Asia/Kolkata`) using a bundled local dataset with **zero external geocoding API calls**. |
| **Core Birth Chart (D1) & Planetary Positions** | **Included (v1)** | Fetches essential planetary positions from **Prokerala** (primary) for a confirmed birth date, time, and verified Indian location; delivers Ascendant (Lagna), all 9 grahas (sign, degree, whole-sign house, Nakshatra, retrograde/stationary flags), classical dignities, Vedic aspects, combustion, and Darakaraka. |
| **Deduplicated Storage & `Kundli ID`** | **Included (v1)** | Saves all fetched/assembled chart details once per unique birth input and issues a permanent opaque **`Kundli ID`**. Repeat calls with identical birth inputs—or direct lookups by `Kundli ID`—reuse the saved chart with zero additional external API calls. |
| **Navamsa (D9) Divisional Chart** | **Included (v1)** | Computes Navamsa (D9) Ascendant, 7th house, planetary sign placements, and Vargottama indicators from planetary positions to support marriage and life readings. |
| **Vimshottari Dasha Periods** | **Included (v1)** | Computes birth Dasha balance, currently active **Mahadasha + Antardasha**, and the next 8 upcoming Antardasha transitions for any requested reference date. |
| **24 Classical Yogas & Doshas** | **Included (v1)** | Evaluates all 24 defined classical Yogas and Doshas (fully specified in §4.3), including Mangal Dosha with cancellation & severity rules, Kaal Sarp, Sade Sati, Shani Dhaiya, and Vargottama checks. |
| **Transits (Gochar) & Timing Windows** | **Included (v1 — Modular)** | Provides current slow-planet transits (Jupiter, Saturn, Rahu, Ketu—shared and cached daily across all requests), upcoming 30-month Jupiter & Saturn transit windows, and 48-month marriage timing windows—strictly isolated so transit issues never block core chart retrieval. |
| **Branded Birth-Chart Image (`Media ID`)** | **Included (v1)** | Renders the branded **North Indian parchment-style Kundli chart image** directly from saved chart details (no external chart-image API), includes an approximate-time caution note when applicable (fully specified in §4.5), stores it in **Media & Storage Service**, and returns the **`Media ID`** to the caller for tracking and reuse. |
| **Approximate Birth Time & Accuracy Guards** | **Included (v1)** | Accepts an exact vs. approximate birth-time flag, propagates approximate-time warnings across chart outputs and chart images, and flags boundary/location edge cases (e.g., invalid coordinates, future dates, or planets sitting right on a sign/Lagna boundary) for clean review. |
| **Built-In Automatic Backup Calculation** | **Included (v1)** | Automatically falls back to a built-in Vedic calculation engine adhering to the exact astronomical & Vedic standards defined in §4.2–§4.3 if Prokerala fails, times out, reaches its configured quota/budget, or is switched off by Admin—completely invisible to callers. |
| **Admin Controls, Cost Optimization & Limits** | **Included (v1)** | Admin controls for active primary/backup provider switching, daily/monthly external API call and spend caps, alert thresholds, service pause switch, and usage/fallback monitoring. |
| **Compatibility Matching (Kundli Milan / 36-Guna)** | **Future Scope (Extensible)** | Excluded from v1; service interface and storage model are designed so two-chart Ashtakoot / Mangal Dosha compatibility matching can be added later without disturbing v1 capabilities. |
| **Panchang & Muhurat Lookups** | **Future Scope (Extensible)** | Excluded from v1; designed so Panchang/Muhurat lookups can plug in cleanly later if centralized here (ownership to be finalized with Daily Content & Panchang Service). |
| **Daily Rashifal, Vrat & Moonrise** | **Out of Scope (Post-v1)** | Deferred to a future Daily Content & Panchang service. |
| **Additional Divisional Charts & Dasha Depth** | **Future Scope (Extensible)** | Additional divisional charts (e.g., D10 Career, D7 Children), Pratyantardasha (3rd Dasha level), and South/East Indian chart image styles are deferred to future versions. |
| **Worldwide Locations & Configurable Ayanamsa** | **Future Scope (Extensible)** | v1 uses India geographic scope (`Asia/Kolkata`) and Lahiri ayanamsa; international timezones/coordinates and selectable ayanamsas (Raman, KP, etc.) are deferred to future versions. |
| **Birth-Detail Confirmation Cards** | **Out of Scope** | Belongs exclusively to **Conversation & Pandit Brain Service**. |
| **Astrological Prose, Lal Kitab Text & Remedies** | **Out of Scope** | Belongs to **Conversation & Pandit Brain Service** (with post-v1 **Scripture & Knowledge Service** plug-in). |

---

## 3. Common Neutral Interface (What Other Services Expect)

All internal microservices (primarily **Conversation & Pandit Brain Service** in v1, and future callers post-v1) interact with this service through **five clean, independent sync REST capabilities** (with strict internal **Controller / Caller / Worker** separation). Callers never name Prokerala or any calculation method, and never pass user identity details.

### 3.1 Get or Create Birth Chart *(Core Capability)*
- **What the caller provides:**
  - **Birth date** and **birth time**
  - **Time accuracy flag:** `Exact` or `Approximate`
  - **Verified birthplace coordinates** (latitude, longitude) and **timezone** (resolved via §3.5 Bundled Indian Birthplace Gazetteer; India / `Asia/Kolkata` in v1)
- **What this service does:**
  - Checks whether a chart for this exact birth input already exists; if so, returns the saved record immediately with **zero external API calls**.
  - Otherwise, fetches the minimal essential planetary positions from the active primary provider (**Prokerala** in v1, with automatic fallback to the built-in backup engine if needed), validates accuracy/boundary rules, assembles the standardized chart summary (D1 positions, dignities, aspects, combustion, Darakaraka, Navamsa D9, Vimshottari Dasha balance & running/upcoming periods, and all 24 classical Yogas/Doshas), saves it permanently, and issues a **`Kundli ID`**.
- **What this service returns:**
  - **Status code** (*Success*, *Needs Location / Boundary Review*, *Invalid Input*, *Quota / Budget Exceeded*, *Service Disabled*, or *All Providers Failed*)
  - **`Kundli ID`** (opaque permanent reference to this chart)
  - **Approximate-time indicator** and internal **`boundaryCaution` flag** (`true` when any planet/Lagna sits near a sign cusp or is stationary — logged internally without blocking the chart or notifying the user)
  - **Structured Core Chart Details:** D1 Ascendant & 9 grahas (sign, degree, house, Nakshatra, retrograde/stationary), dignities, aspects, combustion, Darakaraka, Navamsa (D9) summary, Vimshottari Dasha (birth balance, active Mahadasha/Antardasha, next 8 Antardashas), and active Yogas/Doshas (including Mangal Dosha cancellation details and Sade Sati / Shani Dhaiya status)
  - **Saved Chart Image `Media ID`** *(if an image has already been generated for this `Kundli ID`)*

### 3.2 Retrieve Chart by `Kundli ID` *(Fast Repeat Lookup)*
- **What the caller provides:**
  - **`Kundli ID`**
  - Optional **reference date** (defaults to today, used to reflect the currently running Mahadasha/Antardasha and Sade Sati/Dhaiya phase as of that date)
- **What this service returns:**
  - **Status code** (*Success*, *Not Found*, *Service Disabled*)
  - The exact same saved **Core Chart Details** (with active Dasha updated for the reference date) and existing **Chart Image `Media ID`** (if generated)—with **zero external API calls**.

### 3.3 Get Transits & Timing Windows *(Modular Enrichment — Isolated)*
- **What the caller provides:**
  - **`Kundli ID`** (to evaluate transits relative to that chart's Lagna, Moon, Dasha, and 7th house/D9)
  - Optional **reference date** (defaults to today) and **requested horizon** (current transits, 30-month slow-planet windows, and/or 48-month marriage timing windows)
- **What this service returns:**
  - **Status code** (*Success*, *Not Found*, *Partial Result*, *Service Disabled*, *All Providers Failed*)
  - **Current Slow-Planet Transits:** Current signs and house placements (from Lagna & Moon) for Jupiter, Saturn, Rahu, and Ketu (served from the shared daily transit cache)
  - **Upcoming Transit Windows (30 Months):** Upcoming Jupiter and Saturn sign transitions with house impact from Lagna and Moon
  - **Marriage Timing Windows (48 Months):** Top favorable 6–9 month windows combining slow-planet transit alignments with marriage-significator Dasha periods
- **Isolation Guarantee:** Calling or failing this capability never alters, blocks, or invalidates the core chart returned by §3.1 or §3.2.

### 3.4 Generate or Retrieve Chart Image *(Isolated Visual Capability)*
- **What the caller provides:**
  - **`Kundli ID`**
  - Optional **display birth-detail label** (birth date and time for the card footer—used only for rendering, never stored as user identity)
  - Optional **force regenerate flag** (used only if a previously saved `Media ID` was ever reported as expired/deleted by Media & Storage)
- **What this service does:**
  - If a valid chart image `Media ID` is already linked to this `Kundli ID` (and regeneration is not forced), returns the existing **`Media ID`** immediately without re-rendering or re-uploading.
  - Otherwise, renders the branded **North Indian parchment-style Kundli image** internally according to §4.5, uploads it directly to **Media & Storage Service** (`Chart Images` category, defaulting to No Expiry), links the returned **`Media ID`** to the `Kundli ID`, and returns it to the caller.
- **What this service returns:**
  - **Status code** (*Success*, *Not Found*, *Image Storage Failed*, *Service Disabled*)
  - **`Kundli ID`** and **`Media ID`** (never raw image bytes or storage links)

### 3.5 Resolve Indian Birthplace *(Bundled Local Gazetteer — Zero External API Calls)*
- **What the caller provides:**
  - **Raw city / town / district text** (may include spelling variations or state qualifiers)
- **What this service does:**
  - Searches its **bundled Indian cities & districts dataset** (with coordinates and `Asia/Kolkata` timezone) with **zero external geocoding API calls**.
  - Rejects state-only or non-Indian / unresolvable inputs cleanly, and returns ranked disambiguation candidates when multiple Indian cities share the same name.
- **What this service returns:**
  - **Status code** (*Success*, *Needs Location / Boundary Review*, *Invalid Input*, *Service Disabled*)
  - **Resolved city + state + latitude + longitude + timezone (`Asia/Kolkata`)**, or an ordered list of **disambiguation candidates**

### Outbound Coordination (What This Service Calls)
- **External Astrology Provider (Prokerala in v1):** Called **only** when a genuinely new birth input is not already saved (or once per day for shared current transits), requesting only the minimal essential planetary positions needed to minimize API cost.
- **Media & Storage Service:** Called via `Store Media` (direct upload, category: `Chart Images`) to persist newly rendered Kundli chart images and obtain their `Media ID`.
- **Pluggable Alert Sink & Standalone Config:** Reads safe local defaults (with admin-ready API hooks for post-v1) and emits usage metrics, fallback events, and budget/failure alerts to the pluggable operational alert sink.

---

## 4. Functional Requirements

### 4.1 API Cost Optimization, Deduplication & `Kundli ID` Lifecycle

Minimizing external API spend while guaranteeing 100% consistency is a core requirement of v1:
- **Minimal-Call Fetching Strategy:** For any new birth profile, the service requests only the minimal essential planetary positions (Ascendant + 9 grahas) from Prokerala needed to build the complete chart accurately—avoiding expensive bundled endpoints or external chart-image endpoints when all derived rules (dignities, aspects, combustion, D9, Dasha, Yogas/Doshas) are produced directly from those planetary positions.
- **Permanent Deduplication per Unique Birth Input:**
  - A birth input is uniquely fingerprinted by its normalized *(birth date + birth time + exact/approximate flag + coordinates + timezone + ayanamsa)*.
  - Once fetched and saved under a **`Kundli ID`**, that record is stored permanently inside this service.
  - Any subsequent turn (listening probes, free overview, follow-up questions, paid consultations, or repeat chart image requests) uses the `Kundli ID` or matches the saved fingerprint and returns the exact same chart details with **zero external API calls**.
- **Handling Birth-Detail Edits:**
  - Because `Kundli ID`s are immutable snapshots of a specific birth input, if a user corrects their birth date, time, or birthplace, the Brain submits the updated birth inputs to §3.1 and receives a **new `Kundli ID`** (and subsequently generates a new chart image `Media ID` for the updated chart). Old `Kundli ID`s remain untouched and never corrupt another profile.
- **Shared Daily Transit Caching:**
  - Current planetary transit positions are identical for every user on a given day. They are fetched and cached **once per day globally** rather than per user, keeping transit API cost virtually zero regardless of user volume.
- **Strict User-Agnosticism:**
  - This service never stores user IDs, phone numbers, chat histories, or family relationship labels. Only the calling service (**Conversation & Pandit Brain Service**) knows which `Kundli ID` and `Media ID` belong to which user or family member.

---

### 4.2 Primary Provider (Prokerala) & Built-In Automatic Backup Standard

- **Primary Source — Prokerala (v1):**
  - All new chart requests go to **Prokerala** first, configured to the v1 Vedic standard below.
  - If Prokerala succeeds, the planetary positions are normalized into this service's neutral internal format, enriched with all Vedic rules (§4.3), saved under a `Kundli ID`, and returned to the caller.
- **Automatic Seamless Backup — Built-In Vedic Calculation Engine:**
  - If Prokerala fails, times out (default: **15 seconds**, configurable), returns an unexpected error, hits its Admin-configured daily/monthly quota or spend cap, or is disabled by Admin, the service **automatically falls back** to an **independent built-in astronomical calculation engine** so consultations stay well within Brain's 10-minute credit-hold budget.
  - **Accuracy & Parity Standard for the Built-In Backup:** Both the primary provider (Prokerala) and the built-in backup must follow the **exact same Vedic calculation standard** so results match seamlessly regardless of which source answered:
    - **Zodiac & Ayanamsa:** Sidereal zodiac using **Lahiri (Chitrapaksha)** ayanamsa.
    - **House System:** **Whole-Sign Houses** (House 1 = entire Ascendant/Lagna sign; Houses 2–12 follow in zodiacal order).
    - **Celestial Bodies Required:** Ascendant (Lagna) plus all **9 Vedic Grahas** — Sun, Moon, Mars, Mercury, Jupiter, Venus, Saturn, Rahu, and Ketu.
    - **Lunar Nodes:** **Mean Node** for Rahu, with Ketu placed exactly 180° opposite Rahu; Rahu and Ketu are always marked retrograde.
    - **Motion Flags:** For Mars, Mercury, Jupiter, Venus, and Saturn, mark **retrograde** when apparent zodiacal motion is backward, and mark **stationary** when apparent daily speed is nearly zero (under 0.001°/day). Sun and Moon are never retrograde.
    - **Consistency Target (Testable Parity Tolerance):** Planetary positions produced by the built-in backup must match Prokerala within **`≤ 0.01°`** planetary longitude and **`≤ 1 day`** Vimshottari Dasha transition dates so signs, Nakshatras, degrees, D9 placements, and Dasha dates remain consistent.
  - Every fallback event is logged and emitted to the pluggable operational alert sink so operations knows immediately when Prokerala is degraded or over quota.
- **Future Provider Swapping:**
  - Adding a new external astrology provider or replacing Prokerala later happens entirely inside this service via configuration—with zero changes to calling services, existing `Kundli ID`s, or output structures.

---

### 4.3 Complete Vedic Rules Specification (Self-Contained)

Every `Kundli ID` produces the following complete, standardized Vedic chart details from the 9 grahas + Lagna positions:

#### A. Core Planetary Attributes
- **Per-Planet Details (9 Grahas + Ascendant):** Zodiac sign (Aries/Mesh through Pisces/Meen), degree within sign, whole-sign house (1–12), **Nakshatra** (one of the 27 lunar mansions of 13°20′ each), retrograde flag, and stationary flag.
- **Planetary Dignity** *(evaluated for the 7 classical planets; Rahu & Ketu have no classical dignity)*:
  - **Exalted:** Sun in Aries, Moon in Taurus, Mars in Capricorn, Mercury in Virgo, Jupiter in Cancer, Venus in Pisces, Saturn in Libra.
  - **Debilitated:** Sun in Libra, Moon in Scorpio, Mars in Cancer, Mercury in Pisces, Jupiter in Capricorn, Venus in Virgo, Saturn in Aries.
  - **Own Sign:** Sun in Leo; Moon in Cancer; Mars in Aries or Scorpio; Mercury in Gemini or Virgo; Jupiter in Sagittarius or Pisces; Venus in Taurus or Libra; Saturn in Capricorn or Aquarius.
- **Vedic Planetary Aspects** *(counted inclusively forward around the 12-house wheel from the planet's house, where 1 = same house)*:
  - **Sun, Moon, Mercury, Venus:** 7th house.
  - **Mars:** 4th, 7th, and 8th houses.
  - **Jupiter, Rahu, Ketu:** 5th, 7th, and 9th houses.
  - **Saturn:** 3rd, 7th, and 10th houses.
- **Combustion** *(planet's shortest angular distance from the Sun is within its orb; Sun, Rahu, and Ketu are never combust)*:
  - **Moon:** ≤ 12° · **Mars:** ≤ 17° · **Mercury:** ≤ 14° · **Jupiter:** ≤ 11° · **Venus:** ≤ 10° · **Saturn:** ≤ 15°.
- **Darakaraka:** The planet with the **lowest degree within its sign** among the 7 classical planets (Sun through Saturn), used as a key spouse/marriage significator.

#### B. Navamsa (D9) Divisional Chart
- Each 30° zodiac sign is divided into 9 equal Navamsa segments (3°20′ each) following the classical Vedic Parashara mapping to produce the D9 sign for the **Ascendant (D9 Lagna)**, **D9 7th house**, their sign lords, and all **9 grahas**.
- Identifies **Vargottama** placements (when the Ascendant or Moon occupies the exact same sign in D9 as in D1).

#### C. Vimshottari Dasha (120-Year Cycle — 2 Levels in v1)
- Derived from the natal Moon's exact position within its Nakshatra using the standard 9-planet Vimshottari sequence (*Ketu 7y, Venus 20y, Sun 6y, Moon 10y, Mars 7y, Rahu 18y, Jupiter 16y, Saturn 19y, Mercury 17y*) and standard tropical calendar year length (365.2425 days/year).
- Provides:
  - **Balance at birth** (remaining years/months of the birth Mahadasha)
  - **Currently active Mahadasha and Antardasha** (start and end dates relative to the requested/current date)
  - **Next 8 upcoming Antardasha transitions** with their start and end dates

#### D. All 24 Classical Yogas & Doshas
*(Kendra houses = 1, 4, 7, 10 · Trikona houses = 5, 9 · Dusthana houses = 6, 8, 12)*

| # | Yoga / Dosha | Exact Detection Rule |
| :--- | :--- | :--- |
| 1 | **Gajakesari Yoga** | Jupiter sits in a Kendra (1, 4, 7, or 10) from the Moon, and neither Jupiter nor Moon is debilitated. |
| 2 | **Budhaditya Yoga** | Sun and Mercury sit in the same house, and Mercury is not combust. |
| 3 | **Ruchaka Yoga** | Mars is in its own or exalted sign and placed in a Kendra from Lagna. |
| 4 | **Bhadra Yoga** | Mercury is in its own or exalted sign, placed in a Kendra from Lagna, and not combust. |
| 5 | **Hamsa Yoga** | Jupiter is in its own or exalted sign and placed in a Kendra from Lagna. |
| 6 | **Malavya Yoga** | Venus is in its own or exalted sign, placed in a Kendra from Lagna, and not combust. |
| 7 | **Shasha Yoga** | Saturn is in its own or exalted sign and placed in a Kendra from Lagna. |
| 8 | **Raja Yoga** | Any two distinct classical planets sit in the same house where one owns a Kendra among houses 4, 7, or 10 and the other owns a Trikona among houses 5 or 9 (1st house excluded from both). |
| 9 | **Dhana Yoga** | The 2nd-house lord and 11th-house lord are distinct planets sitting in the same house, OR exchanging houses (2nd lord in 11th and 11th lord in 2nd). |
| 10 | **Viparita Raja Yoga** | A lord of house 6, 8, or 12 sits in house 6, 8, or 12, AND every house that planet owns is among houses 6, 8, or 12. |
| 11 | **Kemadruma Yoga** | No classical planet (other than Sun or Moon) sits in Moon's house or the adjacent 2nd/12th houses from Moon, AND it is **not cancelled** (cancelled if any other classical planet sits in a Kendra from Moon, Moon sits in a Kendra from Lagna, or Jupiter/Venus aspects Moon's house). |
| 12 | **Vish Yoga** | Moon and Saturn sit in the same house. |
| 13 | **Guru Chandal Yoga** | Jupiter and Rahu sit in the same house. |
| 14 | **Chandra-Mangal Yoga** | Moon and Mars sit in the same house. |
| 15 | **Kaal Sarp Dosha** | All 7 classical planets fall on the same 180° half of the zodiac relative to the Rahu–Ketu axis. |
| 16 | **Manglik (Mangal Dosha)** | Mars is placed in house 1, 2, 4, 7, 8, or 12 from Lagna. |
| 17 | **Manglik Cancelled** | Mars is in house 1, 2, 4, 7, 8, or 12 AND meets **at least one** cancellation rule: *(a)* Mars is in its own or exalted sign; *(b)* Lagna is Cancer or Leo; *(c)* Jupiter sits with or aspects Mars; or *(d)* classical house-and-sign exception (2nd in Gemini/Virgo, 4th in Aries/Scorpio, 7th in Capricorn/Cancer, 8th in Sagittarius/Pisces, or 12th in Taurus/Libra). Also returns the list of matching cancellation reasons. |
| 18 | **Manglik Strong** | Mars is in house 7 or 8 with **zero** cancellation rules met. |
| 19 | **Sade Sati** | Current transiting Saturn sits in the 12th (rising), 1st (peak), or 2nd (setting) sign from the natal Moon sign. |
| 20 | **Shani Dhaiya** | Current transiting Saturn sits in the 4th or 8th sign from the natal Moon sign. |
| 21 | **Chandra Vargottama** | Moon occupies the exact same sign in D9 (Navamsa) as in D1. |
| 22 | **Lagna Vargottama** | Ascendant (Lagna) occupies the exact same sign in D9 (Navamsa) as in D1. |
| 23 | **Shukra Combust** | Venus is combust (within 10° of the Sun). |
| 24 | **Lagna Lord in Dusthana** | The 1st-house (Ascendant) lord sits in house 6, 8, or 12. |

---

### 4.4 Modular Transits (Gochar) & Timing Windows

- **Clean Separation from Core Chart:** Transits and future timing windows are exposed as a modular capability (§3.3) so they can evolve, be tuned, or be temporarily paused by Admin without ever affecting core birth-chart generation (§3.1/§3.2) or chart-image rendering (§3.4).
- **What Is Provided in v1:**
  - **Current Slow-Planet Transits:** Active sidereal signs and house placements (from both Lagna and Moon) for **Jupiter, Saturn, Rahu, and Ketu**—served from the shared daily transit cache.
  - **Upcoming 30-Month Slow-Planet Windows:** Sign-by-sign schedule of Jupiter and Saturn movements over the next **30 months**, indicating each period's start/end dates and house impact from Lagna and Moon.
  - **48-Month Marriage Timing Windows:** Scans the next **48 months** to identify periods where **double transit** (both Jupiter and Saturn simultaneously influencing the 7th house, 7th lord, or Venus by placement or aspect) aligns with active **marriage-significator Mahadasha/Antardasha lords** (7th lord, Venus, 7th-house occupants, D9 Lagna lord, D9 7th lord, or Darakaraka), returning the **top 2 favorable 6–9 month windows**.

---

### 4.5 Branded Birth-Chart Image Visual Specification & `Media ID` Handoff

Chart images are rendered **entirely inside this service** from the saved D1 chart details (zero external image-API calls), producing a consistent, warm, traditional Indian Kundli card:

- **Canvas & Aesthetic Style:**
  - Portrait **4:5 ratio** card rendered at **`1080×1350 px` PNG** (or JPEG `≤ 500 KB`), crisp on mobile chat screens.
  - **Warm cream parchment paper** background with subtle organic paper texture and a gentle warm-brown edge vignette, giving an authentic hand-prepared Vedic patrika feel.
  - Subtle traditional ink-style decorative framing with deterministic visual variation per birth chart so re-rendering the same chart always produces the exact same look.
- **Top Header (Deep Blue Ink, Centered):**
  - Displays the chart's **Lagna (Ascendant) sign** and **Moon sign (Rashi)** side by side separated by a dot (e.g., *Lagna: [Sign] • Rashi: [Sign]*).
- **Center Diagram — Classic North Indian Diamond Grid:**
  - Traditional **12-house North Indian fixed-house diamond layout**: House 1 is always the top-center diamond, progressing **counter-clockwise** (House 4 at left-center, House 7 at bottom-center, House 10 at right-center, with Houses 2, 3, 5, 6, 8, 9, 11, and 12 in the outer corner triangles).
  - **Rashi (Zodiac) Numbers (1–12):** Placed near the inner corner of each house in **deep blue ink**, starting with the Lagna's sign number in House 1 and incrementing sequentially around the 12 houses.
  - **Planetary Placements:** Displayed in **crimson red ink**, cleanly centered within each house in balanced rows of **up to 2 planets per row** (using clear Hindi/Vedic planet labels for Sun, Moon, Mars, Mercury, Jupiter, Venus, Saturn, Rahu, and Ketu).
  - **Retrograde Indicator:** Any retrograde planet is clearly marked with a distinct retrograde symbol/variant in the same crimson red ink.
- **Bottom Footer (Crimson Red Ink, Centered):**
  - Displays the formatted **birth date** and **birth time** (in 12-hour format paired with the natural time-of-day label: *Morning* 04:00–11:59, *Afternoon* 12:00–15:59, *Evening* 16:00–19:59, *Night* 20:00–03:59).
- **Approximate-Time Caution Stamp (Conditional — Crimson Red Ink):**
  - Shown **only** when the chart is flagged as **`Approximate`** birth time.
  - Placed directly beneath the bottom footer in crimson red ink, clearly warning that the birth time is approximate so the Ascendant and house placements may vary.
- **Storage & Tracking via Media & Storage Service:**
  - Immediately after rendering, the service uploads the image directly to **Media & Storage Service** under the `Chart Images` category (which defaults to **No Expiry**).
  - Links the returned **`Media ID`** to the `Kundli ID` and returns it to the calling service (Brain) so future requests reuse the same `Media ID`.
  - If **Media & Storage Service** returns an error (`Invalid File / Limit Exceeded`, `Service Disabled`, or `Storage Unavailable`), this service returns **`Image Storage Failed`** cleanly and alerts operations—**without affecting** the already-saved `Kundli ID` or core chart data.

---

### 4.6 Approximate Birth Time & Accuracy / Boundary Guardrails

- **Approximate / Unknown Birth Time Support:**
  - Accepts `Approximate` alongside `Exact` time accuracy.
  - Always returns the `approximateTime` indicator prominently so the Brain knows Moon-based insights (Moon sign, Nakshatra, Dasha, Sade Sati) remain reliable while Lagna/house-dependent insights must be hedged gently, and stamps the caution note onto the rendered chart image.
- **Input & Boundary Safety Checks (v1 India Standard):**
  - **Location & Date Bounds:** Rejects incomplete dates, future birth timestamps, state-only or unverified locations, and coordinates outside India's geographic bounds (latitude 6°N–38°N, longitude 68°E–98°E, `Asia/Kolkata` timezone) with **`Needs Location / Boundary Review`** or **`Invalid Input`**.
  - **Sign-Cusp & Stationary Boundary Guard (Non-Blocking by Default):** Detects when any planet sits within **0.025°** of a zodiac sign boundary, the Ascendant sits within **0.1°** of a sign boundary, or a planet is stationary (`<0.001°/day`). By default in v1 (`pass-with-caution`), the service **still returns `Success`** with **`boundaryCaution: true`** logged internally (never blocking the chart or causing a re-confirmation loop for genuine cusp births). **`Needs Location / Boundary Review`** is reserved strictly for invalid, state-only, or out-of-India locations.

---

### 4.7 Standard Status Vocabulary

Every capability returns a uniform status code so calling services always know how to react without guessing:

| Status | Meaning | Expected Caller Action (Outside This Service) |
| :--- | :--- | :--- |
| **Success** | Chart data, transits, or chart image `Media ID` is ready. | Store/reuse `Kundli ID` (and `Media ID`) and proceed normally. |
| **Not Found** | The requested `Kundli ID` does not exist. | Re-submit full birth details via *Get or Create Birth Chart* (§3.1) to obtain a valid `Kundli ID`. |
| **Invalid Input** | Missing/malformed date, time, coordinates, or future birth timestamp. | Prompt the user to clarify/correct their birth details (or fix caller input). |
| **Needs Location / Boundary Review** | Location is outside v1 India bounds, state-only, or unresolvable in the bundled India gazetteer. | Ask the user to confirm an exact Indian city/town. *(Sign-cusp / stationary planets return `Success` + internal `boundaryCaution: true` by default.)* |
| **Partial Result** | Core chart succeeded, or requested optional enrichment (e.g., future transit windows) was only partially available. | Proceed safely with the available core chart data; do not fail the consultation. |
| **Image Storage Failed** | Chart image could not be stored in Media & Storage Service (e.g., storage unavailable or disabled). | Proceed with the text/voice consultation normally and retry image generation later if needed. |
| **Quota / Budget Exceeded** | External provider cap reached **and** automatic built-in backup is disabled by Admin. | Pause astrology generation gracefully, apologize warmly, and alert operations. |
| **Service Disabled** | Astrology & Kundli Service is manually paused/switched off in Admin configuration. | Pause astrology generation gracefully and inform the user politely. |
| **All Providers Failed** | Both the primary external provider (Prokerala) and the built-in backup failed or timed out. | Alert operations immediately, release any held credits if applicable, and ask the user to try again shortly. |

---

## 5. End-to-End Flow Overview

```mermaid
flowchart TD
    CALL["Brain (or Future Caller) sends Birth Details or Kundli ID"] --> MODE{"Has Kundli ID or\nMatching Saved Birth Input?"}

    MODE -- Yes --> CACHE["Return Saved Core Chart + Kundli ID\n(Zero External API Calls)"]
    MODE -- No --> VALID{"Valid Date, Time &\nIndia Coordinates?"}

    VALID -- No --> ERR["Return Invalid Input or\nNeeds Location / Boundary Review"]
    VALID -- Yes --> PRIM{"Primary Provider Enabled &\nWithin Quota (Prokerala)?"}

    PRIM -- Yes --> PROK["Fetch Minimal Essential Planetary Positions\nfrom Prokerala"]
    PROK -- Success --> NORM["Apply All Vedic Rules (D1, D9, Dasha, 24 Yogas/Doshas)\nSave Permanently -> Issue Kundli ID"]
    PROK -- Failure / Timeout --> BACK["Auto-Fallback to Built-In Vedic Engine\n+ Emit Fallback Alert"]

    PRIM -- No --> BACK
    BACK -- Success --> NORM
    BACK -- Failure --> FAIL["Return All Providers Failed\n+ Ops Alert"]

    NORM --> OUT["Return Kundli ID + Core Chart Details to Caller"]

    IMG_REQ["Caller requests Chart Image (by Kundli ID)"] --> IMG_EXIST{"Media ID Already\nLinked?"}
    IMG_EXIST -- Yes --> IMG_RET["Return Existing Media ID"]
    IMG_EXIST -- No --> RENDER["Render Branded North Indian Parchment Card\n(with Approx-Time Note if applicable)"]
    RENDER --> STORE["Store in Media & Storage Service\n(Chart Images, No Expiry)"]
    STORE -- Success --> LINK["Link Media ID to Kundli ID &\nReturn Media ID to Caller"]
    STORE -- Failure --> IMG_FAIL["Return Image Storage Failed\n(Core Chart Unaffected)"]
```

---

## 6. Explicitly Out of Scope (v1) & Future Extensibility

| Capability | Status | Where It Belongs / How It Plugs In Later |
| :--- | :--- | :--- |
| **Birth-Detail Confirmation Cards** | **Out of Scope** | Owned exclusively by **Conversation & Pandit Brain Service**. |
| **Astrological Prose, Lal Kitab Text & Remedies** | **Out of Scope** | Owned by **Conversation & Pandit Brain Service** (with post-v1 **Scripture & Knowledge Service** plug-in). |
| **User Profiles, Phone Numbers & Family Relationships** | **Out of Scope** | Owned by **Conversation & Pandit Brain Service**; this service tracks only opaque `Kundli ID`s. |
| **Daily Rashifal, Vrat & Moonrise** | **Out of Scope (Post-v1)** | Deferred to a future Daily Content & Panchang service. |
| **Compatibility Matching (Kundli Milan / 36-Guna)** | **Future Scope** | Designed to plug in as a new two-`Kundli ID` capability (using Prokerala or any future provider) without altering v1 chart contracts. |
| **Panchang & Muhurat Lookups** | **Future Scope** | Designed to plug in cleanly as an independent date+location capability later if centralized under this service. |
| **Additional Divisional Charts (D10, D7, etc.) & Pratyantardasha** | **Future Scope** | Can be added as optional enrichments on any existing `Kundli ID` without breaking current callers. |
| **South / East Indian Chart Image Styles** | **Future Scope** | Style selector can be enabled in §3.4 later while keeping North Indian as default. |
| **Worldwide Coordinates, International Timezones & Selectable Ayanamsas** | **Future Scope** | v1 keeps India (`Asia/Kolkata`) + Lahiri + mean node; geographic and ayanamsa rules are structured to expand via configuration later. |

---

## 7. Configurable Controls (Standalone Defaults + Admin-Ready APIs)

All controls ship with safe defaults so the service runs standalone without an Admin UI, while exposing admin-ready configuration APIs:
- **Active Primary Provider & Backup Toggle:** Set the primary provider (**Prokerala** in v1), enable/disable automatic fallback to the **built-in Vedic backup engine** (default: enabled), or switch to a newly plugged-in provider later.
- **External API Call & Spend Limits:** Configure daily and monthly Prokerala call/credit limits, soft alert thresholds (`75%`, `90%`), and whether hitting the hard cap automatically falls back to the built-in backup (default: fallback) or returns *Quota / Budget Exceeded*.
- **Provider Timeout & Retry Rules:** Configure how long to wait for the primary provider (default: **15 seconds**) before triggering the automatic built-in backup.
- **Modular Feature Toggles:** Independently enable or pause optional modules (such as 48-month marriage timing windows or chart image generation) without taking down core chart lookup.
- **Global Service Pause / Maintenance Switch:** Cleanly pause the service (returning *Service Disabled*) during maintenance.
- **Boundary-Review Sensitivity:** Default **`pass-with-caution`** (returns `Success` + internal `boundaryCaution: true` for `0.025°` planet / `0.1°` Ascendant / stationary planets; configurable).
- **Usage, Fallback & Cost Visibility:** Monitor total unique `Kundli ID`s created, cache/deduplication hit rate, daily Prokerala API call consumption, fallback frequency, and provider error rates.

---

## 8. Edge Cases & Expected Behavior

1. **Brain requests a chart for the exact same birth details multiple times (probing, free overview, paid follow-up, or future reports):**
   - Only the first call fetches from Prokerala and creates a `Kundli ID`. Every subsequent call—whether by `Kundli ID` or by repeating the same birth inputs—returns the exact same saved chart details with **zero external API calls**.
2. **User edits their birth time after confirmation:**
   - Brain submits the updated birth inputs to §3.1. Because the birth input changed, this service fetches/saves a **new `Kundli ID`** and returns it; Brain updates the user's profile reference and requests a fresh chart image `Media ID` for the new `Kundli ID`.
3. **Prokerala is temporarily down, slow, or hits its daily credit cap:**
   - The service automatically falls back to the **built-in Vedic backup engine**, creates and returns the exact same standardized `Kundli ID` and chart details without interrupting the user's consultation, and emits an operational alert to the pluggable alert sink.
4. **User's birth time is unknown or approximate (e.g., "afternoon"):**
   - Brain passes `Approximate` as the time accuracy flag. This service generates the chart normally, marks `approximateTime = true` in the chart response, and stamps the visible approximate-time caution note onto the rendered Kundli chart image.
5. **User asks to see their Kundli chart image again weeks later:**
   - Brain already has the saved `Media ID` and reshares it via Messaging Gateway. If that `Media ID` was ever deleted/expired, Brain calls §3.4 with the saved `Kundli ID` and `force regenerate`—re-rendering from saved chart data with **zero external API calls** and returning a fresh `Media ID`.
6. **Media & Storage Service is temporarily unavailable during chart image generation:**
   - Core chart data (§3.1/§3.2) still succeeds normally. Only §3.4 returns *Image Storage Failed*, allowing the Brain to deliver the reading smoothly without losing the consultation.
7. **A future capability (like Kundli Milan compatibility matching or Panchang) is added in v2:**
   - Added as a new independent capability on this service (reusing existing `Kundli ID`s for matching) with zero changes to existing v1 chart, transit, or image interfaces.

---

## 9. Acceptance Criteria (Definition of Done for v1)

- [ ] Calling services can obtain accurate Vedic birth-chart details (D1, dignities, aspects, combustion, Darakaraka, Navamsa D9, Vimshottari Mahadasha/Antardasha, and all 24 specified Yogas/Doshas) through one provider-agnostic interface without knowing which provider supplied the data.
- [ ] Every unique birth input is fetched from **Prokerala** at most once (requesting minimal essential planetary positions to optimize cost), saved permanently under an opaque **`Kundli ID`**, and returned identically on all repeat lookups by `Kundli ID` or matching birth inputs with zero extra external API calls.
- [ ] The service stores **no user identity or PII**—it operates solely on birth inputs and `Kundli ID`s.
- [ ] Bundled Indian birthplace gazetteer (§3.5) resolves Indian cities/districts to verified lat/lon (`Asia/Kolkata`) and returns disambiguation candidates with **zero external API calls**.
- [ ] If Prokerala fails, times out (default `15s`), or hits its configured limit, the service seamlessly falls back to the **built-in Vedic backup engine** (matching Prokerala within **`≤ 0.01°`** longitude and **`≤ 1 day`** Dasha dates), returns the identical standardized structure, and emits an operational alert.
- [ ] Modular transit and timing capabilities (shared daily transits, 30-month Jupiter/Saturn windows, and 48-month marriage timing windows) operate cleanly without disturbing core chart retrieval if paused or degraded.
- [ ] Branded North Indian parchment-style Kundli chart images are rendered internally at **`1080×1350 px` PNG** (or JPEG `≤ 500 KB`) per §4.5 (zero external image-API calls), include the approximate-time caution note when flagged, are stored in **Media & Storage Service** (`Chart Images`), and return a reusable **`Media ID`** to the caller.
- [ ] Approximate birth times, out-of-bounds India locations, and future timestamps are handled cleanly; sign-cusp/stationary edge cases (`0.025°` planet / `0.1°` Ascendant / stationary) return `Success` + internal `boundaryCaution: true` without causing a blocking loop.
- [ ] Operations (via safe defaults and admin-ready APIs) can configure provider selection, fallback toggle, daily/monthly API call and spend caps, alert thresholds, and feature/service switches, and monitor cache hit rates and fallback alerts.
- [ ] Compatibility Matching (Kundli Milan), Panchang/Muhurat, additional divisional charts, worldwide timezones, and configurable ayanamsas are cleanly excluded from v1 while keeping the interface extensible for seamless future addition.
