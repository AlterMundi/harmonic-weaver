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
HarMoCAP metrics report.

## Run the Weaver journey

From a checkout containing this branch:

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
bandwidth controls. The event names an allowlisted control and the last
observed value from that engine stream. A fresh OSC dump checks both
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

## Coverage so far

- **Weaver:** live configuration and revisioned actions using the existing
  SQLite session, history and preset validation. The time-scoped check used
  the production Vite build and Chromium on a disposable session. Two
  simultaneously subscribed browser tabs saw 0.69 and 0.68 arrive from the
  other tab without reloading. The WebSocket test also shows edits made
  through the ordinary configuration endpoint reaching both subscribers.
- **HarMoCAP:** source status and the ready video's shared play/pause
  through the existing Weaver runtime. Verified invalidation of a stale
  tracking generation and a change arriving on a subscribed projection.
  Camera, fresh tracking and calibration actions still use their existing
  interfaces.
- **Shaper:** master and per-voice gain write the existing Weaver preset.
  In Chromium, an unapplied slider value stayed in its own tab. Applying
  shoulder gain 0.99 propagated to the second tab and the regular state
  endpoint. A direct client then set the same voice to 0.56 through the
  domain endpoint, which updated the rendered control. Applying 0.57 in the
  browser wrote back to the same domain state. The offline integration exercised HarMoCAP's synthetic
  calibration replay, Weaver analysis and routes, Shaper API acknowledgement
  and the production PCM kernel. Muting one voice changed PCM, left the
  other targets identical and kept the mix sounding offline. Live Shaper
  acknowledgement and applied-block revisions are available as separate
  fields. Listening and real hardware output remain unverified.
- **Rostro:** tracks and synthesizes within the browser tab. Its tab owns tuning
  and trial state. At `/?mode=face&a2ui=1`, the A2UI tuning control delegates
  to the same FaceApp operation as the original control. Chromium confirmed
  40.4 → 40.5 → 40.4 Hz in both controls. An active trial locks tuning.
  Camera consent, measurements, trials and the tab's local audio settings
  remain under FaceApp custody. Cross-host facial tuning and device
  acceptance still need a receiving design and test.
- **Spatializer:** the installed engine has a contract-gated OSC snapshot
  (`eaad56d9081d01c4a63646e0055b37b7`). Its A2UI surface reads master and
  mix from the engine state dump, with opt-in writes to those and the twelve
  bandwidth controls. Protocol tests verified an actual loopback datagram,
  stale-value refusal and readback projected to another subscriber. In
  Chromium, band 6 moved from 0.249 to 0.248 and the second view read the
  confirmed value from the OSC fixture. A running SuperCollider receiver and listening with the installed grouped
  filters still need verification.
- **Guitar:** the separate controller owns board settings and power-on motor
  behavior. No motor actions are registered in the A2UI preview.

Proyeccion owns the Three.js renderer. Holodeck owns its integration. Neither
is an implementation dependency of the Weaver HTTP actions.

The additional frozen-schema suite compared `PerceptionSettings.schema.json`
to the installed Pydantic's output and failed on that pre-existing baseline
contract. Both files and the assertion are unchanged from the Legion source
cut. The focused Lab API, A2UI and rehearsal harness suites passed.
