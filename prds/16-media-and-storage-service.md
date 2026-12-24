# Product Requirements Document (PRD): Media & Storage Service

**Version:** 1.0  
**Status:** Finalized (v1 Self-Sufficient — Greenfield v1; Standalone Without Admin Service; Sync REST APIs with Controller / Caller / Worker Layering)  
**Scope:** Unified Media Interface (Store, Retrieve via Temporary Internal Link, Organize & Auto-Expire) — Channel-Agnostic & Storage-Backend-Agnostic

---

## 1. Overview & Vision

The **Media & Storage Service** is the single place responsible for **storing, organizing, serving, and cleaning up all media files** across the entire application—including user voice notes, generated voice replies, and Kundli chart images in v1, with config-extensible categories for future media types.

Its core goal is **complete neutrality** in two directions:
- **Caller & Channel Neutral:** Every other microservice (**Messaging Gateway Service**, **Voice & Speech Service**, **Conversation & Pandit Brain Service**, **Astrology & Kundli Service**, **Orders, Payments & Credits Service**, and future services) interacts with this service through one simple, uniform sync REST interface (with strict internal **Controller / Caller / Worker** separation) using **`Media ID`s** and **short-lived internal temporary links**. No calling service needs to know where or how files are stored.
- **Storage-Backend Neutral:** How files are actually saved behind the scenes is completely hidden inside this service behind a pluggable storage adapter (e.g., local filesystem or cloud object storage — concrete backend chosen in `tech-baseline`), allowing storage migrations later without changing a single calling service or the `Media ID` contract.
- **Standalone & Future-Admin Ready:** Operates cleanly without an Admin service using safe defaults and a pluggable alert sink, while keeping `Check Media Info`, `Delete Media`, and configuration endpoints exposed and ready for future operations tooling.

Only the Media & Storage Service is responsible for long-term saving and retrieval of media files. All temporary links issued by this service are **strictly for internal service-to-service use**. Calling services use the temporary link to download the file briefly into their own **local memory**, complete their task (such as transcribing audio or delivering a voice note/image via Messaging Gateway), and **immediately discard/delete it from local memory**—never persisting copies and **never passing raw storage links directly to end users**.

---

## 2. Scope & Capabilities

| Capability | v1 Status | What Is Expected |
| :--- | :--- | :--- |
| **Store Media & Issue `Media ID`** | **Included (v1)** | Accepts either a **direct file upload** or a **temporary source link** (such as WhatsApp's temporary media link) from an internal calling service, fetches/saves the file in the active storage backend, and returns a unique `Media ID`. |
| **Temporary Internal Access Link** | **Included (v1)** | Accepts a `Media ID` and returns a single active temporary link (default **5 minutes**) for the calling service to fetch the file into memory and complete its task. |
| **Single Active Link & Sliding Extension** | **Included (v1)** | If another service requests the same `Media ID` while a link is already active, returns the **same link** and extends its validity by a configurable window (default **+3 minutes** from the new request time). |
| **Pluggable Storage Backends** | **Included (v1)** | Uses a pluggable storage adapter so the underlying storage backend (local or cloud object storage, selected in `tech-baseline`) can be swapped later with zero impact on calling services. |
| **Configurable Retention (TTL) & Auto-Cleanup** | **Included (v1)** | Automatically deletes expired files daily based on configured retention periods (TTL) per media category (default **30 days** for voice notes/replies; **No Expiry** for Chart Images), plus supports explicit deletion via `Delete Media`. |
| **Extensible Media Categories** | **Included (v1)** | Supports all current app media types and allows new file types (e.g., PDF reports, user photos/documents) to be added via configuration without changing the interface. |
| **Configurable Future Limits** | **Ready for Future (No Limit in v1)** | No file-size limit enforced in v1, but designed with configurable per-category size and format rules that Admin can enable later. |
| **Per-User Ownership Enforcement** | **Out of Scope (v1)** | Not enforced inside this service in v1; only trusted internal services call it. |
| **Legacy / Pre-Migration WhatsApp Audio Fetch** | **Out of Scope (v1)** | Not included in v1; all new inbound and outbound media is saved directly through this service. |
| **Public End-User Direct Links** | **Out of Scope (v1)** | Links are strictly for internal service download, never handed directly to end users. |

---

## 3. Common Neutral Interface (What Other Services Expect)

All internal microservices interact with the Media & Storage Service through **four standard capabilities**:

### 3.1 Store Media
Callers can store media in **either of two ways** through the same standard capability:
- **What the caller provides:**
  - **Either** the **file content directly**, **or** a **temporary source link** (with optional access credentials/token if the external source requires authorization, such as WhatsApp's temporary media link) for this service to download and save
  - **Media category** (v1 active: user voice note, generated voice reply, Kundli chart image; future config-extensible: daily content audio, paid report, static/brand image)
  - **File type / format** (e.g., audio, image, or future document formats)
  - Optional **custom retention (TTL) override** (otherwise uses the category's configured default)
- **What this service returns:**
  - **Status code** (*Success*, *Invalid File / Limit Exceeded*, *Source Download Failed*, *Service Disabled*, or *Storage Unavailable*)
  - **`Media ID`** (unique opaque reference to the stored file)
  - Basic file summary (file type, size, and scheduled expiry time if applicable)

### 3.2 Retrieve Temporary Access Link
- **What the caller provides:**
  - **`Media ID`**
- **What this service returns:**
  - **Status code** (*Success*, *Not Found*, *Expired / Deleted*, *Service Disabled*, or *Storage Unavailable*)
  - **Temporary internal link** (valid for the configured base duration—default **5 minutes**—or extended by **+3 minutes** from the request time if an active link already exists)
  - **Link expiry timestamp**
  - Basic file summary (file type and size)

> **Internal-Only Link & Local-Memory Rule:** Calling services (Messaging Gateway, Voice & Speech, Conversation & Pandit Brain, or any future service such as LLM) use this temporary link only to fetch the file into **local memory**, carry out their task, and **discard/delete it from local memory immediately afterward**. Only Media & Storage persists media files, and raw temporary links are **never** sent directly to end users.

### 3.3 Check Media Info *(Lightweight Lookup)*
- **What the caller provides:**
  - **`Media ID`**
- **What this service returns:**
  - **Status code** (*Success*, *Not Found*, *Expired / Deleted*, *Service Disabled*, or *Storage Unavailable*)
  - File availability status (Active / Expired), media category, file type, size, creation time, and scheduled expiry time (without issuing a new download link)

### 3.4 Delete Media
- **What the caller provides:**
  - **`Media ID`** (single or batch)
- **What this service returns:**
  - **Status code** (*Success*, *Not Found*, *Service Disabled*, or *Storage Unavailable*)
  - Confirmation that the file has been removed and any active temporary link for it has been invalidated immediately

---

## 4. Functional Requirements

### 4.1 Supported Media Categories & Extensibility

In v1, the service actively manages the following media categories (while remaining config-extensible for future categories):
- **User Voice Notes (v1 Active — Default TTL: `30 days`):** Inbound audio messages saved immediately by the **Messaging Gateway Service** so downstream services never depend on external chat providers.
- **Generated Voice Replies (v1 Active — Default TTL: `30 days`):** Spoken replies created by the **Voice & Speech Service** (for multi-part readings, each audio part is stored as its own `Media ID`, keeping grouping/ordering in `Conversation & Pandit Brain Service`).
- **Chart Images (v1 Active — Default TTL: `No Expiry`):** Rendered Kundli birth-chart images (reusable across sessions once stored).
- **Future / Extensible Categories (Post-v1 — Config-Driven):** **Daily / Free Content Audio**, **Paid Report Files & Report Audio**, **Static & Operational Images** (e.g., future Payment QR or brand assets), PDF reports, Excel/CSV exports, inbound user photos, and documents can be enabled via configuration without changing the interface or existing calling services.

---

### 4.2 Storing Media & Issuing `Media ID`s

- **Two Ingestion Modes (Direct Upload & Fetch from Temporary Source Link):**
  - **Direct Upload:** Calling services that already hold a file (such as Voice & Speech with generated audio, Astrology & Kundli with a rendered chart image, Conversation & Pandit Brain, or Messaging Gateway with a direct upload) send the file directly to be saved.
  - **Fetch from Temporary Source Link:** Calling services that only have a temporary download link from an external platform (such as Messaging Gateway receiving a temporary channel media link, or any future partner returning a temporary file link) pass that link directly to this service. Media & Storage downloads the file itself, saves it into the active storage backend, and returns the `Media ID`—so the calling service never has to download and re-upload the file.
- **Single Reference Across All Services:** Once stored, every file is identified everywhere by its **`Media ID`**. No other microservice passes raw files between each other.
- **Consistent Organization:** Internally, files are organized cleanly by category and lifecycle metadata (creation date, category, file type, size, and expiry date) so reporting, cleanup, and storage migration remain straightforward.
- **Non-Empty Validation:** Empty or unreadable files (whether uploaded directly or downloaded from a source link) are rejected cleanly with *Invalid File / Limit Exceeded* rather than saving broken records.

---

### 4.3 Temporary Link Generation, Reuse & Sliding Extension

To keep media access tightly controlled, short-lived, and predictable when multiple services need the same file around the same time:

- **Default Base Validity:** When a `Media ID` is requested and no active temporary link exists, the service generates a **single temporary link** valid for a configurable base duration (default: **5 minutes**).
- **Single Active Link per `Media ID`:** At any given moment, a `Media ID` has **at most one active temporary link**—the service does not spawn multiple overlapping links for the same file.
- **Sliding Validity Extension on Repeat Requests:**
  - If another calling service requests the **same `Media ID`** while its temporary link is still active (at a later time), the service returns **that exact same link** and extends its validity by a configurable extension window (default: **+3 minutes from the time the new request arrives**).
  - **No Accidental Shortening:** If the existing link already has *more* remaining time than `new request time + extension window` (for example, a second request arrives just 10 seconds after a 5-minute link was created), the service keeps the longer existing expiry rather than shortening it.
- **Clean Expiry & Fresh Re-Issue:** Once a temporary link expires, it stops working immediately. Any later request for that `Media ID` (assuming the file itself has not expired or been deleted) generates a fresh active link for the base duration (5 minutes).
- **Immediate Invalidation on Deletion:** If a file is deleted (manually or via expiry cleanup), any active temporary link stops working immediately.

---

### 4.4 Storage-Backend Neutrality (Pluggable Storage Adapter)

- **Pluggable Storage Layer:** All storage operations (save, fetch, expire/delete) sit behind an internal storage adapter inside this service (the concrete v1 storage backend—such as local filesystem or cloud object storage—is decided in `tech-baseline`).
- **Seamless Future Migration:** Switching or migrating between storage backends later happens **entirely inside this service**.
- **Zero Caller Impact:** Existing `Media ID`s, the store/retrieve interface, temporary link behavior, and all calling services remain completely unchanged regardless of which storage backend is active.

---

### 4.5 Configurable Retention (TTL) & Automatic Cleanup

- **Category-Level Retention Rules (All Config-Driven):**
  - Every media category has its own configurable retention duration (TTL).
  - **v1 Default Retention (Pending Legal Review):**
    - **User Voice Notes:** **30 days**
    - **Generated Voice Replies:** **30 days**
    - **Chart Images:** **No Expiry** (so `Conversation & Pandit Brain Service` only stores the `Media ID` and requests a fresh temporary link whenever resharing is needed)
- **Automatic Background Cleanup:**
  - Runs on a configurable schedule (default: **daily**) to permanently remove files past their configured TTL from the active storage backend.
  - Expired files are no longer retrievable and return the **Expired / Deleted** status code when requested.
- **Manual / On-Demand Deletion:**
  - `Check Media Info` and `Delete Media` remain exposed as admin-ready and future-ready APIs (usable for manual user-data deletion in v1 and self-service deletion post-v1).

---

### 4.6 File Validation & Future Limits

- **No Size Limit in v1:** By default in v1, this service does **not** impose a file-size cap on uploads (individual domain services such as Voice & Speech enforce their own domain limits, like 6 MB for transcription).
- **Limit-Ready by Design:** The service includes configurable per-category **maximum file size limits** and **allowed file format rules** (switched off / unlimited in v1) so Admin can enable them in the future without modifying calling services.
- **Clear Rejection:** When a configured limit or format rule is active and violated, the upload is rejected immediately with *Invalid File / Limit Exceeded* (never silently truncated or corrupted).

---

### 4.7 Standard Status Vocabulary

Every operation returns a clear, standardized status code so calling services can handle outcomes cleanly without guessing:

| Status | Meaning | Expected Caller Action (Outside This Service) |
| :--- | :--- | :--- |
| **Success** | File stored, temporary link issued/extended, info returned, or file deleted. | Proceed normally with the returned `Media ID` or temporary link. |
| **Not Found** | The requested `Media ID` does not exist. | Handle missing media gracefully or alert operations. |
| **Expired / Deleted** | The `Media ID` existed previously, but the file has expired via TTL cleanup or been deleted. | Inform user that old media is no longer available, or regenerate if applicable (e.g., chart image). |
| **Invalid File / Limit Exceeded** | Empty/corrupted file, unsupported category/format, or exceeds an active configured size limit. | Reject input cleanly or inform user politely. |
| **Source Download Failed** | A provided temporary source link (e.g., WhatsApp media link) could not be reached, timed out, or had already expired. | Retry safely or inform the user to resend the media. |
| **Service Disabled** | Media & Storage is manually paused/switched off in configuration. | Apply caller's fallback behavior or pause processing. |
| **Storage Unavailable** | Underlying storage backend (local disk or cloud storage) is temporarily unreachable or full. | Retry safely or alert operations. |

---

### 4.8 Reliability, Usage Visibility & Guardrails

- **Storage Health & Usage Tracking:** Tracks total stored volume, file counts per category, active temporary links, cleanup counts, and storage errors internally so Admin can monitor capacity and costs.
- **Capacity & Error Alerts:** Surfaces alerts to the pluggable operational alert sink (logging/webhook; ready for future Admin dashboards) when storage approaches configured capacity thresholds or when cleanup/storage errors occur.
- **Global Maintenance Toggle:** Admin can pause new writes or toggle maintenance mode cleanly, returning *Service Disabled* to callers.

---

## 5. Explicitly Out of Scope (v1) & Service Boundaries

To keep the Media & Storage Service focused, lightweight, and reusable, the following are **excluded** from v1:

| Excluded Capability | Reason / Where It Belongs |
| :--- | :--- |
| **Legacy / Pre-Migration WhatsApp Audio Fetching** | Out of scope for v1; all new WhatsApp audio is stored through this service at arrival via Messaging Gateway. |
| **Per-User Ownership & Access Authorization Checks** | Not required inside this service in v1; calling services own user-level references. |
| **Exposing Raw Temporary Links Directly to End Users** | Links are strictly for internal service download into local memory; channel delivery belongs to **Messaging Gateway Service**. |
| **Audio/Image Processing, Transcoding, Compression, or Transcription** | Belongs to **Voice & Speech Service** (audio) or **Astrology & Kundli Service** (chart images); this service stores and serves files as given. |
| **Multi-Part Grouping or Conversation Ordering** | Each file gets one `Media ID`; grouping multi-part voice replies belongs to **Conversation & Pandit Brain Service**. |
| **Conversation Meaning, User Profiles, or Chat History** | Belongs to **Conversation & Pandit Brain Service**. |

---

## 6. Configurable Controls (Standalone Defaults + Admin-Ready APIs)

All controls ship with safe defaults so the service runs standalone without an Admin UI, while exposing admin-ready configuration APIs:
- **Temporary Link Base Duration:** Default **5 minutes** (configurable).
- **Active Link Extension Window:** Default **+3 minutes** from the time of a repeat request (configurable).
- **Retention Periods (TTL) per Media Category:** Configure exact expiry durations (or "no expiry") independently per category. *(v1 defaults: **30 days** for User Voice Notes and Generated Voice Replies; **No Expiry** for Chart Images.)*
- **Cleanup Schedule:** Configure how frequently automatic expiry cleanup runs (default: **daily**).
- **Storage Backend Selection:** Configure or switch the underlying storage adapter without affecting callers.
- **Media Categories & Allowed Formats:** Enable new media types and file formats dynamically.
- **Future File Size Limits:** Keep unlimited in v1; configure per-category size caps whenever needed later.
- **Source Link Fetch Settings:** Configure download timeout (default: **30 seconds**) and retry rules when fetching files from external temporary source links.
- **Maintenance Switch & Capacity Alerts:** Toggle service availability and set storage capacity warning thresholds.

---

## 7. Edge Cases & Expected Behavior

1. **Two services ask for the same `Media ID` 4 minutes apart:**
   - At `T = 0:00`, Service A asks for the `Media ID` → receives Link X, valid until `T = 5:00`.
   - At `T = 4:00`, Service B asks for the same `Media ID` → receives the **same Link X**, and its validity is extended to `T = 7:00` (`4:00 + 3 min`).
2. **Two services ask for the same `Media ID` 10 seconds apart:**
   - At `T = 0:00`, Service A gets Link X, valid until `T = 5:00`.
   - At `T = 0:10`, Service B asks for the same `Media ID` → receives the **same Link X**, and its validity **stays `T = 5:00`** (never shortened to `3:10`).
3. **A service tries to download using a link after it expires:**
   - The download is rejected cleanly; the calling service can request the `Media ID` again to receive a fresh 5-minute link (as long as the file itself has not expired).
4. **A service requests a `Media ID` whose retention period (TTL) has passed:**
   - Returns *Expired / Deleted* cleanly rather than a broken link.
5. **Storage backend is migrated to a new storage provider later:**
   - Calling services continue passing the same `Media ID`s and receiving temporary links with zero changes to their code or behavior.
6. **A new media type (e.g., PDF report) is introduced later:**
   - Added via Admin configuration; the calling service stores and retrieves it using the exact same `Store Media` and `Retrieve Temporary Access Link` interface.
7. **Messaging Gateway passes a temporary WhatsApp voice-note link to `Store Media`, but the link has already expired or WhatsApp is unreachable:**
   - Media & Storage fails cleanly within its configured fetch timeout and returns *Source Download Failed* (without saving an empty/corrupt record), allowing the gateway to handle or notify the user gracefully.
8. **Underlying storage runs out of space or becomes temporarily unreachable:**
   - Returns *Storage Unavailable* cleanly to the caller and emits an operational alert to the pluggable alert sink.

---

## 8. Acceptance Criteria (Definition of Done for v1)

- [ ] Any internal microservice can store a file (via **direct upload** or by passing a **temporary source link** to download, receiving a `Media ID`), retrieve a temporary internal link by `Media ID`, check media info, and delete media without knowing how or where files are stored.
- [ ] Temporary links are strictly internal (for calling services to download into local memory, complete their task, and discard immediately) and are never exposed directly to end users.
- [ ] A new request for a `Media ID` issues a single temporary link valid for the configured base duration (default **5 minutes**).
- [ ] Repeat requests for the same `Media ID` while a link is still active return the **same single link** and extend its validity by the configured extension window (default **+3 minutes** from request time) without ever shortening an existing longer expiry.
- [ ] The service uses a pluggable storage adapter so switching storage backends later requires zero changes to any calling service.
- [ ] All media retention periods (TTL) are configurable per category (defaults: **30 days** for User Voice Notes and Generated Voice Replies, **No Expiry** for Chart Images), and expired files are automatically cleaned up **daily**.
- [ ] No file-size limit is enforced in v1, while configurable per-category size limits and new media types can be enabled later via configuration without interface changes.
- [ ] Legacy/pre-migration WhatsApp audio fetching and per-user ownership checks are cleanly excluded from v1.
- [ ] All failure, missing, expired, disabled, and storage-unavailable scenarios return clear standardized status codes.
