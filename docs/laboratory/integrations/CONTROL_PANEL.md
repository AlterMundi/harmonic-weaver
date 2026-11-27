# Authenticated laboratory web control

The selected entry is https://compaii.dmn.homes/harmonic_lab/ in Apps. The alias
uses the existing Home service route and shared sign-in. It provides real
per-receiver status, individual start, start-all and ordinary interface links
only while the corresponding HTTP readiness check succeeds. There are no native
URI links in this web flow. The ordinary panel opens in status-only mode.
Opening a Holodeck workstation passes its instrument and, where selected,
its projection to the panel. That view offers just the instrument and makes
at most one automatic start request when the receiver is online, the
projection and instrument are both enabled, the service is stopped, and no
other start is running. An existing failed attempt requires an explicit retry
even after the operator reopens the table.
It adopts an existing readiness or start observation. Multiple receivers
require an explicit selection. A start failure is shown in the workstation
panel with an explicit retry and a link to host configuration. When the
service is up but its controls are still unavailable, the station offers
a read-only recheck. Spatializer can explicitly prepare its separate
projection process. Refreshes never retry a failed command. This flow
uses the existing actor access, CSRF token, constrained receiver and launcher.
A ready link opens the native interface on the selected workstation. An
enabled A2UI station hands the same instrument off to Holodeck once the
receiver confirms that its projection is ready.

Panel release `b136b2a0ae1c` distinguishes a retained failure, an occupied
launcher, and a serving process whose projection has not responded.
Chromium regression tests cover an explicit retry after reopening a failed
station, a read-only recheck of a running service, and one automatic start
after an unrelated job finishes. Legion initially reported its body
launcher stopped after a failed job. During deployment a separate request
started it. The installed panel and Chromium station then adopted the
ready HarMoCAP surface without sending a start or action. The failure
journey was tested with controlled status responses. The rollback is
`f44419afaa13`.

The Weaver preset library is qualified with a disposable Lab and the
Holodeck renderer. Applying a versioned preset in Weaver appeared in
the web Shaper surface. A named copy appeared in the native preset list
without replacing the applied configuration.

Legion installed the expanded Weaver preset library in patch
`66287658f917`. The body returned ready with the same saved
configuration and JACK profile. The native worktable received the
update action through the actual gateway stream and rendered it in
desktop and narrow Chromium views without sending writes. An isolated
Legion trial updated a preset from the native control, downloaded the
matching JSON in the workstation web projection and imported a new
copy without applying it. An old update and an older file version both
returned 409. A live preset write on the user's current state remains
outside this verification.
The preceding source is retained under
`body-weaver-presets.rollback.previous` in the launcher state.

Protected Weaver preset downloads use gateway `e70e57608cd7`, Legion
agent `26f74e1e9835` and Holodeck `e93cf79631b1`. The existing
workstation selection and Weaver permission apply. The relay accepts
only a preset ID and its exact 64-digit version, with a 256 KiB cap.
The fixed agent returned a real saved preset byte-for-byte identical to
the workstation response. A stale version returned 409, an unknown
workstation returned 404 and anonymous HTTPS returned 401. Chromium's
native worktable downloaded the confirmed JSON through the live receiver
without sending a write. The isolated shared relay
still passed an exact 6 MiB HarMoCAP download. The prior agent is available as
`harmonic-lab-agent.preset-download.rollback` and the prior gateway is
`2e99086a4a71`.

Protected preset import uses gateway `afb734800db8`, Legion agent
`72e6a9c7a6cc` and Holodeck `bde2306debc1`. The request uses the existing
Weaver workstation grant and CSRF check. The receiver accepts only the
current session and at most 256 KiB of JSON. A file selection stays local
until the visitor explicitly saves a new preset. Native Chromium imported
a 79,298-byte file in an isolated Legion session without changing the
applied preset, and duplicate names were rejected. The installed route
rejected a stale 71,682-byte upload, invalid JSON, an absent CSRF token
and anonymous HTTPS. The live library and applied revision matched
their preimages, and the existing download still returned 200. The
previous agent executable is `harmonic-lab-agent.preset-import.rollback`
and the prior gateway is `e70e57608cd7`.

Legion adopted the shared performance actions in body patch
`ff21461901d2`. Weaver and HarMoCAP read the same ready session. Chromium
rendered the session mark count in the native Weaver table at desktop and
narrow widths. The live read sent no writes and the mark button was hidden
with no tracked person. A command bound to the previous session returned
409. The saved configuration and JACK profile matched their preimages.

In an isolated Legion run the Three.js Weaver table chose the second
person from simulated tracking and registered «Se siente bien». The
HarMoCAP web projection received the same person and confirmed count.
The mark journal recorded that person's observed frame time. The source
and mark actions did not start a device. All 20 Lab A2UI tests passed.
Real camera and participant acceptance remain pending. The previous body
source is retained under `body-weaver-marks.rollback.previous`.

Legion installed the Shaper output controls in body patch `162010d9c28d`.
The body returned ready with the same saved preset, JACK profile and output
settings. A stale session action returned 409. The protected gateway delivered
the new controls in desktop and narrow Chromium fixtures with no audio writes.
In a separate Legion process with a simulated audio device, the native table
made one typed write to choose the output, 96 kHz requested and 256 samples.
The web reader received the updated buffer and confirmed 48 kHz effective.
The Lab suite passed 21 tests. No physical output was switched. The previous
body source is retained under `body-shaper-output.rollback.previous`.

Holodeck `b5dcf2d5853f` uses a front-facing Three.js table at desktop and
narrow widths and supports keyboard edits inside it. Later checks found
Legion unreachable both through the protected agent and its established SSH
route. The worktable showed the failed connection. No later live instrument
test or physical audio write was performed.

The performance controls were exercised in the Holodeck renderer and
native web projection against a disposable Weaver Lab. The intensity
macro changed the shared master setting, and a change to transient mix
in the web view was reflected in the room renderer. The combined source
patch for presets and performance passed an apply check against the
current Legion checkout. The installed audio engine was still running;
no receiver files were changed.

## Weaver tuning and response timing

The qualified Weaver table edits the active preset's fundamental,
expression contrast window, transient decay, release time and pause
behavior. The actions use the same revision and preset validation as
the standard UI. Opening the table does not change the tuning or set up
a device.

Chromium applied 44.4 Hz and immediate silence on pause from native
Three.js controls in a disposable runtime. A separate Shaper A2UI client
received the changed fundamental. The disposable preset started at 40.4 Hz.
A captured action from the preceding revision was rejected. The rendered
device-free test used HarMoCAP's synthetic replay and the actual Shaper PCM
kernel. Legion's established route remained unreachable, so installation
and listening are pending.

## Weaver voice timbre

**Timbre por voz** selects the existing voice by ID. Its ratio, detuning,
phase, pan and waveform are applied as one preset edit. The normal preset
and router validation still apply. The native tab stays on its current
page when changing voices. Drafts and navigation are local to each viewer.

The receiver allows up to 224 KiB per Weaver projection and the gateway
allows a 256 KiB Weaver reply, including the agent wrapper. Other instrument
projection limits are unchanged. A Chromium roundtrip streamed a 137,019-byte
snapshot for 32 voices with long Unicode names. The native table applied
voice 2's ratio as 2.25, entered as `2,25`, and the separate web view
observed the confirmed change. Shaper's physical-device-free PCM test
confirmed the expected frequency offset. The Lab suite passed 43 tests and
the Holodeck native model passed six. Installation of the Lab, receiver,
gateway and Holodeck changes is pending.

## Weaver movement response

**Respuesta al movimiento** exposes the global impulse and phase controls,
the six zones and the arm-aperture volume configuration. Each group applies
as a separate revisioned operation. A zone update leaves the other zones
untouched. General response preserves the zone settings. The preset rejects
invalid arm limits. The aperture readout uses confirmed observations from
the existing runtime. Opening the worktable does not start tracking.

The focused Three.js fixture changed zone 2 sensitivity and selected the
sustained-sound aperture mode. The web projection received the confirmed
zone value and the Lab held the same preset. Compact UTF-8 event encoding
keeps a 32-voice Unicode projection inside the receiving transport budget.
The fixture used no camera or audio device. Installation and a live
tracking session on Legion remain pending.

### Capturing arm aperture

**Guardar postura cerrada** and **Guardar postura abierta** are available
when the selected tracked person has a current observation with visible
wrists and torso points. The runtime samples the ratio itself. The action
carries the observed source revision, stream, person and transport epoch,
and checks the active preset revision and threshold order. It changes only
the chosen threshold.

Chromium saved closed and open ratios of 0.5 and 2.5 from simulated
tracking using the native Three.js buttons. The separate web projection
observed both values. Regression checks covered missing joints, a wrong
person, a stale revision and unchanged activation. The candidate remains
pending installation and physical tracking acceptance on Legion.

## Weaver motion model

**Modelo de movimiento** exposes the existing model and spatial reference,
prediction, relationships, collective dynamics and event settings. Its
tracking controls select the filter and configure bounded smoothing,
One-Euro or outlier rejection, along with the selected joints and their
acceleration limits. Each section writes only its own settings to the
active preset and requires its current revision. Model edits leave tuning,
voices, the source and activation under their existing controls.

The local Three.js worktable changed the model and fixed reference through
the existing gateway and workstation agent. A separate web projection
observed the result and changed the tracking filter back through the same
Lab state. The three-dimensional worktable received the new filter selection.
The 32-voice Unicode regression streamed a 172,711-byte projection through
the fixed agent. The Lab suite passed 36 tests. These checks used no physical
devices. Legion SSH reported no network route, so installation and use with
live tracking still require the receiving workstation.

## Weaver voice connections

**Señales del cuerpo → voces** controls the mappings inside the active
Weaver preset. The Stage patchbay has a separate owner and connects
instruments. The Weaver table lists the current voice connections and
their activation state. **Agregar ruteo** selects an existing voice, a
parameter and a registered signal. The Lab checks the current preset
revision, takes the signal unit from its registry, and saves a direct
connection in an inactive state. Explicit activation uses the existing
route compiler and retains the single active writer per voice parameter.

The local Three.js worktable created an inactive connection from zone 1
angular velocity to voice 1 gain and deactivated the existing connection.
The web projection observed both changes, explicitly enabled the new
connection and the worktable displayed it as active. The Lab's prepared
routes agreed with the confirmed preset. A stale revision and conflicting
active writer were rejected. A maximal fixture of 32 voices with long
Unicode names and 128 connections with 32 terms each produced a
219,218-byte initial projection. The selected workstation returned no
network route over SSH, so this change and its live audio acceptance are
pending.

**Editar conexión** opens the route's destination, mix, limits, smoothing
and missing-signal behavior. An individual input can select a signal and
edit its weight, offset, exponent, deadband and absolute-value transform.
The route editor can append inputs or remove one while keeping at least
one. Removal of an input is refused when it would change the positional
target of a preset macro. The connection editor also removes an entire
connection as an undoable preset edit. It refuses removal if a macro
targets that connection and rebases positional macro paths for connections
that remain.

When another connection already controls that parameter, the editor names
the current source and offers **Reemplazar la conexión activa**. This
checks the exact active connection and commits both activation changes in
one revision. The prepared router sees a single writer throughout the
transition. The local website and Three.js worktable observed replacement
in both directions. Removing a connection from the worktable also updated
a separate web visit that had the connection open.

The existing Weaver read route accepts a bounded `voice_route` selector
for a connection or an input. The gateway forwards it only on Weaver reads
to the fixed agent. Selection belongs to each viewer and stays outside the
preset. The existing typed actions confirm writes against the active
session and revision. A separate web visit and the native Three.js
worktable observed mix and transform changes in both directions through
the Lab. The receiving release needs the matched Lab web bundle, gateway,
agent and Holodeck client. These checks used no physical devices.

## Spatializer audio connections

The private operator profile includes the JACK microphone port and the
Zoom R24, internal audio or combined default output targets. Explicit
left and right output ports still take precedence. Changes apply on the
next component start. A new tmux session receives the selected launch
environment explicitly, including the desktop audio runtime path. Profile
editing does not start or reconnect an instrument.

Before a stopped Linux Spatializer starts, the receiver checks that the
selected JACK input, stereo outputs and optional microphone are present.
An unavailable connection produces a specific status in the native
Holodeck table and the web operator view. Correct the connection or
station profile, then choose **Reintentar**. Reopening a table with a
failed attempt shows the same status without starting another process.
If the audio service already runs, the operator can prepare its controls
separately using the current service.

An isolated startup through the native Three.js table, the protected
gateway and the fixed agent reproduced both missing-input and
missing-microphone failures before any process started. After two explicit
retries with the selected terminals present, the launcher started the
disposable audio and projection services and the table rendered their
A2UI controls. Reopening reused them. The operator's typed start action
also restored just the projection when the audio service was running.
This verifies the control path with synthetic JACK terminals and
loopback service responses. Legion's device path remains unqualified.
The matched Beacon Spatializer helper is `86713ee`.

The Linux Spatializer projection asks its own routing helper to observe
the selected JACK links. The table displays the selected input, stereo
outputs and optional microphone separately from OSC engine readiness.
It distinguishes an incomplete stereo path and a microphone that also
feeds a SuperCollider input from a direct path to the output. This is
observed connectivity. It does not establish signal level, sound quality
or microphone inclusion in an engine recording. No raw port identifiers
or graph data are sent in the instrument surface.

An isolated OSC receiver and disposable JACK graph verified both the
native Three.js table and web view. Both reported a microphone graph
change from the direct path to an additional filtered path. The protected
operator action saved both profile selections and rejected a stale
revision without requesting startup. An isolated tmux server with
different prior microphone settings passed the exact new profile to
a disposable loopback service, reached ready, and reused it on reopen.
Legion SSH reported no network route. Deployment requires the matched
Lab, fixed receiver, gateway and Spatializer helper `bea8bfb`.
Physical audio verification remains pending.

### Spatializer recorder observation

The private standalone adapter reads the recorder from SuperCollider
after a confirmed mix snapshot. Versioned optional queries match the
engine stream and a fresh challenge. The web and Three.js table show idle,
pending, recording, paused or unavailable. A lost reply leaves the state
unconfirmed. The existing 68-value mix snapshot remains unchanged.

**Grabar salida estéreo (hasta 60 s)** and **Detener y cerrar la toma**
use the v2 recorder's observed revision and take identity. A server-owned
directory contains the bounded takes, with at most eight files and a
free-space check before start. The command is sent once. Start is
confirmed against the selected take and a running recorder. Explicit
stop waits for the native close and requires a readable, nonempty stereo
WAV. Mere idle status does not claim that a file was closed. The direct
JACK microphone is outside the recorder's stereo output buses.

The local worktable started a simulated recorder and the web confirmed
the take. The web stopped the same take and the worktable reflected its
closure after the adapter read the synthetic WAV. The fixture omitted
the file on a second stop and the worktable reported that closure was
unconfirmed. Tests covered stale revisions, a different take identity,
missing capability and storage limits. This did not capture audio or
exercise the SuperCollider process on Legion. The matched engine, Lab
adapter, web renderer and Holodeck update await receiving qualification.

**Tomas guardadas** derives the catalog from the workstation's managed
WAVs after restart. The current writer's take, truncated files and links
are excluded. An edition binds the selected regular file to its observed
identity. It must still match when the download opens. The protected
gateway downloads it through the existing fixed receiver, with private
cache handling and the same transfer limits and concurrency controls.
Spatializer's web actions depend on the Spatializer connection, so a
disconnected Weaver session does not prevent downloading a take.

Chromium downloaded the same synthetic WAV from the web and native
Three.js button. The native action used the fixed gateway and agent.
The result matched the workstation bytes, and the gateway returned 404
for a different edition. Weaver was deliberately disconnected in the
web test. The restart test recovered the catalog and excluded an active
take while the recorder was running. Legion remains unavailable over SSH,
so installation and physical recording acceptance are pending.

## HarMoCAP capture and export profiles

The qualified HarMoCAP source projects the existing capture-profile library
into **Perfil de exportación** when there is a take that can be prepared.
**Preparar MP4** uses the profile's export settings and the existing exporter.
The selected edition is checked before the exporter starts. An intervening
profile edit invalidates the action. Older clients and **Estándar** use the
existing 720p at 30 fps default. The selector applies only to export settings
and selecting it does not start a job. The completed preparation shows the
dimensions and frame rate from its export report.

The native Three.js table submitted one protected-format action through the
local gateway and fixed agent. The separate web A2UI client received the
confirmed 320 × 180 at 25 fps result. FFprobe confirmed the generated MP4's
actual dimensions and frame rate. The regression suite covered stale
editions, default compatibility and exact reuse. The source is qualified
against a disposable synthetic take. Legion SSH returned no route and this
increment is pending installation on the receiving workstation.

The same library supplies **Duración o perfil de grabación** when a
supported source is ready. A profile supplies the duration, journal sampling
and buffer limits. The explicit camera checkbox controls whether the current
recording includes images, regardless of the saved profile preference. It is
off by default and the existing capture owner rejects camera recording on a
file source. The active recording shows its confirmed limit and image choice.

In a separate disposable Chromium run, the Three.js table selected the
52.5-second profile, started and stopped through the local gateway, and the
web projection showed the same recording and completion. The capture owner
received 12 Hz timeline sampling and a 32-block audio queue. The stored
camera preference did not enable image capture. The broader capture, export,
profile and A2UI suite passed 69 tests, including Shaper's PCM contract with
synthetic input.

**Guardar ajustes de esta toma** copies the observed recording and export
settings from the selected prepared video into the same portable profile
library. The action checks the session and edition. Creating a profile
cannot overwrite an existing name, and a partial video does not set the
recovered-prefix option on the reusable profile. The source recording,
calibration and video files stay outside the profile.

Chromium opened a saved video from the Three.js table, entered the name
with the native keyboard editor, and saved the profile. The separate web
projection received it with the original 52.5-second limit and the selected
export resolution. The two prior render jobs were unchanged. The capture,
export, storage, profile and A2UI regression set passed 81 tests.
Installation remains pending on Legion's established route.

## Interrupted HarMoCAP takes

The qualified source offers **Recuperar** beside a failed or interrupted
take with a confirmed Shaper recording identity. The action is scoped to the
current Lab session, take and observed recovery revision. It calls the
existing collector and Shaper recovery contract. Repeated or stale actions
receive a conflict. The room and web render progress, unconfirmed recovery
and the partial result from the collector, including a failure to persist it.
The original take keeps its interrupted status. No path or raw driver error
is projected.

In Chromium, the native Three.js table sent one recovery action through the
local gateway and fixed agent. A separate web A2UI client received the
partial result. The disposable test used a synthetic Shaper receipt for 256
samples and preserved one valid observation from a journal with a broken
tail. Tests also checked durable recovery, stale and repeated actions and the
original artifact hashes.

Once recovery has durable PCM and journal receipts, the table offers a
**Fragmento recuperado** entry. The visitor explicitly selects it. The
existing exporter revalidates recovered inputs and produces an MP4 marked as
partial. A stale recovery revision is refused before rendering. The export
status retains the partial label and the original take stays interrupted.
The native table selected a synthetic prefix and a saved profile, and the
web projection confirmed the 320 × 180 at 25 fps result. The local gateway
returned the same MP4 byte range as the workstation route. The capture and
A2UI regression set passed 76 tests. Legion remains unreachable on the
established route. Installation and recovery from a physical take remain
pending.

## Previously prepared HarMoCAP videos

The qualified source lists up to 24 completed saved exports in
**Videos preparados**. The inventory is rebuilt from completed export
manifests when the Lab starts. Selecting an entry checks the observed
edition and verifies the existing artifacts before changing the shared
selection. It uses the same review, download and copy controls. Switching
the shared selection retires the previous protected preview link. Partial
exports remain labeled as recovered fragments.

In Chromium the Three.js table selected one of two already rendered videos
from a fresh Lab process. The separate web projection received the same
video and the gateway served its exact byte range. The typed selection
created no render job. The regression suite covered stale selections,
changed artifact bytes and reopening a recovered fragment after restart.
Installation on Legion remains pending because its established route
is unreachable.

## Existing services, one receiving writer

The Home HTTP service uses its existing deployment capability and access checks;
Nicolas's selected instance is available to his existing paired-human audience.
Its private `STATE_DIR/control.json` contains only operator-selected receivers.
An HTTP caller cannot supply a machine address, user, credential, command, port
or file path. Each entry has `id`, `label`, `resource`, `address`, `user`, `key`
and `knownHosts`; credentials stay in private bounded service state, never the
package, Git or browser. Another pair deploys this same source through its own
Home capability and own resource bindings. Do not point Sai/Ani at Nicolas's
resource or assume that a daimon VM owns their workstation's devices.

The receiving Linux agent is a fixed executable, called through a new dedicated
SSH service identity. The selected key is restricted to the gateway address,
forced to this agent, and cannot forward, request a PTY or obtain a shell.
The only sudo grant runs that root-owned agent as the actual local operator,
with no arguments. Existing human administrative keys, SSH configuration and
broad sudo rules are preserved. `backend/install_transport.py` is an explicit
operator installation tool: public key plus a private receiving JSON with
`operator` and `gateway_address`. It does not start at skill read or create a
browser identity, login or pairing system. Non-Linux installation remains with
the receiving operator's actual native route; the script refuses before mutation.

The agent exposes `status`, `start`, `configure` and the fixed A2UI operations
below, with closed validation.
It imports the existing `scripts/open-harmonic-lab.py` service functions; no URI
registration is required. It reuses the existing finite controller, Spatializer
and body launchers. The body component contains Weaver, HarMoCAP and its managed
Shaper. Camera/tracking is chosen later inside that interface. Missing or
unselected guitar/audio components do not block the other selected services.
A ready component is reused without restart. Host readiness is not physical
camera, motor, USB wiring, listening or tracking acceptance.

`start` creates one bounded receiving job and returns acceptance separately from
readiness. The UI updates actual service state and shows receiving failures.
One latest job, two fixed lock files and a 32-request idempotency ledger bound
control state; retries of a retained ID do not launch another job. Existing
component sessions retain their eight-hour maximum, owned-only Ctrl+C cleanup
and one 1 MiB latest log tail per component. No global Stop or model wakeup is
part of this operation. Control-job state expiry is not an excuse to stop an
unrelated or user-owned process.

## Audio and optional instruments

The body-only launcher requires the existing Weaver, Shaper and
HarMoCAP dependencies. It uses Weaver's own bounded log writer and
does not require the Spatializer checkout. **Sin audio** starts the
owned Shaper in its silent mode and preserves the configured output
device for future starts. The body session handles terminal hangup
through the same owned-process cleanup as an explicit close.

An isolated Linux receiving trial began with the service stopped and
without any installed guitar or Spatializer. Opening HarMoCAP in native
Three.js sent one body start to the fixed agent. The actual launcher
built and started Weaver and its owned Shaper, reported audio disabled,
and streamed HarMoCAP with the camera off and no source selected. The
protected web Weaver view reused the session without another start.
A terminal hangup stopped the owned processes, leaving neither port
listening. The trial used the selected YOLO26n checkpoint
(`eb3bb826`), with no inference or capture. Installation and verification
on Legion remain pending.

The receiving profile remains `~/.config/harmonic-lab/launch.json`. The panel
edits selected instruments and the existing native/JACK/auto output configuration
for **future starts**, without restarting or retuning an active performance.
No receiving device names are baked into the shared package. Reuse actual
PortAudio/CoreAudio/JACK inventories and preserve personal presets/calibration.
The candidate adds **Sin audio** for Weaver and Shaper. That profile starts
the existing instrument and its owned Shaper in `--no-audio` mode, without
opening an output or changing the saved output device. The projection shows
audio as disabled. Select the regular audio backend before the next start
when listening is required. Spatializer keeps its separate input and output.
The three exact Linux JACK ports or the native CoreAudio device names remain
explicit. Never silently substitute another camera/microphone or infer hardware
from an accessible static UI. Body uses the host camera; Rostro uses the visiting
browser's camera. Model selection still uses the existing explicit `--checkpoint`
route; this panel does not claim a model selector.

The interface links intentionally target the selected receiver's localhost;
open them from that receiver's browser. The authenticated web control endpoint
can be reached elsewhere, but this does not proxy the instrument UIs onto another
computer or a phone. Open is disabled while readiness is absent. A disconnected
receiver cannot be started through an unavailable transport; the panel reports
that condition rather than inventing success or opening a closed port.

## Source, deployment and recovery

The pending Legion receiver candidate is the Weaver branch at
`134faf292fa8`. The retained receiving archive starts with `8c2ca43069b2`.
It carries the 19 changed receiver source files and the fixed agent.
The offline read-only receiver check verifies the candidate hashes and
distinguishes baseline files, already-current files and local
divergence, including on a partially updated checkout. Its controlled
trials left all source files and unrelated operator settings intact.
Use the exact candidate against Legion's actual checkout when access
returns. The archive and trial do not represent an installation.

The matching Spatializer receiver candidate is `86713eec211f`, with
archive digest starting `3e53aa1409b6`. It carries the six changed runtime
files for the launcher, routing, DSP and web interface. Its read-only
check passed against upstream files, a partially updated checkout,
an already-current checkout and a checkout with an unrecognized local
edit. All 17 selected launcher, routing and tuning tests passed.
Neither receiving package has been applied to Legion.

The current protected panel returns online status for the gateway
itself and reports Legion offline. The established Linux SSH path
returns “No route to host” through the existing ZeroTier interface,
so the receiver checkout, physical devices and real instrument trial
remain unobserved in this pass.

The camera adapter accepts legacy opens by device index and only forwards
an expected revision when the caller supplies one. Typed A2UI opens still
check their observed source revision. The regression and the baseline
comparison use a synthetic camera, without capture.

When qualifying the candidate in a virtual environment containing an older
Weaver installation, prepend the candidate `src` to `PYTHONPATH` before
running pytest. Pytest's own path configuration reaches the test process,
while the research workers inherit the environment and can otherwise load
the installed copy. Multiview's version checks correctly rejected that
mixed run. The same worker tests passed when both sides used the candidate.
The Lab and Stage WebSocket selection then recorded 541 passes and one
skip across two runs, resuming at the first case beyond the initial
timeout. The repository-wide run remains incomplete. Its aggregator
failure also reproduced on the migration baseline, and the Pads
WebSocket case was interrupted after the suite stopped advancing.

`laboratory-control/index.html` and `app.js` are the single frontend source;
`backend/main.js` is the Node24 HTTP adapter; `backend/agent.py` is the receiving
operation writer. The deployable Home bundle flattens the frontend beside the
Node entry with the existing closed `service.json` package contract. Use the
normal `daimon-home publish` and `daimon-home-service --request` route, exact
predecessor and private audience. Do not package receiving configuration or keys.
The public alias delegates to that authenticated route, never an unauthenticated
local-write or administrative SSH endpoint. Retain one current and one previous
package plus the exact deployment receipt; bounded service storage is enforced
by the existing receiver capability.

Code rollback preserves receiving profiles and live instruments. Removing the
transport later withdraws only its dedicated account/key, fixed agent and narrow
sudo fragment after its own job has finished; it must not alter any pre-existing
human login. Restoring UI code does not stop a motor/camera/audio operation.

## A2UI service and profile controls

The operator surface uses the same workstation snapshot and scoped start and
configuration operations as the control panel. It opens from the panel home and
from **Operación del Lab** at the Weaver worktable. Opening the operator
surface only observes. A service starts after an explicit operator action.
Individual instrument tables keep their existing on-open preparation policy.

- `GET api/a2ui/operator?host=<selected-id>` reads the Basic Catalog document.
- `GET api/a2ui/operator/events?host=<selected-id>` streams confirmed changes.
- `POST api/a2ui/operator/actions?host=<selected-id>` accepts typed start and
  profile updates under the existing Home access and CSRF checks. A save checks
  the last observed profile against a fresh read while holding the gateway's
  existing per-workstation operation slot. Direct local file edits are outside
  that slot. Use the host writer for ordinary profile changes.

Build the web operator bundle using the A2UI Lit and Web Core dependencies
already pinned in the Holodeck checkout. Include the generated
`operator.js` alongside `app.js`, `index.html` and `main.js` in the
existing service package. Catalog templates and the operator model stay at the
gateway. The native agent and its launcher retain ownership of the effects.

```sh
NODE_PATH=../holodeck-harmonic-lab/node_modules \
  ../holodeck-harmonic-lab/node_modules/.bin/esbuild \
  laboratory-control/operator-web.mjs --bundle --minify --format=esm \
  --outfile=laboratory-control/operator.js
```

Gateway release `a55c473f5949` serves the operator document and the exact
web bundle with the existing audience. Chromium rendered Legion's profile
in read-only mode. A separate isolated gateway and receiver fixture
confirmed the bidirectional web and Three.js service starts, successful
profile save, stale profile rejection and CSRF refusal. Live profiles and
devices were left as observed.

## A2UI receiving route

**Abrir aparte** on a Holodeck table opens its selected instrument in
the protected web panel. Once the selected workstation confirms readiness,
the panel renders the instrument's A2UI document in place using the same
catalog renderer as the operator view. It uses the same event stream,
typed actions and receiving revisions as Holodeck. Losing the connection
disables the controls until a fresh document arrives. Changing the host
closes the previous subscription and discards its local view.

Guitar status is read-only through this gateway. Its local controller
link remains available when ready. Rostro's local reader remains the
entry point for camera use. HarMoCAP observes its existing preview and
prepared take references without starting capture when the page opens.

Home release `74fa59097b04` also exposes Weaver preset files in the
protected web view. Choose a saved preset before downloading its exact
edition. Choose a JSON file of up to 256 KiB and press **Guardar preset
nuevo** to add it to the shared library. Import does not apply the
preset. An isolated Chromium trial downloaded the selected edition,
imported a new preset and observed it appear in the native Holodeck
picker without changing the active preset. The same trial rejected an
oversize file before sending it. The installed web assets matched the
release, anonymous projection reads still returned 401 and Legion was
offline. The immediate rollback is `f72eb200c7f4`.

Protected Home release `f72eb200c7f4` serves this web client and
gateway. An isolated Chromium trial used Weaver's actual API and
restricted agent with a loopback transport substitute. A web master
gain edit appeared in the native Three.js table. The table restored the
gain and the web reflected the confirmed value. Shaper, Rostro and
HarMoCAP rendered their actual A2UI documents, the operator view still
opened, and the Guitar fixture exposed status without device actions.
The receiving check matched the three served assets and found that
anonymous instrument requests still return 401. Legion was offline.
The preceding package `afb734800db8` remains the rollback.

For an authorized receiver running the Lab A2UI branch, the Home host entry
can select supported surfaces through `projectionSurfaces`, for example
`["weaver"]`. An absent or empty selection leaves the old panel behavior and
grants no A2UI route. Only assign this selection to an audience already
authorized to operate those instruments on that receiver. The current panel
relies on its enclosing Home audience, so a service instance with multiple
receivers must keep them within that already authorized audience.

- `GET api/a2ui/weaver?host=<selected-id>` returns the instrument's A2UI snapshot.
- `GET api/a2ui/weaver/events?host=<selected-id>` streams A2UI envelopes in
  Server-Sent Events. Each connection opens with a fresh `createSurface`
  for the selected instrument and then receives the same incremental updates
  as the local WebSocket. Reconnects start from the current state.
- `POST api/a2ui/weaver/actions?host=<selected-id>` sends the A2UI action
  envelope with the existing `X-Lab-CSRF` header. The receiver returns the
  Lab's action result or its conflict status; the transport never retries
  a write.

The same contract recognizes `shaper`, `rostro`, `harmocap` and `spatializer` when selected.
Weaver, Shaper, Rostro and HarMoCAP use port 8765. The Guitar read projection uses the existing
controller on port 18879. Spatializer uses the loopback projection on
port 5051 and the existing OSC engine independently of Weaver or Shaper.
The restricted agent contacts only these fixed endpoints. It cannot forward arbitrary
requests or choose a port, and checks that each action targets the selected
surface. The Lab remains responsible for validating the command and checking
its current session or engine revision. Concurrent snapshot reads of the same
surface share one request and a one-second cache. An action invalidates that
surface's cache. Reading a surface never starts a service.

The Weaver station opts into the panel handoff with
`?service=body&projection=weaver`. The Shaper table uses
`?service=body&view=instrumento&projection=shaper`. Its projection edits
output level and voice gain, mute and solo through the same preset
revision writer as Weaver. It does not expose body or video controls.
The Weaver table opens HarMoCAP with `?service=body&projection=harmocap`.
The HarMoCAP web reader can stage a browser-selected file in the same
opt-in preparation queue. The device-local route accepts one upload at
a time with the observed session and source revision. The browser queue
holds up to eight files or 512 MiB total. Originals remain available to
the tracking library. Archive or remove unused originals from
`video-inbox/browser` only after checking that saved videos no longer
refer to them. Upload merely stages a file. The typed preparation and
selection actions are separate. Chromium on the isolated Legion receiver
staged a generated clip, prepared it with a synthetic worker, selected it
paused and received the original bytes through the existing range preview
route. The preview accepts only the current verified generation inside the
opt-in inbox. Legion adopted source patch `336b58ae7ed3` through the
owned body launcher while no source, capture, export, preparation, voices
or connected clients were active. The service returned ready with the
same saved configuration and JACK profile. The rebuilt browser entry
was served and a request bound to the old session returned 409. The
existing gateway also read the new HarMoCAP event stream. The live
receiver leaves the optional inbox disabled, so upload remains hidden
there. The previous source is under
`body-browser-upload.rollback.previous` in the workstation's launcher state.

The receiver must confirm the HarMoCAP projection independently from Weaver.
The native link on that panel opens `?mode=a2ui&surface=harmocap` on the selected
workstation. Start or reuse the shared body service through its configured
profile. HarMoCAP lists up to 32 ready videos in the running Lab by name.
Switching one uses the existing source and transport and opens paused. An
active host camera hides the picker and prevents switching to video.
The separate library picker offers up to sixteen indexed videos that
are not already loaded. The native video owner verifies the original
content hash and the saved tracking generation. A missing original or
invalid cache fails visibly without starting a new extraction. A
previously selected library video also restores paused after restart.
An explicit HarMoCAP action can select a named camera, set its orientation,
and start it on the selected workstation. It can also turn off the active
camera. The host rejects stale source revisions and changes during recording.
Opening the table reads availability and starts or reuses the service.
Camera activation requires a separate action. The HarMoCAP candidate
also prepares tracked sources from the selected workstation. Create a
`video-inbox` directory under the Lab's configured data directory to opt
in and move the complete selected originals there. Only regular supported videos
up to 512 MiB among the first 64 entries are offered. Originals stay with
the operator. The room sends a selection identifier and never transfers
the file, its local path or tracking frames. Preparation uses the
workstation's existing perception profile and one extraction slot. It
leaves the current source and transport in place, publishes progress,
supports cancelling the identified job, and offers the result for explicit
paused selection. Keep the original available for later replay. For a selected tracked MP4, M4V or WebM from that folder, the workstation's
local A2UI page can show the original muted. Play, pause and seek follow
the shared Lab transport and the file route checks the active session,
job, generation and original file identity before serving ranges. The
gateway relays the same active preview to the workshop's existing
authorized audience. It allows only the three identities from
that station's surface, verifies a single bounded 4 MiB range, admits at
most two concurrent video requests, and releases the transport on client
disconnect. The isolated qualification used a generated original. The
gateway and the fixed Legion agent now accept the bounded media route.
Gateway package `d3233524817c` uses the same protected app and immediate
rollback `b136b2a0ae1c`. The installed agent digest begins
`d6b85880e78f`, with predecessor `2852cdc391ca` in its
`harmonic-lab-agent.rollback.previous` file. The actual forced SSH route
returned the receiving 404 for an unknown preview, the gateway rejected
an invalid range with 416, and the anonymous HTTPS request returned 401.
The JACK body receiver later adopted the combined A2UI update. An
actual 206 through the live media relay and a paired Holodeck visit
remain to be verified.

Legion adopted the indexed host camera action in patch `da3beb17a86b`.
The existing launcher took the idle body service from stopped to ready
with the saved configuration and JACK profile. The authorized gateway
stream and Holodeck's Three.js worktable rendered the index and action at
1450×885 and 390×844. The live check opened no camera. In an isolated
Legion process, Chromium and the Three.js control chose different
simulated camera indices on the same session, shared the failure state
and rejected a stale action. The source preimages are retained under
`body-camera-index.rollback.previous` in the workstation's launcher state.

Legion adopted take delivery in patch `e38e9cf47c51` at an idle body
lifecycle boundary. The authorized HarMoCAP stream reopened, the service
kept the saved configuration and JACK profile, and the old session's
copy action returned 409. The running session did not have a prepared
export selected. In the isolated Legion trial, a native Holodeck control
copied a generated MP4 through the installed GIO adapter and Chromium
showed its verified result. Repeating the confirmed action reused the
same delivery. A separate failure test verified an uncertain copy without
replaying it. The projection offers existing destinations without publishing
their URIs or artifact paths. The desktop selector continues to register new
destinations on the workstation. Drive delivery has not been exercised
against the selected account. The preimages are retained under
`body-take-copies.rollback.previous` in the launcher's state.

Legion adopted prepared-take playback and download in patch `b99b4e6c9c04`.
The normal body service returned ready with the same saved configuration
and JACK profile. The rebuilt workstation web entry was served. Its
download route rejected the old session. The actual fixed Home receiver
returned 404 for a missing preview and anonymous HTTPS returned 401.
Protected Holodeck release `b1eb5c79f533` includes the native take player.
An isolated generated clip decoded in both projections through the
existing bounded range adapter. Two Three.js frames changed in the native
worktable; the web download matched the original bytes. Switching away
from the prepared export removed the players and invalidated its URL.
The live session had no export selected, so positive playback through
the installed protected path still awaits a receiving clip. The body preimages are
under `body-take-playback.rollback.previous` in the launcher's state.

Prepared-take downloads use the same authenticated surface and selected
workstation. Gateway `2e99086a4a71`, Legion agent `156c5a1914a6` and
Holodeck `c90201a588ae` add this path. It streams an exact current MP4 or
MKV from the body owner, pins the session and export digest, and accepts
at most 512 MiB, one active download per workstation and two in total.
The gateway applies backpressure, closes its receiver on disconnect and
withholds the last chunk until the receiver confirms completion. Transfers
over the limit can use the workstation web projection. The isolated
qualification downloaded the MP4 from the native Three.js table,
verified a 6 MiB transfer through the same code and read 404 for a stale
export and another workstation. The installed fixed receiver returned 404
for an unbound take, anonymous HTTPS returned 401 and the body service
remained ready. No live export was downloaded. The preceding agent
executable is retained as `harmonic-lab-agent.take-download.rollback`;
gateway `a55c473f5949` and Holodeck `b1eb5c79f533` are the prior packages.

The staged body update combines the cumulative source patch against
the installed overlay and the 20-file A2UI UI build. An isolated
loopback process on Legion used the installed Python environment and
served the exact UI hashes. Starting with no source, the typed actions
prepared a synthetic video, opened it paused, returned a checked HTTP
206 and reflected a native seek in the HarMoCAP surface. Neither audio
nor camera was opened. The temporary source copy and process were
retired. The normal body service and its current profile were
preserved. The staged rollout retains the existing face assets and
requires checking the exact source preimage before switching at the
body lifecycle boundary. The isolated HTTP result does not establish
live media routing through the fixed receiver.

Legion subsequently completed the stopped-to-ready update with patch
digest `046cc09d0566`. The installer observed no source, recording,
export, active voices or connected body clients before releasing the
owned body launcher. The ordinary launcher rebuilt and started the
receiver with the unchanged JACK profile. The persisted configuration
and its revision matched their preimages. A process restart creates a
new session identity. The first candidate was rolled back when an
incorrect check expected reuse of that identity. The corrected activation
verified the new identity, exact persisted configuration and available
Weaver, Shaper and HarMoCAP surfaces. Through the real protected gateway
and forced SSH receiver, HarMoCAP returned its initial event and rejected
an old session action with 409. The rollback preimages are retained
under `body-a2ui.rollback.previous`. No source, camera or recording
was started. The standalone Spatializer audio service was left stopped.

With a recent observation from the current camera, HarMoCAP selects and
calibrates a tracked person through the same Lab runtime. Weaver reflects
the current person and confirmed calibration. Changing camera, losing
the observation, or changing the calibration invalidates an older action.
HarMoCAP starts and stops a take through the existing Lab recorder. The
panel waits for the current source and offers bounded durations from thirty
seconds to five minutes. The sound and journal stay on the workstation.
The image option is off by default and only offered for an active host
camera. Weaver observes the native recorder's progress and confirmed close
or failure. Existing native export, recovery and destination controls
operate on the same takes.
The HarMoCAP projection includes a bounded review of recent takes. It
lists incomplete and sound-only takes without offering a video operation
for them. Preparing a confirmed video uses the existing single export
worker and can reuse its verified preview. The action and cancel compare
the observed job identity. Files, paths and browser destinations remain
with the native Lab. The protected panel does not relay recorded takes.
Spatializer uses
`?service=audio&projection=spatializer`. Only after observing a selected,
projection-enabled receiver ready, the framed panel sends its same-origin
parent `harmonic-lab-ready` with the selected host and existing CSRF value.
The parent verifies the frame and origin, then opens the live surface. When
the operator changes host before the handoff finishes, the panel sends
`harmonic-lab-host-changed` so the parent discards the old attempt.

For an authorized Spatializer station the panel requests `service: "audio"`
with `projection: "spatializer"`. The receiving job starts or reuses
the existing audio component and then starts or reuses the projection
through its own eight-hour launcher session and bounded log. Its readiness
requires the authoritative OSC state, even if the older Spatializer web
interface was already up. This launch leaves the guitar controller and
the body laboratory untouched. When the existing audio profile has no
compatible input or output, the station reports the failure and offers a
manual retry. Starting the projection does not select a signal source or
activate recording. With the candidate standalone adapter, Capa natural
can load or stop a staged WAV and set its level explicitly. It uses up to
64 entries in the selected Spatializer checkout's `assets/nature-samples`
library, with regular WAVs up to 96 MiB. Missing files leave the rest of the
station available. The launcher supplies the fixed directory, and the
A2UI action carries an opaque selection and the last observed layer
identity. The engine owns the loaded sample and confirms the result. The
standalone adapter also reads the existing `configs` preset library.
It binds a preset selection to its exact on-disk bytes and the engine
stream and confirmed mix. Snapshot reads advance the engine sequence
without changing the mix, so that sequence is not used for this check.
Apply sends one validated OSC bundle and requires
readback of all requested controls. A historic preset with an invalid
or missing filter width leaves that band at its current engine width.
Save writes a new compatible JSON file from the confirmed engine mix.
Existing files and their sensor mappings are preserved. This tab
operates on the spatial mix. Local sensor mapping stays in the existing
local interface. The corrected preset authority was installed in
Legion's checkout with exact patch digest `5c014d90e7ab`. The stopped
Spatializer will use it on its next normal start. The running body
process retained its owner. The isolated Legion qualification used
the actual 68-control SuperCollider engine on dummy JACK, including
solo, bundled apply and restore, confirmed WAV load and stop, and
a stale preset refusal. Its preimages are under
`spatializer-mix.rollback.previous`.

The updated receiver candidate requires the same
confirmed core controls in health and the surface. When an existing
projection temporarily loses its OSC engine, a retry waits briefly for
that adapter to recover and reuses it. A failure leaves the legacy
interface available and explains in the room that the station's controls
could not be prepared. An unrelated port owner is preserved.

For H.B. Guitar, `?service=guitar&projection=guitar` opens the existing
controller and mounts its surface if the receiver has the candidate A2UI
controller installed and the projection is selected. The Home adapter and
receiver deny Guitar action requests. The state subscription exposes no
serial logs and never opens the board. Start, Stop and Save still belong to
the device-local controller. Its candidate `/a2ui/` page uses the same
React Basic Catalog renderer as the Lab and sends typed actions only to
the device-local service. The separate `guitar-local` surface is outside
the gateway allowlist. A receiver with the previous release keeps its ordinary
controller link.

Holodeck `5c5e67bd3276` binds the Guitar projection's Mecanismo, Arranque
and Soporte tabs to the corresponding parts of the selected Home model
edition. The paired room opens the model through the existing Home
review reader. In the Chromium fixture, all three tabs highlighted their
parts while the installed controller reported the observed USB state.
Changing tabs is local presentation and sends no control request.

Legion accepted the updated Guitar controller and restricted agent on
2026-11-27. The configured Home caller exercised its actual forced SSH
credential against the fixed agent and received installed readiness, the
Guitar snapshot and the first live event. The installed agent SHA-256 is
`69714a51a39518b7e0eaee4760c39b5f260412a6189f48c5cc4b3e82febbf857`.
The exact predecessor remains beside the installed agent.

Home deployment `harmonic-lab-a2ui-guitar-c8bea0b6` completed in the
existing protected service. The package digest begins `c8bea0b6` and
the immediate rollback digest begins `c262142c`. The protected App and the
public navigation alias retain their existing identities and audiences.
This first operator profile enabled only the Guitar projection on Legion.
The package keeps the workshop path and instrument deep link, explicit
request acknowledgment, and the existing voice-input setting.

Home deployment `harmonic-lab-weaver-readiness-91c1d26c` and Legion agent
`8e997d92` require a valid A2UI 1.0 snapshot for both the Guitar and Weaver
handoffs. A legacy ready Weaver page still has its usual interface link.
Opening an unselected station makes no automatic request. A failed start
shows a manual retry, and refreshing does not repeat it. The Sin audio
setting is offered only when the receiver's launcher reports support.
The installed Legion launcher still uses its saved JACK configuration.
The rollout retains the prior Home package `c8bea0b6` and the prior agent.

Legion then built and adopted the Weaver A2UI overlay based on `ac9ec67`
over its existing `f627f34` checkout. The native dependency and model
preflight passed. The local instrument entry and router launcher were
preserved. Only the launcher capability flag was added to that wrapper.
The exact source patch and wrapper preimage are retained for rollback.
Home now selects Guitar, Weaver and Rostro through the same protected
receiver. The panel offers Sin audio, with JACK still saved. Guitar was
ready, Weaver and Spatializer were stopped, and their projections did
not report readiness. No live audio or camera was started for the
rollout.

Holodeck release `ddaa5df2cb82` now enables Weaver at its existing Beacon
table. A temporary session on Legion started the ordinary body launcher
at the standard Weaver and Shaper ports with audio disabled. The panel
changed from stopped to ready and served Weaver and Rostro. Two event
streams over Home's existing restricted receiver followed the same typed
gain action and the restore. The same operation with a stale revision
returned 409. A Chromium station trial adopted the already running
receiver, showed audio disabled and closed without sending a start.
The trial kept the saved JACK profile. A human visit and a start initiated
from the protected room remain pending.

Rostro is available from the Weaver table in protected Holodeck release
`3ab07a91c1e3`. Panel `50c5db775d90` and the installed Legion agent wait for a
confirmed Rostro projection before opening its shared tuning controls. The
panel reuses the existing body launcher, and provides a separate link to the
reader in the local workstation browser. The room iframe blocks camera and
microphone requests. The browser continues to own capture and trial consent.

A Chromium panel fixture verified the single body start request when
authorized and stopped, and explained unavailable or unselected controls.
The actual Legion body launcher went from stopped to ready with audio disabled
and a disposable data directory. Two Chromium station views reused it, changed
40.4 Hz to 40.5 Hz and restored the value. The production panel transported
both actions and the native tuning API confirmed them. The session stopped
and its data was removed. This was a technical fixture with the installed
receiver, without physical devices or an authenticated participant room visit.
The panel rollback is `f8e4e846647d` and the receiving rollback is
`agent-before-rostro.py`.

The installed Legion web bundle supports `/?mode=a2ui&surface=harmocap`.
Weaver and HarMoCAP observe the same play, pause, seek and person selection.
HarMoCAP adds tracked-video calibration through the existing Lab runtime.
The names and status are projected without including a frame, path or
measured torso scale. Chromium verified the production bundle with a
disposable tracked-frame fixture. A separate receiving trial verified the
installed bundle, native calibration record and stale-write rejection on
Legion. The receiver was idle and stayed idle after qualification. The
protected panel `f44419afaa13` and the Weaver table in Holodeck
`8e71bc158ad6` now expose the dedicated surface. A disposable tracked
video on Legion confirmed that HarMoCAP can start playback, Weaver sees
and pauses that playback, and calibration reaches the native owner. The
protected route requires the existing audience. After fixture removal, the
panel returned to stopped and reported the projection as unavailable. A
browser fixture verified one start request from stopped and no automatic
retry. A human room visit and live camera calibration remain pending.
Panel rollback is `50c5db775d90`; the agent rollback is
`agent-before-harmocap.py`. Remove only `harmocap` from the selected
receiver if withdrawing the surface. The receiving record also retains `index.before.html` and `backend.patch` for
rollback. The six new content-addressed browser assets leave the preceding
bundle available while existing browsers finish their work.

The next Legion receiving patch adds ready-video selection to that same
HarMoCAP surface without replacing the Home or room package. Chromium
switched between two completed sources through the installed transport.
The open Weaver view adopted each source and the native Lab verified
each selection. The fixture restored its former source and closed the
projections. The receiver has the reversible `receiver.patch` under
`a2ui-harmocap-sources`. A live camera and the workstation's saved media
were outside the test.

The next Legion patch enabled the named host camera lifecycle on the same
route. A Chromium station fixture selected a camera and a ninety-degree
orientation, and Weaver saw the camera source. A simulated unavailable
camera produced an in-context error and the operator returned the Lab to
an idle source. The fixture used the installed app and restricted Home
transport with an injected device inventory and camera. It made no
physical camera, microphone or audio requests. Roll back with the
`receiver.patch` under `a2ui-harmocap-camera`. Real inventory, capture,
live calibration and physical output require separate receiving evidence.

The subsequent live calibration patch used the installed Legion backend
and the protected Home transport with synthetic observations. Chromium
selected the second person and calibrated that person from HarMoCAP.
The open Weaver station displayed the selection and calibration, and
the Lab confirmed the current stream and calibrated person. Local tests
also rejected an expired observation, another camera stream and a
replayed calibration. The reversible patch is `receiver.patch` under
`a2ui-harmocap-live-calibration`. No physical camera or recording was used.

The next Legion patch added explicit start and stop for a bounded recording.
Chromium used the installed Home transport and Lab collector with synthetic
camera and Shaper adapters. HarMoCAP started and stopped one take. Weaver
displayed the same capture and confirmed close, and the native capture state
confirmed the recording had camera images disabled. Local tests rejected
stale requests and reported an unconfirmed Shaper capture without stopping
the other recorder. The reversible patch is under `a2ui-harmocap-recording`.
That trial excluded physical recording and export.

The take review patch used the installed Home transport and native encoder
on Legion. An isolated one-second video with generated PCM produced an
MP4. Two Chromium station views observed the same completion, and the
native artifact route served the verified file. Requesting the same MP4
reused its export ID. Local API tests also verified stale action rejection
and refused to export an audio-only camera take as MP4. The reversible
patch is under `a2ui-harmocap-takes`. No existing takes were used.

The persisted video picker was qualified through the installed Legion
transport using an isolated library. The station opened an indexed video
from a fresh process, and Weaver saw the same paused source. The native
state confirmed a cache hit, with the fixture configured to refuse worker
startup. Local tests also reopened the last selected library video after
restart and rejected an original that changed contents. Roll back with
the patch under `a2ui-harmocap-library`. New video ingestion still uses the
native Lab.

The Shaper table followed in Holodeck release `2de3b1a412a0`, with Home
panel `f5fc2795` and Legion agent `0c563744`. A temporary device-free
run through the ordinary Legion launcher served both Shaper and Weaver.
Chromium opened and closed the dedicated mixer. The installed Home
transport delivered a typed output-level change to both streams and
rejected a stale write. The test restored the original level. Acoustic
acceptance and a human visit to the installed room remain pending.

The Spatializer table followed in Holodeck release `8b4741435299`.
Legion's receiving launcher adds the projection-only start and excludes
the Guitar controller from an audio-only start. Its active launcher digest
begins `e3d5be62`. Home selects Spatializer on the existing protected
receiver. The preceding launcher wrapper and Home configuration are
retained for rollback.

Legion ran the real Beacon engine on a named JACK dummy server, with no
physical capture or output. The station mounted the ready OSC-backed
surface in Chromium. A legacy web master-volume write reached two
independent Home streams. A stale write returned 409, and a typed action
restored the original value in the running engine. The temporary
processes stopped. The panel again reported stopped, with reads of that
projection returning 503. The ordinary user-selected R24 startup and
listening remain pending.

The installed Home process read Legion through its restricted SSH route.
At 02:31 UTC it reported Guitar ready and both audio and body stopped.
The backend returned the Guitar A2UI 1.0 snapshot and first live event
from the controller with the source-bound model version beginning
`750753c3`. It refused a Guitar write and hid unselected Weaver. The
public HTTPS boundary refused an anonymous Guitar read. In Chromium a
station fixture attached the actual Holodeck Guitar candidate to that
installed backend. It displayed the disconnected USB status, mounted the
projection in place of the iframe and closed it without write requests.
The protected service denied the temporary CompAII reader under the
existing paired-human audience. The installed room, paired-human HTTPS
stream and model asset loading remain to be qualified.

The same Legion readback found the existing checkout at `f627f34`.
Its tracked launch and desktop changes include the `view=instrumento`
entry and recovery of the operator's PipeWire runtime. The candidate
incorporates both. The installed local launcher also mentions a separate
headless router on port 8767. The receiving update restores its finite
launcher and single bounded log from `e04b627`. The router is independent
of the body session and can run without a camera, output device or guitar.
It remains unselected until enabled in the receiver's ordinary settings.
This receiver is for preparation. The [room architecture](ARCHITECTURE.md)
defines how the panel selects a connected performance Stage and keeps that
same identity across views and actions.

The installed Stage now reports `runtime_mode` in health and `runtimeMode`
in its A2UI state. The independent launcher reports preparation. The live
stack marks its own connected engine as performance after adapter bring-up.
A disposable Stage in Legion's installed environment reported preparation
with the same identity in health and both projection streams, confirmed an
authoring action through the native socket, and exited. The performance
path passed software tests with an injected engine. Physical instrument
qualification remains pending. The receiving
rollback is the reverse of `stage-context.patch` in the router record.

Protected panel `f8e4e846647d` and Legion agent `9fc0ea5c30ac` prefer
the existing performance Stage when it is ready. Opening a new router view
can use preparation when no performance is running and preparation is enabled.
The current session identifier stays with each typed action and with a pinned
read or event stream. If the session ends, its action returns a conflict and
cannot reach the other Stage. The native patchbay link opens the selected
instance. The saved Legion profile still disables preparation. An installed
readback confirmed the ready-only link policy, unavailable stale session and
unchanged private audience. The panel rollback is `b918ea226e7f`; the receiving
record retains `agent-before-stage-binding.py` and reversible `stage-pin.patch`.

Two isolated Stage processes verified preference, independent revisions, and
stale-session rejection using the installed Legion agent. A Chromium fixture
used the Holodeck renderer and actual A2UI gateway with local transport in
place of SSH. After a successful live write, it showed the ended session in
place and requested the same session on reconnect. This client change is
recorded as Holodeck `37c6e3b` and is served in protected release
`d35a9404d82b`. The protected browser bundle was compared byte for byte.
Authenticated room and physical signal verification remain pending.

The `router` A2UI surface talks to the same Stage factory as the native
patchbay. It reads the active scene, paused-output status, named scenes
and active-scene routes. Its typed operations switch scenes or enable
and disable an existing route against the active Stage revision. It can
also create an empty scene or duplicate the active scene without activating
the result. Stage stores those scenes for the life of the router process.
The private name draft stays in the individual projection while confirmed
scene changes reach other open projections. Ruteos can prepare a route in
an inactive plain scene with up to eight inputs from the Stage registry.
Stage validates destination parameters, combines inputs by mean, sum,
minimum or maximum and maps the combined signal into the destination's
declared range. The projection also edits an existing `scale_range`
step's output endpoints, including reverse mappings. The scene remains
inactive and the edit compares the exact route version even when a view has
already received a newer Stage revision. The native patchbay retains the
other transforms, weighted or order-sensitive combinations and generated
scene geometry. On
Legion the ordinary launcher moved from stopped to ready, reused its
running service, and switched a temporary empty scene through
A2UI. The native Stage socket confirmed the change and the receiver
refused the stale action. The test process exited and discarded the
temporary scene. Holodeck release `8eaacabc7713` opens the independent
router from Weaver's table via **Abrir Ruteos**. The table reuses the same
protected panel and makes availability depend on the selected workstation.
The saved Legion profile still disables it. The remaining editor operations
use the native Stage editor.

**Quitar ruta seleccionada** in the A2UI candidate uses the existing
Stage delete operation for an inactive scene. The selected identity
includes the scene and route versions. Stage checks the observed session,
revision and route version when it commits. An isolated Chromium trial
removed one draft route in Three.js and the protected web projection
reflected it on the same stream. The receiving tests rejected a stale
selection and an active-scene target. The active route, activation
generation and output were preserved. The control is in the pending
Legion package.

The installed route authoring update on Legion used the existing HarMoCAP,
MIDI, ECG, Beacon Spatializer and Shaper declarations in a disposable
Stage. It committed `midi.modwheel` to Spatializer band 3 in an inactive
scene, preserved the activation generation and rejected a stale write.
The initial projection was 63,944 bytes, within the receiver's limit.
Two Chromium views received the change and kept their own name drafts.
No drivers or physical output were started. The receiving rollback is the
reverse of `route-authoring.patch` in the router record.

The later transform update on Legion verified a sum of `midi.modwheel` and
`ecg.bpm` feeding Spatializer band 3 in a disposable Stage using receiving
contracts. It saved a reversed scale, observed the native scene definition,
rejected the previous scale selection and kept the activation generation.
Two Chromium views received the route and the changed scale without losing
their independent drafts. The receiving rollback is the reverse of
`route-transforms.patch` in the existing router record.

The November 27 authoring update was applied to the two Stage projection
files in the existing Legion checkout after checking that the router was
stopped. A separate loopback Stage process in the installed environment
confirmed a new scene over the native socket, the same revision on two
A2UI streams, and rejection of a stale write. The original active-scene
state was preserved and the qualification process exited. A Chromium
fixture with Holodeck's renderer also created and duplicated scenes in two
open views without changing the other view's draft. The saved operator
profile was not edited. The receiving rollback is the reverse of the
retained `scene-authoring.patch` in the existing router receiving record.

Home package `b918ea22` and Legion agent `558f3249` select the existing
protected receiver for the router. The panel offers Ruteos de Weaver
as an optional independent service. Chromium verified it was installed
and stopped with the checkbox unchecked. The saved profile matched
and the anonymous projection request returned 401. The receiver keeps
the preceding agent and the reversible Stage source patch.

On 2026-11-27, an isolated Legion run at source `3a37339` started the actual
Weaver and owned Shaper with the existing actor's installed Python environments
and selected HarMoCAP checkpoint. A temporary lab data directory kept saved
settings and presets separate. The WebSocket browser client reflected one
command in two Chromium pages. Two independent event streams observed the
same revision, a stale write returned 409, and the typed projection action
restored the prior gain in the native state. Rostro streamed a tuning change
and returned to 40.4 Hz. Shaper reported no audio output and the integrated
Spatializer surface reported its engine unconfirmed. Production ports,
Home surface permissions and the Holodeck station were outside this trial.

Close the event stream when the visitor leaves the station. The gateway
releases the corresponding SSH process when its HTTP client disconnects.
Each receiver stream lasts up to five minutes and sends a heartbeat during
idle periods. The browser may reconnect while the station is open. The
gateway admits up to four streams per host/instrument and twelve in total,
with no unbounded event backlog. Keep response buffering disabled on the
existing Home HTTPS route. No event carries an action or retries one.

The HTTP adapter and restricted-agent implementation were qualified locally
against an actual device-free Weaver session using a local substitute for
the SSH invocation. The test applied and restored a gain, independently
read Weaver's revision, and checked stale revision, wrong surface, unselected
receiver and CSRF rejection. The same setup exercised four independent live
subscriptions, a direct Weaver change received by all four, a projected write
restoring the original value, denial of an unselected surface and over-capacity
subscription, and release and fresh state on reconnect. The deployed SSH
invocation is qualified for Guitar. The remaining instruments still need
receiving qualification.

Observed selected Linux receiving evidence is retained in the owning Harmonic
Lab work record: HTTP stopped-to-ready Spatializer/body startup, guitar reuse,
actual interfaces, dedicated operation/forwarding denials and unchanged admin
login hashes. Shared sign-in enforcement and browser verification are separate
from hardware and human acceptance. Mac, Sai workstation and other receiving
installations remain distinct unfinished adoption work, not implied by source
publication or a GitHub invitation.

## Retired first attempt

The initial static page used `harmonic-lab://` links. Nicolas rejected them;
terminal CLI/OS registration was not proof of a usable web click. That approach
was removed from the web flow. Retain its useful local service functions, but do
not reintroduce native protocols as substitutes for these real web operations.
