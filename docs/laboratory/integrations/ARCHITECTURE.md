# Harmonic Lab in Holodeck

## The experience

Enter the lab, choose the workstation or join its current performance, and see
what is available in the room. Weaver is where movement becomes musical
structure. Shaper is the mixer for its voices. Spatializer is where sound is
distributed. The H.B. Guitar is a physical instrument with its own control and
observed presence. Ruteos connects these roles when the current Stage has
compatible sources and destinations. Rostro, video and tracking are sources with
distinct permissions. Missing hardware affects its own capability; the rest of
the lab stays usable.

A workstation and a performance are different references. A workstation can
have instruments available before a set begins. Once a set is running, the room
and web tools refer to the same instrument instances and current performance.
The room exposes navigation, the shared selection and the relevant controls.
A user can prepare a scene in one view and another authorized participant can
see the committed change from their own view. Opening a view may prepare its
backend. Camera capture, audio capture, recording, motor motion, and going live
are explicit domain operations under the existing device policy.

## State ownership

| Resource | Current authority and surfaces | Convergence |
| --- | --- | --- |
| Workstation and service availability | Existing private Harmonic Lab gateway, restricted per-workstation agent, and local launchers | Return a confirmed receiver identity with readiness. Show starting, ready, unavailable, retryable failure and access denial through the existing lab panel in the room. Keep startup idempotent. |
| Weaver and Shaper | Weaver Lab owns active settings, performance controls, macro mappings and saved presets. Its A2UI library can apply an exact saved preset or save a copy. Shaper observes the same configuration and owns its engine telemetry. | Install and verify the preset and performance controls on the live receiver after its active session is released. Complete the remaining operator and preset file workflows, preserving the distinction between saved, requested and audibly applied settings. |
| HarMoCAP and video | Host tracker owns camera and tracking lifecycle. Weaver owns the shared source, person selection and calibration for video and live camera. A2UI operates named host cameras, restores verified library videos, prepares tracking from a curated host folder, controls bounded takes, and prepares MP4 through the native exporter. | Verify preparation on the receiver, finish browser ingestion, protected media playback and copy destinations. Qualify live tracking, calibration and recording with real devices. A browser camera remains distinct from a host camera. |
| Rostro | Browser owns face capture and private trial state. Weaver owns shared tuning. The room opens that same tuning from the Weaver table. | Qualify the browser-local operator workflow without moving frames or trial records into shared room state. |
| Spatializer | The existing engine owns accepted settings. The A2UI station and native controls share the contract-gated OSC adapter. All thirteen band solos are covered in source and the loopback qualification. | Bring the remaining band, input and routing controls to the same authority. Show separately whether the engine is ready, a physical input exists and an effect is observed. |
| H.B. Guitar | Controller owns saved settings, board connection and motor commands. The A2UI station uses the source-bound project model and protects local operations. | Preserve model edition provenance and anchor controls to the parts they affect. Qualify shared parameter readback and local physical actions through the controller. |
| Ruteos | Weaver Stage owns source and destination contracts, scenes, route versions and activation. Native patchbay and A2UI work on the Stage they connect to. The current panel starts a standalone Stage on Legion; the live stack creates a different Stage with instrument adapters. | Bind the room to its actual performance Stage when present. Preparation without a performance remains an explicit context. Transfer a prepared scene only by the Stage's validated import and explicit activation, with a fresh identity and expected revision. |
| Capture, export and research | Existing Lab session, recorder and job services own capture and artifacts. Their existing operator screens have different scopes from live controls. | Place capture controls with the active performance and keep longer research and export operations in the operator view. Use domain receipts and expose only authorized results. |

Holodeck owns the 3D room, embodied navigation and view lifecycle. The domain
owners expose reads, typed actions and confirmed updates that both the web and
Holodeck render with Proyección and A2UI 1.0. The situated daimon uses the same
operation with its own grant. View-local drafts, viewport, calibration previews
and participant permissions remain independent. A selected workbench should
resolve to a stable resource and its current session or revision before it
shows writable controls. A replacement backend may display a new state; a
write for the previous session must fail and must never be replayed to it.

## Delivery order

1. Make the room's selected workstation resolve instrument, receiver and
   session identity consistently. Ruteos is the first concrete split to
   resolve. The receiver prefers a confirmed performance Stage on open, or
   selects the preparation Stage when the performance is absent. Actions
   target their own Stage session. The room client carries the same session
   through reconnection and makes ended sessions visible in place. Keep the
   installed client and its receiving evidence current before expanding the
   patchbay editor.
2. Make the web and room use that same binding for a complete flow from opening
   an instrument to a confirmed domain change. Reuse the existing protected
   gateway, Proyección renderer and launch ownership. The operator overview may
   retain configuration and recovery controls, while the room presents actions
   about the resource in front of the visitor.
3. Finish each instrument and operator workflow in the table. Keep native
   controls available until the replacement proves the same useful behavior.
   Put preset duration and scope in the owner's UI. Use the existing saved
   preset and scene contracts for deliberate persistence, import and export.
4. Qualify each receiving workstation with its own allowed devices and user
   identity. Legion is the current installation; a successful source change
   or headless test does not establish Mac mini or Amapola adoption.

## Acceptance

Open from the real room with the selected service stopped. Observe ready or a
clear failure in the room, then re-open and observe reuse. Use an authorized
web view and a room view of the same instrument to change a real parameter,
observe it in the engine and in both views, then restore it. Verify denial for
an ungranted action and rejection of a stale revision or replaced session.
Close the view and observe release of its stream. Repeat with optional
hardware absent. Keep listening, tracking, model fit and physical movement
acceptance separate from software checks. Keep active performances available,
and preserve rollback to the working receiver while migrating each surface.

Current deployment and exact receiving evidence are recorded in
[Control panel operations](CONTROL_PANEL.md) and the
[A2UI migration record](../A2UI.md).
