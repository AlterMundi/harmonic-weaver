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
The process owns its temporary directory and removes it when stopped with
Ctrl+C. Add `--port` to the preview script if the default is occupied.

```sh
uv run --no-project --python 3.12 --with-editable '.[lab,test]' \
  pytest -q tests/test_lab_a2ui.py
```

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
same store. An expected revision guards writes against competing clients.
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
defaults to `BEACON_OSC_PORT` or 57120.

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
- **HarMoCAP:** source status through the existing Weaver runtime snapshot.
  Camera, tracking and calibration actions still use their existing interfaces.
- **Shaper:** runtime telemetry status through Weaver. Weaver's master action
  writes the desired mix configuration. Applied audio requires the existing
  Shaper path to acknowledge it and a receiving audio run to verify it.
- **Rostro:** tracks and synthesizes within the browser tab. Its tab owns tuning
  and trial state. At `/?mode=face&a2ui=1`, the A2UI tuning control delegates
  to the same FaceApp operation as the original control. Chromium confirmed
  40.4 → 40.5 → 40.4 Hz in both controls. An active trial locks tuning.
  Camera consent, measurements, trials and the tab's local audio settings
  remain under FaceApp custody. Cross-host facial tuning and device
  acceptance still need a receiving design and test.
- **Spatializer:** the installed engine has a contract-gated OSC snapshot
  (`eaad56d9081d01c4a63646e0055b37b7`). Its A2UI surface reads master and
  mix from the engine state dump. Protocol tests use a loopback responder.
  Chromium also checked the unconfirmed state with no engine. A running
  SuperCollider receiver, grouped filter controls and write authorization
  still need verification.
- **Guitar:** the separate controller owns board settings and power-on motor
  behavior. No motor actions are registered in the A2UI preview.

Proyeccion owns the Three.js renderer. Holodeck owns its integration. Neither
is an implementation dependency of the Weaver HTTP actions.

The additional frozen-schema suite compared `PerceptionSettings.schema.json`
to the installed Pydantic's output and failed on that pre-existing baseline
contract. Both files and the assertion are unchanged from the Legion source
cut. The focused Lab API, A2UI and rehearsal harness suites passed.
