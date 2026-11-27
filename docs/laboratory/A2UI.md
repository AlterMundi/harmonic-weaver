# Harmonic Lab A2UI 1.0 development branch

This branch starts from the Weaver checkout observed on Legion on
2026-11-23 at 23:00 UTC. The workstation was reachable and the Lab services were
stopped at inventory time. These are installed source observations.

| Component | Revision or installed artifact |
| --- | --- |
| Weaver | `f627f34757691506947bfbb13dad98687f65dc11` |
| HarMoCAP | `4d56e4d3da534287042e5eb870106ba0c589eb5f` |
| Harmonic Shaper | `dcebaf84764b47836a4e8d523ec0ef8b4cbccd5d` |
| Spatializer | `94d41fe08033fe0d57fa024820470120239e0911` |
| Rostro 0.6 | `f4de58526e7776e882fccf6bfbe93cb12bc54262` |
| Guitar controller backend | SHA-256 `53c3c9747a9d655fbe028ce660bf6608ae2529a2ce190c0140bfeea1f6103c21` |

The Legion override of `scripts/open-harmonic-lab.py` is byte-identical to
that file at `73f08bcc2c8119cba34e10d661d26f4f9773657f` (SHA-256
`a29ba7ed51d9b9159c5c2850cd4d3730892832b2b874338065f943e167bb352e`).
That is a launcher provenance pin. The branch preview uses the actual Weaver
HTTP app and an ephemeral session without the workstation launcher, Shaper,
camera, guitar controller or audio backend. The Rostro source subtree matches
the installed Rostro source cut. Legion also had a local change to a historical
HarMoCAP metrics report. Read-only environment verification on Legion
found Python 3.12.13, Pydantic 2.13.4, FastAPI 0.115.14, NumPy 2.5.1 and
SciPy 1.18.0 in Weaver's installed environment. Shaper's separate environment contains Python
3.13.5 with Pydantic 2.13.4, FastAPI 0.140.0, NumPy 2.4.6 and SciPy 1.18.0.
The combined offline qualification loads both packages under Python 3.12
and does not replace either existing virtual environment.

## Run the Weaver journey

From a checkout containing this branch, create a worktree once. Reuse it on subsequent runs.

```sh
git worktree add ../harmonic-weaver-a2ui harmonic-lab-a2ui
cd ../harmonic-weaver-a2ui
(cd laboratory-ui && npm ci && npm run build)
uv run --no-project --python 3.12 --with-editable '.[lab,test]' \
  python scripts/preview-laboratory-a2ui.py
```

In a browser on the same machine open `http://127.0.0.1:18889/?mode=a2ui`.
Adjust **Volumen maestro**, choose **Aplicar volumen**, and then **Deshacer**
and **Rehacer**. The ordinary `/api/state` route sees the same configuration.
Each voice's gain can also be edited and applied independently. Open a
second tab at the same URL to watch the committed change arrive. The process
owns its temporary directory and removes it when stopped with Ctrl+C. Add `--port` to the preview script if the default is occupied.

```sh
uv run --no-project --python 3.12 --with-editable '.[lab,test]' \
  pytest -q tests/test_lab_a2ui.py
```

### Qualify routing with the actual Shaper kernel

Use HarMoCAP and Shaper checkouts at the revisions above. The command below
assumes they are alongside the worktree. It replays HarMoCAP's checked-in
`calibration.jsonl` (150 synthetic pose frames, SHA-256
`3a6e67dd21f22bc400f694e59a896f0722b3e0be1c66f7405b503a6baf1714de`). It
passes real Weaver route targets to the Shaper HTTP API and renders 256
stereo frames from the Shaper kernel per observation. The rendered PCM stays
in test memory. No model inference, camera, audio stream or recording is
started.

```sh
HARMOCAP_DIR=../HarMoCAP uv run --no-project --python 3.12 \
  --with-editable '.[lab,test]' --with ../harmonic-shaper \
  pytest -q tests/test_lab_a2ui_offline.py
```

### Verify the independent Three.js receiver

Use the Proyeccion checkout at
`7ce9ac75348efa62e14a7f6617400f77e492fbcb` with its dependencies installed.
Run the Weaver preview above and then, from this worktree, run:

```sh
PROYECCION_DIR=../proyeccion node scripts/verify-proyeccion-a2ui.mjs
```

The test loads Proyeccion's own Lit and Three.js renderer, then feeds it the
live Lab messages. It exercises direct domain writes reflected in both
renderers, a Three.js control reflected on the web and the reverse.
The verified round trip went 0.64 → 0.63 → 0.64. The disposable receiver
host is a test harness for the existing package. It does not bind a Holodeck
room or qualify cross-host actor grants.

## Shared resource and direct actions

The Lab session, selected preset, voice ID and tracked source generation give
each projection the same target. A situated client can read
`GET /api/lab/controls` and send a typed operation without manufacturing a UI
event. For example, post the following body to `/api/lab/controls` with the
current session ID and revision from that read.

```json
{
  "action": "setVoiceGain",
  "session_id": "<current session_id>",
  "revision": 12,
  "voice": 2,
  "gain": 0.56
}
```

The A2UI adapter invokes the same application operation. A stale projection
of another Lab instance is rejected even if its revision happens to match.
The domain read intentionally exposes only control state; a projection can
keep its own viewport, focus and unsaved input. The native application owns
validation and effects; the view is not the API. Cross-host identity and
access must go through the receiving application's existing grants. The
preview is loopback-only and does not establish a broader grant or locate
another actor's current view automatically.

Weaver's A2UI library reads saved preset names, IDs and content versions.
`applySavedPreset` applies the selected version through the Lab's existing
preset writer. It checks the active configuration revision and observed
source, person and calibration before changing the instrument. The current
calibration is the default when a person is selected. The other native
calibration policies remain explicit choices. `savePresetCopy` saves the
committed settings and active calibration under a new name. It preserves
the currently applied preset and rejects a name already in use.
`replaceSavedPreset` updates the selected version from the committed
mix and active calibration. It checks the active revision and source,
person and calibration, as well as the target library version. It
preserves the target ID, name and favorite status. The workstation's
Weaver projection and the protected Holodeck worktable download the selected
JSON edition and import files of up to 256 KiB as new saved presets.
Holodeck binds the chosen file to the observed workstation and session
and requires an explicit save action. Import uses the existing schema,
retains an explicit calibration and rejects duplicate names. It does not
apply the imported settings.

Weaver also sends the active preset's macros and the expression and
transient mix controls. `applyMacro` passes an ID and a value from zero to
one to the native macro writer. Target mappings stay in the active preset.
`setPerformanceControl` uses the configuration writer for expression and
transient mix. Both check the observed session and configuration revision.

Weaver and HarMoCAP share the live person selection, calibration and
performance marks. `markPerformance` records «Se siente bien» in the
existing mark journal. The action binds the observed source revision,
transport epoch, stream and person. The runtime requires the current
matching observation and records its frame time. Stale actions return
409. Both projections show the confirmed session count without editing
the active preset or starting a device.

## Protocol and renderer

The service sends A2UI 1.0 envelopes with the canonical Basic catalog.
`GET /api/a2ui/weaver` returns the initial message sequence.
`POST /api/a2ui/weaver/actions` accepts a v1.0 `action` envelope and responds
with update messages. A 409 response carries authoritative updates under
`messages`. `WS /api/a2ui/weaver/live` is the shared receive path. Each connection gets
a fresh `createSurface` followed by canonical `updateDataModel` and
`updateComponents` messages only when the underlying state changes. The JSON
frame is an ordered array of envelopes. It carries current state, so a slow or
reconnecting receiver can skip intermediate revisions and converge on the
latest one. Browser clients project the stream and use the HTTP action response
as a receipt. Other receivers may also use the HTTP snapshot for a one-off
read. The session's usual web controls and A2UI actions both write to the
same store. An expected revision guards configuration writes against
competing clients. Voice gain is identified by the preset's existing numeric
voice ID. In `setVoiceGain`, the source component must match that ID. The
shared model exposes numeric `fundamentalHz` and `voices.voice_N.gain`,
alongside the display labels. `setVideoPlaying` targets only an already
selected, ready video source and compares its job ID, tracking generation
and transport epoch. It uses the same transport as the ordinary Lab UI.
Status-only updates address individual paths and preserve a slider draft.
A new configuration revision replaces the control values with the confirmed
state. The HTTP and WebSocket routes use Weaver's existing loopback origin
policy. No renderer receives device addresses.

The independent `GET /api/a2ui/spatializer` and
`WS /api/a2ui/spatializer/live` follow the same read convention. The browser
starts following when the user opens that section. The server shares one
loopback OSC reader and caches a read for one second across subscribers.
A timed-out state dump stays outstanding for the current engine stream to
avoid growing its OSC queue. A late response or a new engine stream allows a fresh query.
In the preview, add `--spatializer-osc-port PORT` to connect to an already
running local Spatializer. The normal Lab CLI takes the same option and
defaults to `BEACON_OSC_PORT` or 57120. Add `--a2ui-spatializer-write`
to either launcher to enable the selected engine's master, wet/dry mix and
per-band gain, azimuth, distance and bandwidth controls. Controls are grouped
in the Basic Catalog tabs. An edit only updates its own control in subscribed
projections, preserving a draft for another band or parameter.

A direct client can read `GET /api/lab/spatializer/controls` and post
`{ "control": "gain6", "stream": "<current stream>", "expected": 1.25,
"target": 1.5 }` to the same path. Use the stream and current field value
returned by the read. The command uses the same allowlist, permissions and
receiving confirmation as the A2UI event. Both name the control and last
observed value from the same engine stream. A fresh OSC dump checks both
before the write. The response requires a second dump confirming the target.
Normal A2UI writers serialize those exchanges. The installed native OSC
engine does not expose atomic compare-and-set with independent legacy OSC
senders; a simultaneous legacy override can cause a conflict, a missing
confirmation or a later shared state update. Q controls preserve the engine's
current topology and `rq` semantics. Band 13 is high-pass and has no Q.
The shared socket sends no signal-selection or recording commands.

Pinned renderer candidate: official React and Web Core `0.16.1`. The package
root uses the shared versioned processor, the v1 Basic catalog and declarative
actions. It renders inside the Lab's existing React 19 build. Official Lit and
Angular `0.16.0` also expose multi-version surface APIs in their published
packages. They would require introducing another rendering framework into
Weaver, and were checked at the published package level. The upstream renderer
table and current packages differ. The package implementations and the
Chromium journey are the evidence used for this selection.

- [A2UI 1.0 protocol](https://github.com/a2ui-project/a2ui/blob/a337e800ede809c3a8ebca604918149380c11ec6/specification/v1_0/docs/a2ui_protocol.md)
- [React renderer source and usage](https://github.com/a2ui-project/a2ui/blob/a337e800ede809c3a8ebca604918149380c11ec6/typescript/renderers/react/README.md)
- [Published renderer table](https://a2ui.org/renderers/)

The branch uses the React text hook with literal text for Lab labels and preset
names. The client processes documents generated by its own Lab backend.
The current dependency lock resolves Zod 3.25.76. The npm audit flags
[GHSA-mrhx-c7xc-m3w5](https://github.com/advisories/GHSA-mrhx-c7xc-m3w5)
through the A2UI packages. Upstream support for a patched Zod must be checked
before accepting untrusted surface documents.

### Shared Rostro frequency

Open `/?mode=face&a2ui=1` and expand **Ajustar el instrumento**. The pane
follows `WS /api/a2ui/rostro/live`. A situated client can read and change
the same setting through `GET` and `POST /api/lab/rostro/tuning` using
`session_id`, `revision` and `fundamental_hz`. The browser action posts to
`/api/a2ui/rostro/actions` and uses the same revisioned operation. The stored
value is only the reference frequency for the opted-in instrument, from
40.4 to 220 Hz. The ordinary `/?mode=face` keeps its local controls.

An active browser trial keeps its effective reference, even when the
shared frequency changes. After the trial, the tab adopts the latest
confirmed value. Browser proof used the drawn trial, a direct change from
55.3 to 60.4 Hz during that trial, and no camera request. Camera, microphone,
consent, measures, trial notes and exports stay under the local browser's
control.

In A2UI mode the local Basic Catalog renders source selection, camera
connect, disconnect and refresh, taking or cancelling a reference, sound,
trial start and interruption, export and withdrawal. The browser dispatches
those typed events to the existing facial mirror callbacks after checking
local consent and trial state. A camera list is read only after consent.
Device selection, the consent fields, file selection and measurement
visualization stay local to the reader. This surface has
no server action route. The shared tuning is still a separate revisioned
instrument setting. Run the ordinary mirror Playwright checks with
`FACE_A2UI=1` to exercise the local actions. Five checks passed in Chromium,
including no camera before consent, denial, owned-track release, audible
synthetic output and private trial/export. The actual-model portrait test
requires its separately selected fixture.

## Coverage so far

- **Weaver:** live configuration and revisioned actions using the existing
  SQLite session, history and preset validation. The time-scoped check used
  the production Vite build and Chromium on a disposable session. Two
  simultaneously subscribed browser tabs saw 0.69 and 0.68 arrive from the
  other tab without reloading. The WebSocket test also shows edits made
  through the ordinary configuration endpoint reaching both subscribers.
- **HarMoCAP:** source status and the ready video's shared play/pause
  through the existing Weaver runtime. The video controls also seek within
  the known duration and select a tracked person using the same source
  selection as the ordinary Lab interface. Each operation checks the
  job, tracking generation and transport epoch. Changing the person also
  checks the previously observed selection. The projection exposes labels
  and track identifiers without exposing video frames or paths.
  The dedicated local `/?mode=a2ui&surface=harmocap` projection also shows
  tracking readiness and lets an operator calibrate the selected person in
  a ready video. It uses the same Lab runtime as the native calibrator and
  checks the video generation, transport epoch, selected person and previous
  calibration. The HarMoCAP station also lets an operator choose among ready
  videos in the running Lab. `selectTrackedSource` checks the current session
  and `source_revision` before switching the shared source. It reuses tracking
  already in memory and puts the selected video in pause. The same operation
  is available at `POST /api/lab/controls` with `session_id`,
  `source_revision`, and the ready `job_id`. The HarMoCAP surface also lets
  operators open a video from the workstation's persisted tracking library.
  `openSavedVideo` takes `session_id`, `source_revision`, and the indexed
  `media_id`. The Lab verifies the original and the stored generation and
  restores the selection paused, without invoking the tracker. The projection
  carries the basename and ID only. The HarMoCAP surface also lets
  operators choose a named host camera and orientation, explicitly start it,
  and turn it off. `startHostCamera` and `stopHostCamera` go through the
  shared source writer, using the same revision and recording lock as the
  native camera controls. The named start takes `device_id` and `rotation`.
  `startIndexedCamera` takes an integer `index` from 0 to 32 and the same
  orientation. It uses the workstation's existing perception profile and
  works on hosts without a named inventory. The stop takes only the session
  and source revision.
  For a live camera, `selectCameraPerson` and `calibrateCameraPerson`
  also bind the observed `stream_id` and previous person or calibration.
  The Lab requires a recent observation from that stream. Calibrating
  requires visible shoulders and hips. Weaver displays the selected
  person's calibration status from that same owner. No pose or measured
  scale is sent in an A2UI document.
  HarMoCAP starts and stops a bounded take with the existing Lab and Shaper
  recorder. It requires an active source and uses the observed source revision
  and previous capture ID. A stop targets the observed capture ID. The
  capture lifecycle appears in both Weaver and HarMoCAP. Camera images are
  opt-in per take, and the original stays on the workstation. HarMoCAP
  lists the most recent twelve takes and can prepare an MP4 for a confirmed
  take with video using the same native export queue. A request binds the
  take ID and current export ID. Cancel targets only the named job.
  Compatible verified MP4s are reused. HarMoCAP can save an MP4, MKV or
  both to a destination already confirmed on the workstation. Copy binds the
  observed export ID, format and destination ID. The existing storage owner
  confirms the copied bytes or offers explicit verification without retrying
  an uncertain write. Registering a new folder or connecting Drive still
  uses the workstation's native selector. The current prepared MP4 can be
  reviewed in the HarMoCAP web surface and as a texture on the native
  Holodeck table. Review belongs to the visiting projection and leaves the
  Lab transport under its existing owner. The workstation web projection
  and the protected Holodeck worktable download the verified MP4 or MKV.
  The protected relay accepts at most 512 MiB per download. Playback and download URLs pin the
  session, export and digest, and become unavailable when the export changes.
  The development HarMoCAP surface prepares or cancels tracking of videos
  deliberately staged in the workstation's `video-inbox`. A completed job
  appears in the existing tracked source list. It opens paused only after
  an explicit selection. The local A2UI client also follows the shared
  transport in a muted preview for supported originals in that folder.
  A generated MP4 was decoded in two Chromium views that followed shared
  seek, play and pause. The candidate Home relay and Holodeck projection
  were tested with the same real MP4 through an isolated gateway and agent,
  replacing only the SSH invocation. Wrong hosts and stale generations
  returned 404, unsupported byte positions returned 416, and closing the
  source removed its preview. Gateway `d3233524817c` and the fixed
  Legion agent are installed and qualified for the real receiving 404.
  The updated body receiver on Legion serves Weaver, Shaper and HarMoCAP
  after a scoped stopped-to-ready cutover with its saved JACK profile.
  The protected receiver delivered a HarMoCAP event and rejected an old
  session action after restart. The Holodeck browser package
  `743e5670d304` passed exact installed and protected HTTPS readback.
  A Chromium worktable fixture reused the actual running receiver and
  kept the video view hidden while no source was selected. Positive live
  media relay and paired browser acceptance remain open. Local browser uploads
  are available for opted-in inboxes. Named and indexed device selection use
  the shared HarMoCAP control surface.
- **Shaper:** master and per-voice gain write the existing Weaver preset.
  Per-voice mute and solo and the Shaper output level use the same preset
  revision checks and share their effects with the ordinary UI.
  In Chromium, an unapplied slider value stayed in its own tab. Applying
  shoulder gain 0.99 propagated to the second tab and the regular state
  endpoint. A direct client then set the same voice to 0.56 through the
  domain endpoint, which updated the rendered control. Applying 0.57 in the
  browser wrote back to the same domain state. The offline integration exercised HarMoCAP's synthetic
  calibration replay, Weaver analysis and routes, Shaper API acknowledgement
  and the production PCM kernel. Muting one voice changed PCM, left the
  other targets identical and kept the mix sounding offline. Live Shaper
  acknowledgement and applied-block revisions are available as separate
  fields. The Shaper table and web projection also show the actual output
  and let the operator select a device, requested sample rate and block size
  with the source paused and capture stopped. The typed command checks the
  current session, source revision, audio engine and output revision.
  JACK can report an effective rate different from the requested rate.
  Output settings apply to this session and the next launch reads the
  workstation profile. Listening and changes to a real output remain
  unverified.
- **Rostro:** shares the opted-in instrument's reference frequency between
  projections and direct clients, independently from body synthesis. A
  browser trial uses its local captured frequency until completion. The
  shared state and stale writes were tested across a store restart, and the
  local trial was exercised in Chromium. Real camera and listening remain
  unverified.
- **Spatializer:** the installed engine has a contract-gated OSC snapshot
  (`eaad56d9081d01c4a63646e0055b37b7`). Its A2UI surface reads master and
  mix from the engine state dump, with opt-in writes for master, mix, gain,
  azimuth and distance on all thirteen bands and bandwidth on the twelve
  filtered bands. The development surface adds a Solo tab for all thirteen
  bands. It uses the same confirmed engine stream and per-band stale-value
  check as the sliders. The native control and A2UI action accept binary
  values and project the confirmed value to all subscribers. This addition
  was verified against a loopback OSC fixture and awaits receiving deployment.
  The same candidate adds the Spatializer's natural sample layer. Confirmed
  volume changes use the OSC control contract. The standalone adapter lists
  regular WAVs from the Spatializer's existing sample library and sends a
  selection or stop with the observed engine stream and layer identity.
  It waits for asynchronous engine confirmation and returns no host path.
  The loopback fixture confirmed load, cross-view status, gain, stale
  selection refusal and stop. No real sample was played for qualification.
  The candidate adds Spatializer mix presets from the existing on-host
  JSON files, bound to the exact preset bytes and the confirmed engine mix. The OSC
  fixture confirms one bundle, exact readback, preservation of legacy
  filter widths and new-file-only saving from the current engine state.
  The actual SuperCollider receiver increments its OSC sequence on reads
  as well as writes. Presets therefore compare a stable revision of the
  confirmed mix, scoped to its stream. A named dummy JACK server in an
  isolated Legion network verified the installed engine's 68 controls,
  a multi-band preset apply and restore, stale rejection and silent
  WAV load, gain and stop. No audio hardware was used. Protocol tests verified a loopback datagram, stale-value
  refusal and readback projected to another subscriber. In
  Chromium, band 6 moved from 0.249 to 0.248 and the second view read the
  confirmed value from the OSC fixture. The real receiver result is
  recorded below.
- **Guitar:** the separate controller owns board settings and power-on motor
  behavior. No motor actions are registered in the A2UI preview.

The **Presets** tab can restore the engine's initial mix. The typed
`resetSpatializerMix` action and `POST /api/lab/spatializer/reset` use the
observed stream and mix fingerprint. The adapter sends the engine's existing
reset command and waits for all 66 mix values to match the engine defaults.
The natural sample layer and its level stay active when already selected.

On November 27 the Legion candidate used the installed SuperCollider in an
isolated network with JACK dummy. The A2UI adapter reported 503 with the
engine stopped and 200 after the engine started. The typed reset restored
all 66 values, preserved the active natural layer and rejected a stale mix
with 409. Five targeted API and contract tests passed. The source patch
`37be5cb78991` was installed for the next start. The live Spatializer
ports stayed closed and Weaver retained its running session. Physical input,
output and listening remain open.

### Spatializer engine qualification

The installed Spatializer source cut ran on SuperCollider 3.13.0 with
grouped 40.4 Hz filters and ATK 5.0.7
(`b4dd8ca5eeac4558690d71697a5f9e3bf8ba2fe0`). The four Listen 1002 stereo
HRIR files at 48 kHz and 512 samples matched the copies used on Legion.
[ATK kernel distribution](https://www.ambisonictoolkit.net/download/kernels/).

The qualification process used an isolated network and a separate JACK
dummy server. No physical devices were present. The real OSC handshake
returned all 68 state values. A direct command changed band 6 from
approximately 0.1667 to 0.1200 reciprocal Q. An A2UI action changed its
azimuth from 0° to 17°. Both values arrived on the live subscription, and
a stale write returned 409. Chromium used the same engine to change band 6
gain from 1.30 to 1.35, then read azimuth and filter width from the other
tabs at a 390 px viewport. This qualifies the running control path. Actual
guitar and microphone input, physical output and listening remain receiving
checks.

Proyeccion owns the Three.js renderer, and its actual implementation passed
the Weaver round trip. Holodeck owns the receiving integration. It still
needs to bind its selected Lab resource and receiving permissions. Neither
application is a dependency of the Weaver HTTP actions.

The pinned Legion source had a stale generated PerceptionSettings schema.
This branch regenerates the existing camera-rotation field in that artifact
using the maintained exporter. The camera setting and its runtime validation
come from the baseline definition.

## Full Lab migration

The [Harmonic Lab architecture](integrations/ARCHITECTURE.md) defines the room
experience, domain owners, and receiving acceptance for the full migration.

The authorized Legion gateway reports seven A2UI surfaces. The operator
inventory also includes the existing service and profile controls and the
specialized capture and research workflows.

| Surface | Where it opens | Remaining receiving work |
| --- | --- | --- |
| Weaver | Weaver table and Lab web projection apply, copy, update and download versioned presets and import new preset files. The qualified source also exposes the active tuning, response timing and pause behavior. Per-voice timbre controls write the same active preset. General movement response, zone settings and arm-aperture volume use the same validated preset. The same response panel captures open and closed postures from the selected tracked person. The motion model, spatial reference, tracking filters and per-joint settings share the active preset. **Señales del cuerpo → voces** creates, edits and removes connections, including their input mixes and transforms. It can replace the active connection to a destination in one validated edit. Each viewer opens its own connection or input. | Verify changes on the receiving workstation and continue the remaining operator workflows. |
| HarMoCAP | The native table and Lab web projection include named and indexed host cameras, prepared take review, download and verified copies to confirmed destinations. The qualified source also selects saved profiles for recording and MP4 preparation and saves settings from an existing take as a portable profile. An interrupted take with confirmed audio identity can request recovery and read back the partial result. The table can prepare an explicitly selected, verified recovered prefix as a partial MP4. The qualified source also reopens saved MP4 or MKV preparations after a Lab restart. Local ingestion and paused source preview require an opted-in inbox. | Verify positive playback and download through the live protected relay with the receiving operator. Verify delivery to the selected Drive account and qualify optional cameras and recording. |
| Shaper | Shaper table and Lab web projection share mix and output controls. | Verify a live change and listening on the selected physical output with the receiving operator. |
| Rostro | Shared tuning in Weaver's table and web projection. Local A2UI controls run the camera and trial lifecycle in the participant's reader. | Qualify a live visit with camera hardware and a participant. Continue coverage of instrument settings and local forms. |
| Spatializer | Spatializer table and Lab web projection share engine controls and report the observed Linux audio connections of the selected profile. The operator profile selects direct microphone input and default outputs. The projection observes the native recorder, starts or closes explicitly selected stereo takes, and downloads finished WAVs. | Qualify recording and physical audio links and finish remaining operator workflows. |
| H.B. Guitar | Guitar table and controller web projection | Qualify the paired-human room visit and the physically authorized local controller actions. |
| Ruteos | Weaver table's Ruteos controls and the Stage patchbay | Verify room and web on an available Stage, including session replacement and explicit activation. |
| Lab service and profile control | Shared A2UI operator surface in the web panel and the Weaver worktable. Its operations use the existing workstation agent. | Qualify live stopped-to-ready, failure and profile changes where the existing workstation settings permit. |
| Capture, export and research | Native Lab operator views, with existing HarMoCAP A2UI controls for capture and prepared takes | Audit the remaining explicit recording, artifact, export and research actions against the native owners. |

The deployed Holodeck client projects instrument controls as native Three.js
geometry. Web and world controls use the same existing Lab action and event
contracts. The local operator views remain available during migration.

A Holodeck station uses the selected receiver's existing
[service control](integrations/CONTROL_PANEL.md). Opening the station may
prepare its service. Device use still follows the instrument's particular
controls and permissions. Model loading, status reads and rendering must
have no effect on an instrument.

On 2026-11-27 a bounded A2UI candidate started from a closed preview port
on Legion with its existing Weaver Python environment. The actual remote
process served the A2UI snapshot and applied a revisioned volume change,
rejected a stale write and restored the original preview value. The
archive was 838,816 bytes with SHA-256
`e2cd929699210c9975f1e8e02f8be3d2bbbade50e76743ccf0fa571399ee4eb4`.
This used the disposable device-free candidate. At inventory time the
normal guitar controller served HTTP and its A2UI path returned 404;
the operational body and Spatializer ports were stopped. The Home route,
instrument launchers and installed device workflow remain distinct checks.

For H.B. Guitar, resolve the asset from the project's maintained review
selection before each integration release. The recorded active design is
`cross06-cover` and `cross06-door-open`, with neck support 10 and actuator
wheel 01. The integrated and source-bound review selections live in the
Guitar project's `design/RESUME.md` and `design/clean-review-selection.json`.
Pin and verify the selected asset for a receiving build. Do not use the older
Holodeck exhibit as the source selection. Control placement should associate
power, direction and rotary timing with the mechanism, stored startup settings
with the controller, and explicit Stop with a control that stays reachable in
every model view. Model inspection remains local view state. Positions and
indicators derived from a command must be distinguished from observed physical
motion. The controller owns confirmed settings and hardware effects.
