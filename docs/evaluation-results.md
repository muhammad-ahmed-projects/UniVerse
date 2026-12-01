# Evaluation Results

Results are recorded here as each module from CLAUDE.md Section 12's testing
table is verified. This feeds the proposal's required Testing & Evaluation
deliverable.

## Person Detection (Phase 1, step 1)

**Module:** `backend/app/ai/prototypes/person_detection.py` — YOLOv8n
(pretrained, COCO weights), person class only, configurable confidence
threshold (default 0.5).

**Test 1 — logic validation on known images** (`ultralytics` bundled
assets, not part of the actual deliverable, just a sanity check before
hardware testing):
- `bus.jpg` (3 visible people): 3/3 detected, confidences 0.83-0.87.
- `zidane.jpg` (2 visible people): 2/2 detected.
- Bounding boxes tight around each person, no false positives on the bus
  or background.

**Test 2 — recorded test clip** (6s, captured from the team's own
webcam, 170 frames, CPU inference):
- Person detected in every sampled frame (frames 0, 20, 40, ..., 160).
- Confidence stable: 0.88-0.89 across sampled frames.
- Bounding box stable (no jitter/drift) across the clip.
- Throughput: 170 frames in 28.4s -> **avg 6.0 FPS end-to-end** (capture +
  inference, CPU only, YOLOv8n).

**Test 3 — live webcam** (80 frames, direct `cv2.VideoCapture(0)`):
- Person detected consistently, confidence up to 0.94.
- Bounding box stable across sampled frames.
- Throughput: 80 frames in 18.5s -> **avg 4.3 FPS end-to-end**; inference-only
  step (model.predict call, excluding frame capture/display overhead)
  measured ~7.5 FPS.

**Notes:**
- All inference above ran on CPU (no GPU used). FPS numbers will improve
  with a GPU or a smaller/quantized model if real-time performance becomes
  a bottleneck once this is wired into the multi-camera backend pipeline.
- Confidence threshold, model weights path, and source (webcam index or
  video file) are all CLI-configurable, not hardcoded, per Section 11's
  coding standards.

**Verdict:** PASS — bounding boxes are stable on both a recorded clip and
live webcam, per Section 12's testing requirement for this module.

## Tracking (Phase 1, step 2)

**Module:** `backend/app/ai/prototypes/tracking.py` — YOLOv8n detection +
Ultralytics' built-in ByteTrack (`model.track(..., persist=True)`), person
class only. Chosen over DeepSORT: no extra appearance-embedding model to
run, since CPU inference is already the bottleneck (~6-7 FPS from the
detection-only prototype); ByteTrack is motion/IoU-based and ships with
`ultralytics` already (auto-installed its one extra dependency, `lap`,
needed for the Hungarian-algorithm assignment).

**Test 1 — recorded test clip** (10s, team's own webcam, 290 frames):
- Single person present throughout. Track ID assigned once (`ID 1`) and
  held for the entire clip — **0 ID switches** across 290 frames.
- Confidence on the tracked box: 0.88 (start) -> 0.94 (end).
- Throughput: 290 frames in 61.5s -> **avg 4.7 FPS end-to-end** (includes
  one-time ~10s auto-install of the `lap` dependency on first run).

**Test 2 — live webcam** (60 frames):
- Same result: single ID (`ID 1`) held for all 60 frames, 0 switches.
- Throughput: 60 frames in 13.5s -> **avg 4.4 FPS end-to-end**.

**Notes:**
- Both tests used a single person in frame (no multi-person or
  occlusion scenario yet) — confirms ID *stability* over time, not
  ID *re-acquisition* after occlusion/exit-reentry. ByteTrack is expected
  to assign a **new** ID if a person fully leaves the frame and re-enters
  (no appearance re-identification) — this is expected behavior, not a
  bug, and should be tested explicitly with multiple people / an
  occlusion scenario before Phase 6's full evaluation pass.
- Tracker config (`bytetrack.yaml` vs `botsort.yaml`), confidence
  threshold, and source are CLI-configurable.

**Verdict:** PASS for ID stability (0 switches on a continuously-visible
person, recorded clip + live webcam). Multi-person/occlusion re-test
recommended before Phase 6.

## Face Recognition (Phase 1, step 3)

**Module:** `backend/app/ai/prototypes/face_recognition.py` — InsightFace
`buffalo_l` (pretrained detection + ArcFace embeddings), cosine similarity
match against a local, gitignored embeddings store
(`app/ai/prototypes/face_db/embeddings.pkl` — biometric data, never
committed), configurable similarity threshold (default 0.45).

**Test 1 — registration + known-face recognition:**
- Registered 1 team member ("Ahmed") by averaging embeddings over 15
  webcam frames.
- Re-ran recognition live on webcam (40 frames, ~1.2 FPS on CPU — face
  detection at 640x640 + embedding is heavier than person detection):
  correctly labeled "Ahmed" every frame a face was visible, similarity
  0.75.

**Test 2 — unknown-face rejection** (2 static images, 4 unregistered
faces total, none in the DB):
- `zidane.jpg`: 2 faces, both correctly labeled "Unknown" (scores 0.10,
  0.06 -- well below the 0.45 threshold).
- `bus.jpg`: 2 of 3 visible faces detected (one obscured by sunglasses/
  angle), both correctly labeled "Unknown" (scores 0.00).
- **4/4 unknown faces correctly rejected.**

**Coverage vs. Section 12's requirement ("3+ registered faces + 2+
unknown"):**
- Unknown-rejection: fully covered (4/4 correct).
- Known-face recognition: only **1 of 3** team members registered so
  far (Khawaja Shees Uddin and Aiman Shahid still need to register) --
  this module is **not fully verified yet**. The checklist item stays
  unchecked until all 3 team members register and a mixed known/unknown
  session is re-run.

**Notes:**
- Registration and the embeddings DB are separate from this test's
  temporary images -- the DB only ever holds explicitly registered team
  members' embeddings, per the proposal's consent-based registration
  requirement.
- Threshold (0.45) is a starting point based on this single test; revisit
  once all 3 team members are registered and a larger true/false match
  rate can be measured.

**Verdict:** PARTIAL PASS -- unknown rejection verified, known-face
recognition verified for 1/3 planned registered faces. Re-test with all
3 team members before marking this module done.

## Restricted-Area (ROI) + Loitering (Phase 1, step 4)

**Module:** `backend/app/ai/prototypes/roi_loitering.py` — YOLOv8n +
ByteTrack (reused from step 2), ROI as a configurable fractional rectangle,
per-track-ID state machine for entry/exit and loiter duration. Alerts fire
once per transition (entry, loiter-threshold-crossed), not every frame.

**Test setup:** 12s webcam clip, 350 frames, one person present throughout.

**Test A — ROI covering the person's position, 3s loiter threshold:**
- `ROI_ENTRY` fired once at frame 0 (person already inside ROI at clip
  start).
- `LOITERING` fired once at frame 20, reported duration 3.1s (correct,
  just past the 3.0s threshold).
- No repeat/duplicate alerts for the remaining 330 frames despite the
  person staying inside the ROI the whole time — confirms the
  single-fire-per-transition logic works.
- Visual check (`frame_0030.png`): ROI rectangle and "restricted area"
  label render correctly; tracked box turns red (inside) vs. green
  (outside); `ID 1` label stable.
- Throughput: 350 frames in 55.1s -> avg 6.3 FPS (YOLO + ByteTrack + ROI
  check, CPU).

**Test B — negative control, ROI in an empty corner (no overlap with the
person), same clip:**
- **0 alerts fired** across all 350 frames — confirms no false triggers
  from a person moving near, but not inside, a restricted zone.

**Verdict:** PASS — entry alert fires once on transition, loitering alert
fires once past threshold, no alert spam, no false positive when the
person never enters the configured zone. Matches Section 12's requirement
("alert fires on entry, not on false triggers from nearby movement";
"loitering alert fires once, not repeatedly spammed").

## Camera Tamper Detection (Phase 1, step 6)

**Module:** `backend/app/ai/prototypes/tamper_detection.py` — rule-based
(brightness, Laplacian-variance sharpness, frame-to-frame diff) against an
EMA-smoothed rolling baseline, state-transition-based alerting (no
trained model).

**Test setup:** 20s/591-frame webcam clip. Manual actions performed partway
through the clip: cover the lens fully with a hand, then move/wave the
hand near the lens, then hold.

**Results (state-change log):**
- Frames 0-465: `normal` throughout (baseline capture window).
- Frame 470: `normal -> moved` — triggered by the frame-diff spike as the
  hand entered frame fast. Correctly fires on the motion-threshold rule,
  but this is motion *near* the camera, not the camera itself being
  physically relocated — see limitation below.
- Frame 475/480: `-> covered` — brightness 44.5 (baseline ~130), sharpness
  8.6 (baseline ~58), frame visually solid dark red (hand fully over
  lens). **Correct, clean match for the "covered" test case.**
- Frame 507 onward: `-> defocused` — brightness back near baseline (~70-80)
  but sharpness collapsed (1-2.3). Visually this is a hand/finger very
  close to (not fully blocking) the lens, not a true optical defocus.
  State stayed `defocused` through the end of the clip (hand not fully
  withdrawn before recording stopped).

**Verdict:** PARTIAL PASS.
- `covered`: confirmed correct, clean signal.
- `moved`: the motion/frame-diff rule fired correctly for fast nearby
  motion, but this isn't the same test as physically relocating the
  camera itself (e.g. knocking it, tilting the mount) — needs a retest
  where the whole camera is moved, not just a hand waved in front of it.
- `defocused`: fired, but the triggering condition (hand very close to,
  not fully covering, the lens) overlaps with "covered" rather than
  testing true lens defocus. The team's webcam has no manual focus
  control, so a true optical-defocus test isn't currently reproducible;
  close-approach blur is being used as a practical proxy in the mock
  environment, consistent with the proposal's "tuned in the mock
  environment" methodology, but this should be called out rather than
  silently treated as equivalent to real defocus.
- **Not checked off in CLAUDE.md Section 14 yet** — retest `moved` with
  an actual camera reposition before marking this module done.

## Camera Health Monitoring (Phase 1, step 7)

**Module:** `backend/app/ai/prototypes/camera_health.py` — read-success
timeout-based online/offline state machine; immediate offline if the
source never opens.

**Test 1 — never opens** (`--source 99`, invalid camera index):
- Status reported `offline` at `t=0.0s`, immediately, no hang. Correct.

**Test 2 — feed loss / disconnect** (video file source, so the stream
ends partway — a practical stand-in for an unplugged/disconnected camera
without needing to physically unplug hardware mid-test; `--timeout 1.0`):
- Status `online` at `t=0.0s` (first frames read successfully).
- Once the file's frames were exhausted, status flipped to `OFFLINE` at
  `t=1.8s` — 0.8s after the 1.0s configured timeout, consistent with the
  ~0.1s poll interval while reads are failing. Correctly detected within
  a reasonable time per Section 12's requirement.

**Verdict:** PASS — both the "never connects" and "feed loss/disconnect"
paths are correctly detected, with offline status reported promptly
(immediately, and ~1.8s after a 1.0s configured timeout respectively).
Timeout is CLI-configurable (`--timeout`), not hardcoded.

## Backend API: Auth / RBAC (Phase 3, step 1)

**Module:** `app/api/auth.py`, `app/api/deps.py`, `app/core/security.py` —
JWT-based auth (PyJWT, HS256, 8h expiry), bcrypt password hashing via
passlib, role-based access control (`admin` / `security_operator`).

**Tests (curl against a local uvicorn instance, port 8010):**
- Login happy path (seeded `admin`/`admin123`): 200, valid JWT returned.
- Login with wrong password: 401.
- Login with nonexistent username: 401.
- `GET /auth/me` with valid token: 200, correct user data returned.
- `GET /auth/me` with no token: 401.
- `GET /auth/me` with a garbage/malformed token: 401.
- `POST /auth/register` as `security_operator` role: **403** — RBAC
  correctly blocks a non-admin from creating accounts.
- `POST /auth/register` as `admin`: **201**, user created.
- `POST /auth/register` with a duplicate username: 400.
- `POST /auth/register` with a password under the 8-char minimum: 422
  (Pydantic validation, rejected before it reaches business logic).

**Verdict:** PASS — happy path and invalid-input cases both return the
correct status codes; RBAC actually restricts the `/auth/register`
endpoint by role, not just by hiding a UI button, per Section 12's
explicit requirement ("Confirm admin vs. security-operator roles
actually restrict access, not just hide UI elements").

## Backend API: CRUD + Alert/Incident Flow (Phase 3, step 2)

**Modules:** `app/api/cameras.py`, `app/api/people.py`, `app/api/alerts.py`,
`app/api/incidents.py`.

**Cameras** (curl, port 8010):
- List (operator token): 200, returns seeded cameras.
- List with no auth token: 401.
- Create as `security_operator`: 403 (admin-only, RBAC enforced).
- Create as `admin`: 201.
- Create with empty `name`: 422 (Pydantic `min_length=1`).
- Get nonexistent camera id: 404.

**People:**
- Create as `security_operator`: 403.
- Create as `admin`: 201.
- List: 200, returns the created record.
- Create with empty `name`: 422.

**Alerts + Incidents (full review flow):**
- Create alert with a nonexistent `camera_id`: 400 (checked against the
  DB before insert, not a raw FK constraint error).
- Create alert with an invalid `priority` ("urgent"): 400.
- Create alert happy path (`loitering`, camera 1): 201.
- List alerts filtered by `camera_id`: 200, returns only that camera's
  alerts.
- Create incident from that alert (`source_alert_id`): 201, alert's
  `incident_id` is set — confirms the human-review-promotes-alert flow
  from Section 11's privacy requirement.
- Create a second incident pointing at the same, already-linked alert:
  400 ("already linked to an incident").
- `PATCH /incidents/{id}/acknowledge`: 200, `status` -> `acknowledged`,
  `acknowledged_by`/`acknowledged_at` set to the current admin user.
- Acknowledge again (already acknowledged): 400.
- `PATCH /incidents/{id}/resolve`: 200, `status` -> `resolved`,
  `resolved_by`/`resolved_at` set.
- Resolve again (already resolved): 400.
- List incidents filtered `status=resolved`: 200, returns the resolved
  incident.

**Verdict:** PASS — all CRUD endpoints enforce RBAC correctly (admin-only
writes on cameras/people), reject invalid input with 400/422 rather than
raw DB errors, and the alert -> incident -> acknowledge -> resolve chain
works end-to-end with correct state transitions and double-action guards.

## WebSocket Real-Time Alerts (Phase 3, step 4)

**Module:** `app/services/ws_manager.py` (in-memory connection registry,
single-process), `app/api/ws.py` (`GET /ws/alerts?token=...`, JWT-gated).
Broadcasts fire on: new alert created, camera status changed, incident
acknowledged/resolved.

**Test 1 — live delivery:** connected a WS client with a valid admin
token, then created an alert via the REST API from a second connection.
The WS client received the new alert's full payload (id, camera_id,
alert_type, priority, message, triggered_at) within the test's 5s
timeout, with no polling/refresh involved.

**Test 2 — auth rejection:** connecting with an invalid/garbage token
was rejected at the handshake (HTTP 403, connection never accepted).

**Verdict:** PASS — dashboard-side clients receive new alerts in real
time without a page refresh, matching Section 12's requirement exactly;
invalid tokens are rejected before the connection is accepted.

## Frontend Dashboard (Phase 4)

**Pages built on TailAdmin, wired to the real backend (not mock data):**
`/signin` (real JWT login), `/cameras`, `/surveillance-alerts`,
`/incidents`, `/people`. Auth state via a React context
(`src/contexts/auth-context.tsx`) backed by `localStorage`; all routes
under `AppLayout` are behind a `ProtectedRoute` that redirects to
`/signin` when logged out. API calls isolated in `src/services/`
(never inline `fetch` in components), live updates via
`src/hooks/use-alerts-socket.ts`.

**Test method:** headless Chrome driven directly over the Chrome
DevTools Protocol (no browser-automation tool was available in this
environment, so a raw CDP WebSocket client was scripted) against the
real Vite dev server and FastAPI backend together.

**Results:**
- Sign-in form renders, accepts `admin`/`admin123`, redirects to `/`
  on success. `ProtectedRoute` confirmed working (unauthenticated
  requests for any dashboard route redirect to `/signin`).
- `/cameras`: renders the real seeded cameras (`Test Camera 1`,
  `Test Camera 2`) from the database, with status badges and an
  admin-only "Add Camera" dialog.
- `/surveillance-alerts`: renders real alerts created earlier via the
  API (including one already linked to an incident, correctly shown as
  "incident created" instead of the promote button).
- `/incidents`: renders the real incident from earlier testing,
  correctly showing status `resolved` and "Done" (no stray
  acknowledge/resolve buttons on a closed incident).
- `/people`: renders the real registered person ("Ahmed") with an
  admin-only "Register Person" dialog.
- Zero console errors or uncaught exceptions captured via CDP
  (`Runtime.exceptionThrown` / `Runtime.consoleAPICalled`) during the
  full login -> cameras -> alerts -> incidents -> people walkthrough.
- `npm run build` (`tsc -b && vite build`) passes with zero type
  errors across all new/modified files.

**Known gaps (not yet done, explicitly deferred):**
- Settings page (ROI/loitering threshold/tamper sensitivity configurable
  from the UI) — not built yet; these are still argparse CLI flags on
  the Phase 1 AI scripts, not persisted backend settings, so there is
  nothing real yet for a settings UI to control.
- Live WebSocket update *inside the browser* (new alert appearing
  without a refresh while a human is looking at the page) was verified
  at the backend level (see the WebSocket section above) but not
  re-verified end-to-end through the actual rendered dashboard in this
  pass -- the frontend hook (`use-alerts-socket.ts`) prepends/patches
  state on `alert`/`camera_status`/`incident_update` messages the same
  way the backend test proved those messages arrive, but a dedicated
  two-browser-tab test is still worth doing before Phase 6.

**Verdict:** PASS for what was built and tested -- a real, backend-wired
dashboard a supervisor can click through (not a mockup), covering
sections 1-5 of Phase 4's plan.

## Settings Page + Dashboard Cleanup (Phase 4, step 6 + polish)

**Backend:** new `camera_settings` table (one row per camera, migration
`a7a79d74c895`) holding ROI rectangle (x1/y1/x2/y2 fractions),
loitering threshold, and the 3 tamper-sensitivity ratios used by
`roi_loitering.py` and `tamper_detection.py`'s CLI flags.
`GET /cameras/{id}/settings` creates a default row on first read;
`PUT` is admin-only and validates `roi_x1 < roi_x2` / `roi_y1 < roi_y2`
(422 on violation), consistent with the "configurable rules, not
hardcoded" standard in Section 11.

**Tests (curl):**
- `GET` on a camera with no settings yet: 200, returns defaults and
  persists them.
- `PUT` as `security_operator`: 403.
- `PUT` as `admin` with valid values: 200, values persisted (re-`GET`
  confirms).
- `PUT` with `roi_x1 > roi_x2`: 422 (model validator catches inverted
  ROI before it's saved).
- `GET`/`PUT` on a nonexistent camera id: 404.

**Frontend:** new `/settings` page -- camera picker + a form for all 9
thresholds, admin-only edit (operators see the form read-only via a
disabled `<fieldset>`, not just a hidden button). Verified via the same
headless-Chrome/CDP method as the rest of Phase 4: loads real saved
values, camera picker shows the camera's name (fixed a first pass where
it rendered the raw id instead, via `SelectValue`'s render-prop
pattern), zero console errors.

**Dashboard cleanup** (explicit request: keep what the project needs
now or later, remove everything else so the dashboard reads clean for
a supervisor demo):
- Removed from nav + routes: Calendar, Profile, Forms, Tables, Charts
  (bar/line demo), UI Elements showcase (alerts/avatars/badges/
  buttons/images/videos), Blank page, Sign Up (registration is
  admin-only via the API, there's no self-service signup flow to link
  to), and the sidebar's "Purchase Plan" TailAdmin upsell widget.
- Replaced the Ecommerce demo homepage with a real Overview page
  (stat cards + recent alerts, wired to the actual API).
- Replaced the notification bell's hardcoded fake "team activity" data
  (people commenting on fake projects) with real recent alerts, since
  showing fabricated activity data in a security-system demo would be
  actively misleading.
- Bundle size dropped from ~2.73 MB to ~810 KB (gzip ~799 KB -> ~249 KB)
  as a side effect of removing ~400 unused modules -- a signal the
  cleanup actually removed dead code, not just hid it.

**Verdict:** PASS. Phase 4 is now fully done (all 6 steps), and the
dashboard only contains pages that map to an actual project requirement
or a already-built feature.

## Phase 3 step 3 — Wire Phase 1 AI scripts into backend (2026-11-17)

**What changed:** `roi_loitering.py` and `tamper_detection.py` previously
only read thresholds from CLI flags and printed alerts to console. Added
`backend/app/ai/prototypes/backend_client.py` (a thin `requests`-based
client: login once, `GET /cameras/{id}/settings`, `POST /alerts`) and an
optional `--camera-id` flag on both scripts. When `--camera-id` is given
(plus `--api-username`/`--api-password` or the `UNIVERSE_API_USERNAME`/
`UNIVERSE_API_PASSWORD` env vars), each script fetches its ROI/loiter/
tamper thresholds from the real `camera_settings` table at startup
instead of CLI defaults, and POSTs a real alert to `/alerts` (through the
same validated endpoint the dashboard uses, so the existing camera_id/
priority checks and the WebSocket broadcast all fire normally) in
addition to the existing console print. Without `--camera-id`, both
scripts behave exactly as before (CLI-only, console-only) -- this was
checked explicitly so the existing Phase 1 standalone test results above
stay valid.

**How tested:**
1. Direct `backend_client.py` test: logged in as `operator`, fetched
   camera 1's settings (returned the real saved values from the Settings
   page test: `roi=0.2,0.1,0.9,0.9`, `loiter_seconds=8.0`, `tamper_motion_
   threshold=30.0`, etc. -- confirming it reads live DB state, not
   defaults), then POSTed a test alert (`TEST_INTEGRATION`, id 3) and
   confirmed it via a separate `GET /alerts?camera_id=1` call (persisted,
   not just an echoed response).
2. `roi_loitering.py --source 0 --camera-id 1 --headless --max-frames 20`:
   printed `Loaded settings from backend for camera 1: roi=0.2,0.1,0.9,0.9
   loiter_seconds=8.0` (matches step 1's values), fired a real `ROI_ENTRY`
   alert on frame 0, confirmed as alert id 4 in the DB afterward with the
   correct `camera_id`, `alert_type`, `priority`, and `message`.
3. `tamper_detection.py --source 0 --camera-id 1 --headless --max-frames
   15`: printed `Loaded tamper thresholds from backend for camera 1:
   motion=30.0 covered_brightness=0.4 covered_sharpness=0.3 defocus_
   sharpness=0.35` (matches saved settings), ran cleanly with 0 state
   changes (camera was in its normal resting state, as expected --
   confirms the settings-load and run path don't crash, but did not
   itself re-exercise a tamper state transition through this new code
   path; the POST-alert mechanism itself is already proven generically by
   steps 1-2 since both scripts call the identical `client.post_alert`
   method).
4. Backward-compat check: `roi_loitering.py --source 0 --headless
   --max-frames 10` (no `--camera-id`) printed no "Loaded settings" line
   and made no backend calls -- confirms standalone CLI-only mode, used
   for all of Phase 1's original evaluation above, is unchanged.

**Verdict:** PASS for the wiring itself (settings read from DB, alerts
written to DB via the real API, backward compatibility preserved).
**Not yet exercised:** a live tamper state transition (cover/move/
defocus) through the new `--camera-id` path specifically -- only the
settings-load and no-crash path was confirmed for `tamper_detection.py`
in this session. Should be re-confirmed the next time the team does a
physical tamper retest (see the still-open Phase 1 step 6 item below).

## Phase 5 — Full-pipeline integration (2026-11-17)

**What was tested:** the complete chain from CLAUDE.md Phase 5 step 1 --
camera -> AI detection -> alert -> DB -> WebSocket -> dashboard ->
operator acknowledges/resolves -- with no manual DB edits anywhere, and
every step going through real code (not mocked or faked).

**Method:** a headless Chrome tab (driven over the raw Chrome DevTools
Protocol -- no browser-automation MCP tool is available in this
environment, see the note under "Phase 4 step 6" above) logged in as
`operator` and opened the real `/surveillance-alerts` page, left running.
While that tab stayed open (no reload), `roi_loitering.py --source 0
--camera-id 1 --headless --max-frames 15 --api-username operator
--api-password operator123` was run against the real webcam in a
separate process.

**Result, step by step:**
1. Baseline: 4 alert rows on the page before the script ran.
2. Script fired a real `ROI_ENTRY` alert (person detected in the
   configured ROI, frame 0) and POSTed it to the backend via
   `backend_client.py` (Phase 3 step 3's wiring).
3. Without any page refresh, the open browser tab's row count went to
   5 and the new row's text matched the just-fired alert exactly
   (`ROI_ENTRY`, camera #1, "Person (track 1) entered restricted area")
   -- confirms the WebSocket push reached the live rendered dashboard,
   not just the backend-level WS test done earlier.
4. Clicked that row's "Create Incident" button (real UI click, not an
   API call from the test script) -> incident created.
5. Navigated to `/incidents`: the new incident showed `status: open`.
6. Clicked "Acknowledge" -> row updated to `status: acknowledged`
   (UI-driven, via `PATCH /incidents/{id}/acknowledge`).
7. Clicked "Resolve" -> row updated to `status: resolved`, action
   column showed "Done".
8. Verified independently via a plain `GET /incidents` API call
   afterward (not through the test UI): incident id 3 --
   `status: "resolved"`, `acknowledged_by: 2`, `resolved_by: 2` (the
   operator's user id), `acknowledged_at` before `resolved_at`,
   `updated_at` matching the resolve timestamp. No row was ever touched
   directly in the database.
9. Zero `Runtime.exceptionThrown` or console error/warning events
   captured across the whole flow.

**Verdict:** PASS. The full Phase 5 step 1 pipeline runs end-to-end
through real code with no manual DB edits. This also closes the
previously-open "dedicated live-WebSocket-in-browser test" item from the
Phase 4 section above -- the alert delivery was observed live in an
actual rendered dashboard tab, not just at the backend level.

**Not yet done (Phase 5 step 2 / Phase 6):** this was a single clean
run with one person/track in frame. No FPS/accuracy numbers were
collected here -- that is Phase 6's job and still needs the team's
physical mock-camera setup.

## Phase 5 step 2 — Concurrency + a real timing bug found and fixed (2026-11-17)

**Concurrency test:** 20 concurrent `POST /alerts` requests fired from
20 threads (alternating `camera_id` 1/2) against the running backend.
Result: 20/20 succeeded, 20 unique alert ids (no collisions), zero
errors -- the alert-creation path is safe under concurrent load, no
race condition or lost-write found.

**Timing bug found:** every single HTTP call to the backend (GET or
POST, concurrent or not) was taking a flat ~2.0s, regardless of what
the endpoint did -- including `GET /cameras`, which does nothing slow.
Root cause: `backend_client.py` (and the frontend's `.env`) pointed at
`http://localhost:8000`; on this Windows machine, resolving `localhost`
tries the IPv6 address (`::1`) first, which the backend isn't listening
on (confirmed via `netstat`: only `127.0.0.1:8000`, no `::1:8000`), so
every connection attempt waits out an IPv6 connect timeout (~2s) before
falling back to IPv4. This is exactly the kind of cross-module timing
bug Phase 5 step 2 exists to catch -- it only shows up once something
is actually calling the running backend over the network, not in any
single-module test.

**Fix:** changed the default `--api-base` in `backend_client.py`, and
`VITE_API_BASE_URL`/`VITE_WS_BASE_URL` in `frontend/.env` +
`.env.example`, from `localhost` to `127.0.0.1`. Re-measured: 3
sequential `POST /alerts` calls dropped from ~2.03-2.05s each to
0.004-0.011s each (roughly 200-400x faster). This directly matters for
the "processing latency" metric Phase 6 needs to measure -- without
this fix, every AI-script-generated alert would have carried a ~2s
artificial delay that has nothing to do with detection, tracking, or
the database.

**Note:** `frontend/.env` is gitignored (not committed); the running
frontend dev server needs a restart to pick up the new value, which was
left for the user to do since they have it open and were actively
testing it themselves this session.

**Verdict:** PASS for concurrency safety. Real bug found and fixed for
latency.

## Phase 6 — Testing & Evaluation: Section 12 table consolidated (2026-11-17)

CLAUDE.md Section 12's testing table requires every module to be
verified a specific way before it's "done." Most rows were already
tested individually in the sections above; this pulls them into one
place, exactly as Phase 6 step 1 asks for, and is honest about which
rows are not actually closed yet.

| Module | Required check | Status |
|---|---|---|
| Person detection | Recorded clip + live webcam, stable boxes, FPS | **PASS** -- see "Person Detection" above: ~6 FPS (clip), ~4.3 FPS (live webcam), CPU, YOLOv8n |
| Tracking | IDs stay consistent across frames, count ID switches | **PASS** for single continuously-visible person (0 ID switches). **Not done:** multi-person/occlusion re-acquisition case -- needs the team physically present |
| Face recognition | 3+ registered + 2+ unknown faces, true/false match rate | **BLOCKED** -- only 1/3 team members registered (Ahmed). Unknown-rejection alone is PASS (4/4). Needs Khawaja + Aiman to register their faces |
| Loitering detection | Alert fires once past threshold, not spammed | **PASS** -- see "ROI + Loitering" above: fired once at 3.1s on a 3s threshold |
| Restricted-area (ROI) | Alert fires on entry, no false triggers from nearby movement | **PASS** -- 0 false triggers in the negative-control test |
| Camera tamper detection | Cover/move/defocus each trigger the right alert type | **PARTIAL** -- `covered` is clean. `moved`/`defocused` were triggered by hand motion near the lens, not a true reposition/optical defocus. **BLOCKED** on a physical camera-reposition retest |
| Camera health monitoring | Offline detected within a reasonable time after disconnect | **PASS** -- never-opens at t=0.0s, feed-loss ~1.8s after a 1.0s timeout |
| Backend API endpoints | Postman-style happy path + invalid input, before frontend | **PASS** -- see "Backend API" sections: auth, CRUD, alert/incident flow all tested via curl (200/400/401/403/404 as expected) |
| WebSocket alerts | Dashboard receives a new alert live, no refresh | **PASS** -- confirmed twice: backend-level WS test, and the real rendered-dashboard case in the Phase 5 full-pipeline test above |
| Auth / RBAC | Admin vs. operator roles actually restrict access, not just hide UI | **PASS** -- admin-only writes return 403 for operator at the API layer (see "Backend API: Auth / RBAC" above), not just a hidden button |
| Full integration | camera -> detection -> alert -> dashboard -> acknowledge/resolve, no manual DB edits | **PASS** -- see "Phase 5 -- Full-pipeline integration" above |

**9 of 11 rows: PASS.** 1 row PARTIAL (tamper). 1 row BLOCKED (face
recognition, only 1/3 registered). Both remaining gaps need physical
team presence (Khawaja/Aiman registering their faces; the camera itself
being physically moved for a clean tamper retest) and cannot be closed
solo.

**Still entirely outstanding for Phase 6** (needs the team's physical
mock-environment, not just the above table): a controlled multi-scenario
accuracy pass (varying lighting, distance, occlusion) with
precision/recall/F1 numbers written up, rather than the single-run
pass/fail checks above.

## Full-codebase audit against CLAUDE.md Section 11 (2026-11-18)

Re-checked every phase from Phase 0 against the coding standards, then
fixed what didn't hold up. Every fix below was re-verified, not just
written.

**Bugs and security issues found and fixed**

| Finding | Impact | Fix |
|---|---|---|
| `JWT_SECRET` in the dev `.env` was 25 bytes (HS256 needs 32+, RFC 7518) | Weaker token signing | Rotated to a 64-hex secret; API now refuses to start with a short secret |
| `async def` routes doing blocking SQLAlchemy calls (alerts, incidents, cameras) | One slow query stalls every request and every WebSocket | Routes are now sync `def` (FastAPI threadpool); broadcasts via `BackgroundTasks` |
| Acknowledge/resolve/promote had check-then-write races | Two operators could both act on one incident/alert | Row locks (`SELECT ... FOR UPDATE`) |
| `/incidents/{id}/resolve` allowed skipping acknowledgement | Broke the documented `open -> acknowledged -> resolved` flow | Server enforces acknowledge first |
| A source alert could be promoted onto a different camera's incident | Inconsistent incident data | 400 on camera mismatch |
| WebSocket accepted tokens of deactivated/deleted users | Revoked users kept receiving live alerts | Handshake checks the user is active |
| RTSP passwords (`rtsp://user:pass@...`) returned by the cameras API | Camera credentials visible to every operator | Masked in all responses |
| `GET /alerts`, `/incidents` returned every row ever | Unbounded responses as alerts accumulate | `limit`/`offset` (default 100, max 500); new `/dashboard/summary` for counts |
| AI scripts' JWT expires after 8h | Unattended detection would silently stop posting alerts | Client re-logs in on 401 |
| A backend restart/network blip raised inside the detection loop | Detection process crashed | Mid-loop API failures are logged, loop continues |
| `camera_health.py` not wired to the backend | "Cameras online" on the dashboard never changed | New `POST /cameras/{id}/heartbeat`; script reports status, raises `CAMERA_OFFLINE`/`CAMERA_ONLINE`, retries dead sources |
| `face_recognition.py` not wired to the backend | Unknown people never produced an alert | `UNKNOWN_FACE` alert with a cooldown |
| Dashboard: user menu "Edit profile / Account settings / Support" linked to the removed `/profile` route | 404 on click | Removed |
| Dashboard: expired/invalid token left every page showing raw API errors | No way back to login without clearing storage | Any 401 logs out and returns to sign-in |
| Dashboard: WebSocket retried an invalid token every 3s forever | Endless 403 loop (seen live in the backend log from an open tab after the secret rotation) | Exponential backoff (1s to 30s) and an HTTP session re-check that logs the user out |
| Dashboard: each component opened its own WebSocket | Multiple sockets per tab | One shared socket per tab |
| Dashboard: Overview/notification bell turned API errors into "0"/"No alerts" | Misleading numbers | Explicit error states |
| Dashboard: People page had no remove action | Phase 4 step 5 asks for add/remove | Admin-only Remove with confirmation |
| Sign-in: placeholder hinted the `admin` username; login always went to `/` | Minor info leak; lost deep links | Neutral placeholder; returns to the page originally requested |
| Leftover TailAdmin branding (logos, page titles, sign-in tagline, 404 footer, stock avatar photo) | Template branding in a supervisor demo | UniVerse logo/favicon/titles; initials avatar |
| 187 unreachable demo source files and 109 unused images | Dead code | Removed (`components/ui/` primitives kept for future pages) |
| Pydantic v1-style `class Config` in 6 schemas | Deprecation warnings, breaks on Pydantic v3 | `model_config = ConfigDict(...)` |

**New verification tooling**
- Backend test suite (`backend/tests`, 28 tests, runs against a separate
  `universe_test` database): auth, RBAC on every admin-only route,
  validation (422/400/404), the full alert -> incident -> acknowledge ->
  resolve flow and its guards, heartbeat, credential masking, dashboard
  summary, WebSocket delivery and rejection. **Result: 28/28 pass.**
- `ruff` lint + format config (`backend/pyproject.toml`); **clean**.
- Frontend: `npm run build` clean; `oxlint` + `eslint` 0 errors (one
  remaining warning is the standard provider-plus-hook export pattern in
  `auth-context.tsx`).
- Headless-Chrome E2E script (28 checks) covering branding, sign-in
  redirects, user menu, single shared WebSocket across navigation, live
  camera online status from `camera_health.py`, live `CAMERA_OFFLINE`
  alert, promote/acknowledge/resolve with resolve hidden until
  acknowledged, operator read-only settings, people add/remove, readable
  validation errors, session expiry, 404 branding. **Result: 28/28 pass,
  no unexpected console errors.** Separately confirmed: with an invalid
  token, a backend restart drops the socket and the tab returns to
  sign-in on its own.
- Regression run of all AI scripts after the refactor: person detection,
  tracking, ROI/loitering and tamper (both reading live settings), face
  recognition and camera health all run cleanly against the webcam.

**Not verified in this audit (needs a person/physical setup):** an
`UNKNOWN_FACE` alert end-to-end (no face was in front of the webcam
during the run) and `CAMERA_ONLINE` after a real unplug/replug. The code
path for both is the same `post_alert` call already verified for other
alert types.

## Live View, evidence images, dashboard face registration (2026-11-18)

Three features the team asked for: every camera's live feed on the
dashboard, photos attached to each alert/incident, and registering a
person's face from the dashboard instead of the command line. Design and
data flow are in `/docs/architecture.md` ("Live view", "Evidence images",
"Face registration and recognition").

**Schema:** migration `b3c1d9e4f2a7` adds `alert_images`,
`face_embeddings.image_file`, `people.last_seen_at`/`last_seen_camera_id`,
`camera_settings.face_match_threshold` and the `AI_SERVICE` user role, and
drops the never-used `alerts.evidence_path`. Verified on a throwaway
database: upgrade, seed, downgrade, upgrade again, seed again, and
`alembic check` (no drift) all succeed. The seed now also creates the
`ai_service` account the AI scripts log in with.

**Backend tests (pytest):** 51/51 pass (28 existing + 23 new).
- Live frames: frame reaches a subscribed `/ws/stream` viewer; a new
  viewer gets the current frame immediately; wrong content type (415),
  oversize (413), non-JPEG (422), unknown camera (404), bad `source`
  (422), no token (401); a second script can't take over a live camera
  (409) until the first goes quiet; a detection script takes over from
  `camera_health`, not the other way round; malformed subscribe messages
  don't break the socket; bad WebSocket token rejected.
- Evidence: upload, list (on alerts and on the promoted incident,
  including images that arrive after promotion), download, `alert_image`
  broadcast; invalid/empty image (422), unknown alert (404), no token
  (401), 10-image cap (409), image requested under the wrong alert (404);
  retention deletes expired rows and files plus orphaned files, keeps
  recent orphans (an upload may be mid-commit), and keeps everything when
  set to 0 days.
- Faces (with a fake encoder, so tests don't load the model): register
  end to end; no face / several faces / too-small face rejected with a
  clear message; non-image and unknown person rejected; photos and
  thumbnails admin-only (operator and ai_service get 403); embeddings
  readable by admin and ai_service, not operator; deleting a sample or a
  person removes the thumbnail files; inactive people aren't matched;
  sightings update "last seen", broadcast `person_seen`, validate camera
  and similarity, and are refused for operators.
- Settings: `face_match_threshold` default 0.45, saved and re-read, and
  values outside 0.2-0.9 rejected.

**Real face model through the API** (InsightFace buffalo_l, script in the
session scratchpad): 11/11 checks pass.
- A 6-person group photo is rejected: "Found 6 faces in the photo" (first
  call 9-13 s including model load).
- A tightly cropped 112x112 face photo was first rejected ("No face
  found"): the detector needs some context around a face. **Fixed**: the
  encoder now retries with a border around the image, and the same photo
  is accepted. A JPEG thumbnail is served, and `ai_service` sees the
  512-d embedding while the operator gets 403.
- `face_recognition.py --camera-id 1` on a test video (registered face,
  then a group of unregistered faces): the registered person's "last
  seen" is set to camera 1, `UNKNOWN_FACE` alerts are raised with evidence
  images (annotated "Unknown" boxes), live frames reach `/ws/stream`, and
  the script exits cleanly.
- **Performance (CPU only):** about 1.0 FPS with one face in view and
  0.4 FPS with six faces. Face recognition is the slowest script; its live
  view updates accordingly.

**Dashboard E2E (headless Chrome, real webcam):** 27/27 checks pass, no
console errors.
- Live View: a tile per camera, "No live feed" before any script runs;
  with `roi_loitering.py --source 0 --camera-id 1` running, camera 1 shows
  the real webcam (640 px frames with the ROI box) with a LIVE label, the
  image keeps updating, camera 2 stays "No live feed", the tile opens a
  large view, and the tile switches to "Feed stopped" after the script
  exits.
- Evidence: the webcam run raised a real `LOITERING` alert, and its 3
  evidence photos appeared as thumbnails; the viewer opens full size and
  pages between images. Promoting the alert gives the incident the same
  evidence.
- Face registration: Next stays disabled until the consent box is
  ticked, registration goes straight to the photos step, an uploaded
  single-face photo is accepted with a thumbnail, the group photo is
  rejected with "Found 6 faces", the browser camera preview starts (Chrome
  fake camera) and a captured photo is sent and checked ("No face found",
  correct for the fake camera's test pattern), the table shows "1 photo",
  the camera is released when the dialog closes, and removing the person
  deletes their photos.
- Settings shows the new Face Recognition > Match threshold field.
- Regression: the earlier 30-check audit E2E still passes 30/30 (updated
  for the new consent step).

**Not verified yet (needs the team):** recognizing a real team member
live from photos registered on the dashboard. The test used InsightFace's
sample photos, not a live person. This is the same blocker as the face
recognition item in Section 12 (3+ registered team members).

## Camera monitoring from the dashboard, camera edit/delete (2026-11-18)

Before this, a camera only went online when someone started an AI script
in a terminal, and the dashboard had no way to edit or delete a camera.
Now an admin opens **Monitoring** on a camera (Cameras page or a Live
View tile), picks the analyses, and the API launches them as separate
processes (`services/camera_runner.py`). The dialog shows the live video,
what is running, and the scripts' output. Every script now reports the
camera online while frames flow. Design: `/docs/architecture.md`.

**Backend tests:** 59/59 pass (51 + 8 new, using tiny fake processes so
tests never load a model or open a camera):
- Start, then watch the output arrive in the log, then list, then stop:
  the camera becomes `unknown` and the script is marked
  `stopped_by_user`.
- A webcam source refuses two analyses (409). An IP camera runs two; a
  second start while running is refused (409). The RTSP password is
  masked in the log.
- Start/stop is admin-only (operator 403); viewing is allowed.
- Validation: empty list, unknown script name, and duplicates give 422;
  an unknown camera gives 404.
- A script that dies on its own (exit 3, "Could not open source")
  broadcasts `camera_runner` + `camera_status: offline` and keeps its
  exit code and log.
- Deleting a camera kills its processes.
- `PUT /cameras/{id}` rejects a masked (`:***@`) stream source, so an
  unchanged edit form can't overwrite the real password.

**Dashboard E2E (headless Chrome, real webcam + real YOLO):** 30/30
checks pass, no console errors.
- Camera rows have Monitoring/Edit/Delete. For the webcam camera,
  people/ROI is preselected and only one analysis can be ticked.
- Start: a toast confirms it, script output appears ("Loaded settings
  from backend for camera 1", then a real `ROI_ENTRY` alert line), and
  the live video shows inside the dialog. The camera turns **online** by
  itself, and the table shows "running · People, restricted area &
  loitering". The Live View tile is live with a running badge, and
  clicking it opens the same dialog.
- Stop: a toast confirms it, the dialog offers Start again, and the
  camera status becomes `unknown`.
- A camera with source `99` (no such webcam) shows "stopped with error".
  The output ends with `RuntimeError: Could not open video source: 99`,
  and the camera is marked offline.
- Edit renames a camera. An IP camera's password is masked in the table,
  and editing only its location leaves the real password intact
  (checked in the database). Delete (with a warning that alerts,
  incidents and evidence go too) removes both test cameras.
- An operator has no Add/Edit/Delete and sees monitoring read-only.
- Bug found and fixed during the run: two dialogs on the Cameras page
  shared a React `key`, which React reported as a console error and which
  broke the operator's dialog.
- Regression: the Live View/evidence/faces E2E (27/27) and the audit E2E
  (30/30) still pass.

**Setup guide verified from a fresh clone** (`/docs/setup.md`, run by a
script against a throwaway database):
- `py -3.12 -m venv`, `pip install -r requirements-dev.txt` (~10 min).
- `alembic upgrade head` to `b3c1d9e4f2a7`; the seed script, twice, with
  no duplicates.
- API health, login, and `ai_service` reading face embeddings.
- `yolov8n.pt` downloaded automatically on first run.
- `pytest` 51/51 at that commit and ruff clean. Frontend: `npm install`,
  build and lint pass.

The first attempt failed. `pip install` stopped with `OSError: [Errno 2]
No such file or directory: '...\torch\include\...'`, because PyTorch's
file paths exceeded Windows' 260-character limit under a deep folder. The
guide now says to clone into a short path such as `D:\UniVerse`, shows
how to enable long paths, and has a troubleshooting row for the error.
It also covers machines where the `py` launcher isn't on PATH (found on
this machine).

## User management, profile, header search (2026-11-18)

The dashboard had no way to manage accounts or change a password, the
header search box did nothing (TailAdmin placeholder), and the user menu
offered a language switch that only half-translated the UI.

- **Users page** (admin only; sidebar and menu entry hidden for others,
  `/users` redirects non-admins): add, edit email/role/active, reset
  password, delete. An admin can't demote, deactivate or delete
  themselves. An account that reviewed incidents can't be deleted,
  only deactivated, which keeps the review trail.
- **Profile page** (everyone): account details and a password change.
- **Sessions:** changing or resetting a password now logs out that
  account's other sessions. Tokens carry a sub-second `iat`, checked
  against the new `users.password_changed_at` (migration `c4d2e8f1a9b3`)
  on every request and WebSocket handshake. Before this, a reset
  password left old tokens valid for up to 8 hours.
- **Header search:** pages, cameras, people, recent alerts and incidents,
  with Ctrl+K (Cmd+K on Mac), arrow keys, Enter and Esc. A result opens
  its page with the matching row highlighted.
- **English only:** the language switch was removed. Browser-language
  detection was also removed: a German or Arabic browser used to get a
  half-translated or right-to-left dashboard. The unused
  `i18next-browser-languagedetector` dependency was dropped.

**Tests:** backend pytest 68/68 (9 new: create/validate, admin-only,
edit and deactivate, self-lockout guards, password reset logs out old
sessions incl. WebSocket, own password change, delete with
audit-trail guard). Headless Chrome E2E 34/34, no console errors:
- the UI stays English and left-to-right even with a saved Arabic choice;
- search: Ctrl+K, camera and page results, Enter opens the highlighted
  camera row, Esc closes, a no-results message;
- the menu has no language entry;
- users: add, sign in, deactivate (sign-in refused), own role locked,
  mismatched passwords blocked, reset (old password refused), delete;
- an operator has no Users entry, is redirected away from `/users`,
  changes their own password, stays signed in, and the old password
  stops working.

Two UI bugs were found and fixed during the run. A search typed right
after Esc closed itself (a pending blur timer). `TableRow` didn't forward
`id`, which row highlighting needs.

## Create account and forgot password (2026-11-18)

A new team member had no way in without an admin creating their account,
and a forgotten password needed someone to find an admin. The design keeps
an admin in control, as a surveillance system should, and needs no email
server:
- **Create account** (sign-in page) creates a *pending* account. It can't
  sign in, and the login says it is waiting for approval, until an admin
  approves it on the Users page and picks the role. The requester can't
  choose a role. The queue is capped at 20.
- **Forgot password?** flags the account. The admin sets a new password
  on the Users page, which closes the request, or dismisses it. The reply
  is identical for unknown usernames, so the form can't be used to
  discover accounts.
- Admins see a red count on the sidebar's Users item, get a live toast
  (`account_request` WebSocket message), and the Users page updates
  without a refresh.

Migration `d5e3f9a2b4c6` adds `users.is_pending` and
`users.password_reset_requested_at`.

**Tests:** backend pytest 75/75 (7 new):
- pending login refused, with the reason shown only after a correct
  password;
- approval is admin-only and picks the role;
- reject; validation; the requester can't pick a role; the queue cap;
- neutral forgot-password reply; requests don't stack; a reset closes
  the request; dismiss; pending accounts can't request a reset.

Headless Chrome E2E 19/19 plus the users suite 34/34, no console errors:
- sign-in links; request sent; the sign-in page explains the wait;
  neutral forgot-password reply;
- the badge shows 1, the request is listed, approve, the badge clears,
  the new user signs in;
- a request made while the admin watches brings a live toast, the badge
  and the row without a refresh; reject;
- a reset request shows on the user's row; the admin's reset closes it
  and the new password works.

## Audit log, alert review and unusual activity (2026-11-19)

Three items the proposal asks for that were still missing:

- **Audit log** (proposal: "Security & Privacy ... audit logs"). Table
  `audit_logs` records sign-ins and failed sign-ins, account requests,
  password changes, user/camera/settings changes, monitoring start/stop,
  person and face-photo add/view/delete, alert reviews and incident
  actions, with user, time, target, details and IP. Admin-only Audit Log
  page with category filter, search and paging. No API to edit or delete
  entries.
- **Alert review** (proposal: "false-alert rate", "human review before an
  AI alert is treated as a confirmed incident"). Each alert can be marked
  Real or False alarm; promoting it to an incident marks it Real. The
  Alerts page shows precision and false-alarm rate from these reviews,
  overall and per alert type (`GET /alerts/review-stats`).
- **Unusual activity** (proposal: "predefined unusual activity for human
  review"). `activity_rules.py`, run by `roi_loitering.py`: `CROWD`,
  `RUNNING`, `FALL_DETECTED`, `ABANDONED_OBJECT`. Per-camera thresholds on
  Settings > Unusual Activity; `0` turns a rule off. See
  `/docs/architecture.md` ("Unusual activity") for the rules.

Migration `e6f4a0b3c5d7` adds `audit_logs`, the alert review columns and
the four settings columns. Existing alerts already linked to an incident
are marked `confirmed`. Upgrade, downgrade and upgrade again verified on a
throwaway database; `alembic check` reports no drift.

**Tests:** backend pytest 95/95 (15 new), ruff clean, frontend build and
lint clean.
- `test_activity_rules.py` (9, synthetic tracks): crowd fires once per
  episode; walking speed is not running, running is; a fall after
  standing fires; lying without standing first, or lying for less than
  `fall_seconds`, does not; an unattended bag alerts once; a bag with a
  person nearby does not; moving a bag restarts its timer; `0` turns each
  rule off.
- `test_audit_review.py` (6): sign-ins and failed sign-ins are audited;
  admin actions are audited; audit filters, paging and operator 403;
  review verdicts and the stats; promoting an alert confirms it; the new
  settings are validated and saved.

Headless Chrome E2E 21/21 with the real webcam and YOLO, no console
errors:
- Settings > Unusual Activity saves (crowd threshold set to 1);
- monitoring started from the dashboard raised a live `CROWD` alert from
  the webcam;
- False alarm / Real verdicts saved, the accuracy card updated live to
  50%, undo works;
- the Audit Log lists the sign-in, settings change, monitoring start and
  reviews; the category filter works;
- an operator has no Audit Log in the sidebar and is sent away from
  `/audit-log`, but can review alerts;
- camera settings restored afterwards; the test alerts were deleted.

`roi_loitering.py` ran at about 4.8 FPS on CPU with bag classes added to
tracking (was about 4-6 FPS without).

**Not verified live:** `RUNNING`, `FALL_DETECTED` and `ABANDONED_OBJECT`
are covered only by the unit tests above. They need a staged test in the
mock environment (someone running across the view, lying down, leaving a
bag) before their thresholds can be called tuned. The fall rule uses the
person's box shape only, not a pose model, so expect false alarms when
someone lies down on purpose; the review buttons measure exactly that.

## Evidence video instead of photos (2026-12-01)

New alerts get one video (5 s before the event, 5 s after) instead of 3
photos. Migration `f7a5b1c4d8e2` (`alert_clips`; upgrade, downgrade,
upgrade, check verified on a throwaway database).

**Tests:** backend pytest 101/101, ruff clean, frontend build and lint
clean. Covered: the cut is exactly 10 s with uneven FPS; a script that just
started; the real `BackendClient` recording and uploading; the poster is the
event's frame; validation, roles, one clip per alert; retention and orphans;
older alerts keep their photos.

Headless Chrome E2E 13/13 on a throwaway database, with the real
`roi_loitering` script (YOLO) on a generated video file: the alert appears
live, "Recording" shows, the clip appears without a refresh, plays, is
seekable, and is 10.1 s long with the event at 5.0 s (299 KB); the incident
shows it too; no console errors. Not yet checked with a physical camera.

## Watchlist, schedule, phone alerts, PDF report (2026-12-01)

Migration `a8b6c2d5e9f3` (round trip verified). pytest 120/120, ruff, build
and lint clean. Headless Chrome E2E 12/12 on a throwaway database: block a
person; save a schedule; with a schedule that is off, the real
`roi_loitering` script ran the whole test video (which raises six alerts
when on) and raised none; PDF downloaded; audit entries; no console errors.

**Not verified live:** a real Telegram message (needs the team's bot; tests
use a stand-in and check that the token never reaches the log) and a
`BLOCKED_PERSON` alert from a real face (the matching is unit-tested).

## One alert and one video per activity (2026-12-01)

**Problem found in real use.** A tamper run on the laptop webcam raised 10
alerts in 11 seconds and saved no video. Cause: OpenCV's VP8 encoder needed
12.8 s for 10 s of moving, noisy video (the earlier test used a nearly still
picture), the 10 clips queued up, and Stop killed the script.

**Fix.** Windows H.264 encoder: 1.2 s for the same video. Detections less than
10 s apart are one alert with a timeline and one video of the whole activity.
Stop lets the script save its video first. Migration `b9c7d3e6f0a4`.

**Tests:** pytest 130/130, ruff, build and lint clean, migration round trip.
Headless Chrome E2E 17/17 with the real `tamper_detection` script on a moving,
noisy 30 FPS stream: many detections gave one alert; one 21.3 s video (event
at 4.9 s) for 11.2 s of activity, visible within 0.5 s of the activity being
closed; the timeline jumps to each detection; Stop mid-activity took 0.7 s and
still saved the video.

**Different kinds stay separate** (added after a review of the first version, in
which a fall during loitering was only a timeline entry): entry + loitering are
one activity, the tampering types are one, every other type and each blocked
person is its own. pytest 133/133, E2E 17/17 again.

**Consequence for the review figures:** precision and false-alarm rate now
count activities, not single detections. Not yet checked with the physical
camera.
