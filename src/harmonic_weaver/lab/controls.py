"""Weaver operations shared by projections and direct domain clients."""
from contextlib import nullcontext
from typing import Annotated, Literal
import math
from uuid import uuid4

from pydantic import Field, model_validator

from ..drivers.spatializer import NATURE_PATH, SPATIALIZER_CONTROLS, RECORDER_STATES, mix_revision, nature_revision
from .contracts import FACE_HOME_HZ, FACE_MAX_HZ, AlgorithmSettings, BodyVolumeSettings, Contract, Identifier, MappingTerm, Number, Preset, Route, VoiceParameter, ZoneSettings
from .recording_storage import CopyBusy, SaveRequest
from .routing import signal_catalog
from .store import RevisionConflict, SessionStore


class SessionTarget(Contract):
    session_id: str = Field(min_length=1, max_length=128)


class RevisionTarget(SessionTarget):
    revision: int = Field(ge=0)


class SetMaster(RevisionTarget):
    action: Literal["setMaster"] = "setMaster"
    master: Number = Field(ge=0, le=1)


class SetVoiceGain(RevisionTarget):
    action: Literal["setVoiceGain"] = "setVoiceGain"
    voice: int = Field(ge=1, le=32)
    gain: Number = Field(ge=0, le=2)


class SetVoiceSwitch(RevisionTarget):
    action: Literal["setVoiceSwitch"] = "setVoiceSwitch"
    voice: int = Field(ge=1, le=32)
    control: Literal["muted", "solo"]
    enabled: bool


class SetVoiceTimbre(RevisionTarget):
    action: Literal["setVoiceTimbre"] = "setVoiceTimbre"
    voice: int = Field(ge=1, le=32)
    ratio: Number
    detune: Number
    phase_deg: Number
    pan: Number
    shape: Number


class SetOutputGain(RevisionTarget):
    action: Literal["setOutputGain"] = "setOutputGain"
    gain: Number = Field(ge=0, le=4)


class SetShaperOutput(SessionTarget):
    action: Literal["setShaperOutput"] = "setShaperOutput"
    source_revision: int = Field(ge=0)
    engine: str = Field(pattern=r"^[a-f0-9]{32}$")
    output_revision: int = Field(ge=0)
    device: str = Field(pattern=r"^(?:default|current|device-[0-9]+-[a-f0-9]{16})$", max_length=64)
    rate: int = Field(ge=8000, le=192000)
    block_size: Literal[128, 256, 512, 1024, 2048]


PerformanceControl = Literal["expression", "transient_mix", "fundamental_hz",
                             "expression_window_s", "transient_decay_s", "release_ms"]
PauseBehavior = Literal["release", "silence"]


class SetPerformanceControl(RevisionTarget):
    action: Literal["setPerformanceControl"] = "setPerformanceControl"
    control: PerformanceControl
    value: Number


class SetPauseBehavior(RevisionTarget):
    action: Literal["setPauseBehavior"] = "setPauseBehavior"
    behavior: PauseBehavior


class MovementResponseTuning(Contract):
    core_falloff: Number
    snap: Number
    phase_depth: Number
    pluck_enabled: bool
    attack_ms: Number
    tail_ms: Number
    impulse_threshold: Number


class SetMovementResponse(RevisionTarget):
    action: Literal["setMovementResponse"] = "setMovementResponse"
    settings: MovementResponseTuning


class SetZoneResponse(RevisionTarget):
    action: Literal["setZoneResponse"] = "setZoneResponse"
    zone: int = Field(ge=1, le=6)
    settings: ZoneSettings


class SetBodyVolume(RevisionTarget):
    action: Literal["setBodyVolume"] = "setBodyVolume"
    settings: BodyVolumeSettings


AlgorithmSection = Literal["model", "prediction", "relation", "collective", "events", "filter",
                           "bounded", "one_euro", "outliers", "joints", "acceleration"]
ALGORITHM_FIELDS: dict[AlgorithmSection, tuple[str, ...]] = {
    "model": ("id", "reference", "fixed_x", "fixed_y"),
    "prediction": ("smoothing_s", "derivative_window_s", "horizon_s", "max_gap_s", "noise_velocity"),
    "relation": ("relation_reference", "history_s", "noise_delta"),
    "collective": ("collective_support", "window_s", "components", "ridge", "lag_s", "propagation_interval_s"),
    "events": ("event_threshold", "refractory_s", "event_duration_s"),
    "filter": ("tracking_filter_enabled", "tracking_smoother"),
    "bounded": ("tracking_hip_swap_guard", "tracking_median_frames", "tracking_smoothing_s"),
    "one_euro": ("tracking_one_euro_hip_swap_guard", "tracking_one_euro_mincutoff",
                 "tracking_one_euro_beta", "tracking_one_euro_dcutoff"),
    "outliers": ("tracking_outlier_tolerance", "tracking_outlier_recovery_frames"),
    "joints": ("joints",),
    "acceleration": ("tracking_joint_accel_limits",),
}


class SetAlgorithmSection(RevisionTarget):
    action: Literal["setAlgorithmSection"] = "setAlgorithmSection"
    section: AlgorithmSection
    values: dict[str, str | bool | int | Number | list[int] | list[Number]] = Field(max_length=6)

    @model_validator(mode="after")
    def matching_fields(self):
        if self.values.keys() != set(ALGORITHM_FIELDS[self.section]):
            raise ValueError("Los ajustes no corresponden a esta sección del modelo.")
        return self


class SetVoiceRoute(RevisionTarget):
    action: Literal["setVoiceRoute"] = "setVoiceRoute"
    route_id: Identifier
    enabled: bool


class ReplaceActiveVoiceRoute(RevisionTarget):
    action: Literal["replaceActiveVoiceRoute"] = "replaceActiveVoiceRoute"
    route_id: Identifier
    replaced_id: Identifier


class RemoveVoiceRoute(RevisionTarget):
    action: Literal["removeVoiceRoute"] = "removeVoiceRoute"
    route_id: Identifier


class CreateVoiceRoute(RevisionTarget):
    action: Literal["createVoiceRoute"] = "createVoiceRoute"
    voice: int = Field(ge=1, le=32)
    target: VoiceParameter
    source: str = Field(min_length=1, max_length=100)


class VoiceRouteSettings(Contract):
    voice: int = Field(ge=1, le=32)
    target: VoiceParameter
    mix: Literal["sum", "mean", "max", "product"]
    clamp_min: Number
    clamp_max: Number
    smoothing_s: Number
    missing: Literal["silence", "zero"]


class VoiceRouteTerm(Contract):
    source: str = Field(min_length=1, max_length=100)
    weight: Number
    offset: Number
    exponent: Number
    deadband: Number
    absolute: bool


class EditVoiceRoute(RevisionTarget):
    action: Literal["editVoiceRoute"] = "editVoiceRoute"
    route_id: Identifier
    settings: VoiceRouteSettings


class EditVoiceRouteTerm(RevisionTarget):
    action: Literal["editVoiceRouteTerm"] = "editVoiceRouteTerm"
    route_id: Identifier
    index: int = Field(ge=0, le=31)
    term: VoiceRouteTerm


class AppendVoiceRouteTerm(RevisionTarget):
    action: Literal["appendVoiceRouteTerm"] = "appendVoiceRouteTerm"
    route_id: Identifier
    source: str = Field(min_length=1, max_length=100)


class RemoveVoiceRouteTerm(RevisionTarget):
    action: Literal["removeVoiceRouteTerm"] = "removeVoiceRouteTerm"
    route_id: Identifier
    index: int = Field(ge=0, le=31)


def route_term(source, **settings):
    unit = signal_catalog().get(source)
    if unit is None:
        raise ValueError("Elegí una señal del catálogo de Weaver.")
    return MappingTerm(source=source, input_unit=unit, **settings).model_dump()


def route_macro_targets(document):
    count = len(document["routes"])
    for macro in document["macros"]:
        for target in macro["targets"]:
            parts = target["path"].split(".")
            if len(parts) < 3 or parts[0] != "routes":
                continue
            index = int(parts[1])
            yield target, parts, index if index >= 0 else count + index


def remove_voice_route(document, route_index):
    remaining = len(document["routes"]) - 1
    for target, parts, index in route_macro_targets(document):
        if index == route_index:
            raise ValueError("Un macro usa esta conexión. Ajustalo antes de quitarla.")
        new_index = index - int(index > route_index)
        original = int(parts[1])
        if (original if original >= 0 else remaining + original) != new_index:
            parts[1] = str(new_index)
            target["path"] = ".".join(parts)
    del document["routes"][route_index]


def edit_voice_route(document, command):
    routes = document["routes"]
    route_index = next((i for i, route in enumerate(routes) if route["id"] == command.route_id), None)
    if route_index is None:
        raise RevisionConflict("Ese ruteo ya no está en el preset activo.")
    route = routes[route_index]
    if isinstance(command, SetVoiceRoute):
        route["enabled"] = command.enabled
        return
    if isinstance(command, ReplaceActiveVoiceRoute):
        previous = next((item for item in routes if item["id"] == command.replaced_id), None)
        if (route["enabled"] or previous is None or not previous["enabled"]
                or (previous["voice"], previous["target"]) != (route["voice"], route["target"])):
            raise RevisionConflict("Cambió la conexión activa de este parámetro.")
        previous["enabled"] = False
        route["enabled"] = True
        return
    if isinstance(command, RemoveVoiceRoute):
        remove_voice_route(document, route_index)
        return
    if isinstance(command, EditVoiceRoute):
        route.update(command.settings.model_dump())
        return
    terms = route["terms"]
    if isinstance(command, AppendVoiceRouteTerm):
        terms.append(route_term(command.source))
        return
    index = command.index
    if index >= len(terms):
        raise RevisionConflict("Esa entrada ya no está en la conexión.")
    if isinstance(command, EditVoiceRouteTerm):
        terms[index] = route_term(**command.term.model_dump())
        return
    if len(terms) == 1:
        raise ValueError("La conexión necesita al menos una entrada.")
    for _, parts, owner in route_macro_targets(document):
        if owner == route_index and parts[2] == "terms":
            term_index = int(parts[3])
            if term_index < 0 or term_index >= index:
                raise ValueError("Un macro usa una entrada que cambiaría al quitar esta. Ajustalo antes.")
    del terms[index]


class ApplyMacro(RevisionTarget):
    action: Literal["applyMacro"] = "applyMacro"
    macro_id: Identifier
    value: Number = Field(ge=0, le=1)


class History(RevisionTarget):
    action: Literal["undo", "redo"]


class PresetTarget(RevisionTarget):
    source_revision: int | None = Field(ge=0)
    person_id: str | None = Field(max_length=128)
    calibration_id: str | None = Field(max_length=128)


class SavedPresetTarget(PresetTarget):
    preset_id: Identifier
    preset_version: str = Field(pattern=r"^[a-f0-9]{64}$")


class ApplySavedPreset(SavedPresetTarget):
    action: Literal["applySavedPreset"] = "applySavedPreset"
    calibration_policy: Literal["auto", "current", "saved"]


class ReplaceSavedPreset(SavedPresetTarget):
    action: Literal["replaceSavedPreset"] = "replaceSavedPreset"


class SavePresetCopy(PresetTarget):
    action: Literal["savePresetCopy"] = "savePresetCopy"
    name: str = Field(min_length=1, max_length=100)


class VideoTarget(SessionTarget):
    job_id: str = Field(min_length=1, max_length=128)
    generation: str = Field(min_length=1, max_length=128)
    epoch: int = Field(ge=0)


class SetVideoPlaying(VideoTarget):
    action: Literal["setVideoPlaying"] = "setVideoPlaying"
    playing: bool


class SeekVideo(VideoTarget):
    action: Literal["seekVideo"] = "seekVideo"
    position_s: Number = Field(ge=0)


class SelectVideoPerson(VideoTarget):
    action: Literal["selectVideoPerson"] = "selectVideoPerson"
    person_id: str = Field(min_length=1, max_length=128)
    previous_person_id: str | None = Field(max_length=128)


class CalibrateVideo(VideoTarget):
    action: Literal["calibrateVideo"] = "calibrateVideo"
    person_id: str = Field(min_length=1, max_length=128)
    previous_calibration_id: str | None = Field(max_length=128)


class SourceTarget(SessionTarget):
    source_revision: int = Field(ge=0)


class SelectTrackedSource(SourceTarget):
    action: Literal["selectTrackedSource"] = "selectTrackedSource"
    job_id: str = Field(min_length=1, max_length=128)


class OpenSavedVideo(SourceTarget):
    action: Literal["openSavedVideo"] = "openSavedVideo"
    media_id: str = Field(pattern=r"^[a-f0-9]{64}$")


class PrepareInboxVideo(SourceTarget):
    action: Literal["prepareInboxVideo"] = "prepareInboxVideo"
    media_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    previous_job_id: str | None = Field(pattern=r"^[a-f0-9]{32}$")


class CancelInboxVideo(SessionTarget):
    action: Literal["cancelInboxVideo"] = "cancelInboxVideo"
    job_id: str = Field(pattern=r"^[a-f0-9]{32}$")


class StartHostCamera(SourceTarget):
    action: Literal["startHostCamera"] = "startHostCamera"
    device_id: str = Field(pattern=r"^cam-[a-f0-9]{32}$")
    rotation: Literal[0, 90, 180, 270]


class StartIndexedCamera(SourceTarget):
    action: Literal["startIndexedCamera"] = "startIndexedCamera"
    index: int = Field(ge=0, le=32)
    rotation: Literal[0, 90, 180, 270]


class StopHostCamera(SourceTarget):
    action: Literal["stopHostCamera"] = "stopHostCamera"


class CameraPersonTarget(SourceTarget):
    stream_id: str = Field(min_length=1, max_length=128)
    person_id: str = Field(min_length=1, max_length=128)


class SelectCameraPerson(CameraPersonTarget):
    action: Literal["selectCameraPerson"] = "selectCameraPerson"
    previous_person_id: str | None = Field(max_length=128)


class CalibrateCameraPerson(CameraPersonTarget):
    action: Literal["calibrateCameraPerson"] = "calibrateCameraPerson"
    previous_calibration_id: str | None = Field(max_length=128)


CaptureProfileEdition = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,79}:[a-f0-9]{64}$")]


class StartCapture(SourceTarget):
    action: Literal["startCapture"] = "startCapture"
    previous_capture_id: str | None = Field(pattern=r"^[a-f0-9]{32}$")
    max_seconds: Literal[30, 60, 120, 300] | None = None
    profile_edition: CaptureProfileEdition | None = None
    record_camera: bool

    @model_validator(mode="after")
    def one_limit(self):
        if (self.max_seconds is None) == (self.profile_edition is None):
            raise ValueError("Elegí una duración o un perfil de grabación.")
        return self


class StopCapture(SessionTarget):
    action: Literal["stopCapture"] = "stopCapture"
    capture_id: str = Field(pattern=r"^[a-f0-9]{32}$")


class RecoverTake(SessionTarget):
    action: Literal["recoverTake"] = "recoverTake"
    take_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    recovery_revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class PrepareTakePreview(SessionTarget):
    action: Literal["prepareTakePreview"] = "prepareTakePreview"
    take_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    previous_export_id: str | None = Field(pattern=r"^[a-f0-9]{32}$")
    profile_edition: CaptureProfileEdition | None = None
    recovery_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class CancelTakeExport(SessionTarget):
    action: Literal["cancelTakeExport"] = "cancelTakeExport"
    export_id: str = Field(pattern=r"^[a-f0-9]{32}$")


class SelectPreparedTake(SessionTarget):
    action: Literal["selectPreparedTake"] = "selectPreparedTake"
    export_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    edition: str = Field(pattern=r"^[a-f0-9]{64}$")
    previous_export_id: str | None = Field(pattern=r"^[a-f0-9]{32}$")


class SaveTakeProfile(SessionTarget):
    action: Literal["saveTakeProfile"] = "saveTakeProfile"
    export_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    edition: str = Field(pattern=r"^[a-f0-9]{64}$")
    name: str = Field(min_length=1, max_length=120)


class CopyTakeExport(SessionTarget):
    action: Literal["copyTakeExport"] = "copyTakeExport"
    export_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    destination_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    format: Literal["mp4", "mkv", "both"]


class VerifyTakeCopy(SessionTarget):
    action: Literal["verifyTakeCopy"] = "verifyTakeCopy"
    export_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    delivery_id: str = Field(pattern=r"^[a-f0-9]{32}$")


class SetFaceFundamental(RevisionTarget):
    action: Literal["setFaceFundamental"] = "setFaceFundamental"
    fundamental_hz: Number = Field(ge=FACE_HOME_HZ, le=FACE_MAX_HZ)


class MarkObservation(Contract):
    source_revision: int = Field(ge=0)
    epoch: int = Field(ge=0)
    stream_id: str = Field(min_length=1, max_length=128)
    person_id: str = Field(min_length=1, max_length=128)


class MarkPerformance(SessionTarget):
    action: Literal["markPerformance"] = "markPerformance"
    target: MarkObservation


class CaptureBodyPose(RevisionTarget):
    action: Literal["captureBodyPose"] = "captureBodyPose"
    posture: Literal["closed", "open"]
    target: MarkObservation

Command = Annotated[SetMaster | SetVoiceGain | SetVoiceSwitch | SetVoiceTimbre | SetOutputGain | SetShaperOutput | SetPerformanceControl |
                    SetPauseBehavior | SetMovementResponse | SetZoneResponse | SetBodyVolume | SetAlgorithmSection | SetVoiceRoute | CreateVoiceRoute | ReplaceActiveVoiceRoute | RemoveVoiceRoute |
                    EditVoiceRoute | EditVoiceRouteTerm |
                    AppendVoiceRouteTerm | RemoveVoiceRouteTerm | ApplyMacro | History |
                    SetVideoPlaying | SeekVideo | SelectVideoPerson | CalibrateVideo | SelectTrackedSource | OpenSavedVideo |
                    StartHostCamera | StartIndexedCamera | StopHostCamera | SelectCameraPerson | CalibrateCameraPerson | PrepareInboxVideo | CancelInboxVideo |
                    StartCapture | StopCapture | RecoverTake | PrepareTakePreview | CancelTakeExport | SelectPreparedTake | SaveTakeProfile |
                    CopyTakeExport | VerifyTakeCopy |
                    ApplySavedPreset | ReplaceSavedPreset | SavePresetCopy | MarkPerformance | CaptureBodyPose,
                    Field(discriminator="action")]


def video_target(state):
    source = state.get("source") or {}
    job = source.get("job") or {}
    if source.get("kind") != "video" or job.get("status") != "ready" or not job.get("generation"):
        return None
    transport = state["runtime"]
    selected = transport.get("person_id")
    frame = state.get("motion_frame") or {}
    calibration = state.get("calibration") or {}
    calibrated = bool(selected and frame and calibration.get("person_id") == selected
                      and calibration.get("source_id") == frame.get("source_id")
                      and calibration.get("stream_id") in (None, frame.get("stream_id")))
    return {"job_id": job["id"], "generation": job["generation"],
            "epoch": transport["epoch"], "playing": transport["playing"],
            "position_s": transport.get("video_anchor_s") or 0,
            "duration_s": transport.get("video_boundary_s") or job.get("duration_s") or 0,
            "person_id": selected, "person_ids": job.get("person_ids", [])[:32],
            "calibration_id": calibration.get("id"), "can_calibrate": transport.get("can_calibrate_video", False),
            "calibrated": calibrated}


def controls_state(state):
    preset = state["preset"]
    return {
        "session_id": state["session"]["session_id"],
        "revision": state["session"]["desired_revision"],
        "preset_id": preset["id"],
        "preset_name": preset["name"],
        "fundamental_hz": preset["fundamental_hz"],
        "master": preset["master"],
        "output_gain": preset["output_gain"],
        "performance": {key: preset[key] for key in (
            "expression", "transient_mix", "fundamental_hz",
            "expression_window_s", "transient_decay_s", "release_ms", "pause_behavior",
        )},
        "algorithm": preset["algorithm"],
        "response": preset["response"],
        "body_volume": preset["body_volume"],
        "macros": [{key: macro[key] for key in ("id", "label", "value")} for macro in preset["macros"]],
        "voices": [{key: voice[key] for key in (
            "id", "label", "gain", "muted", "solo", "ratio", "detune", "phase_deg", "pan", "shape",
        )} for voice in preset["voices"]],
        "can_undo": state["can_undo"],
        "can_redo": state["can_redo"],
        "source_revision": (state.get("source") or {}).get("revision"),
        "person_id": (state.get("runtime") or {}).get("person_id"),
        "calibration_id": (state.get("calibration") or {}).get("id"),
        "camera_tracking": (state.get("runtime") or {}).get("camera_tracking"),
        "video": video_target(state),
    }


def apply_control(store: SessionStore, command: Command, runtime=None, *, host_camera=None, capture=None,
                  exports=None, perception=None, recording_storage=None, shaper_output=None):
    if command.session_id != store.state.session_id:
        raise RevisionConflict("La sesión de laboratorio cambió.")
    if isinstance(command, SetShaperOutput):
        if shaper_output is None:
            raise ValueError("No hay un motor de audio disponible.")
        return shaper_output.apply(command)
    if isinstance(command, MarkPerformance):
        if runtime is None:
            raise ValueError("No hay seguimiento para marcar.")
        return runtime.mark_experience(**command.target.model_dump())
    if isinstance(command, CaptureBodyPose):
        if runtime is None:
            raise ValueError("No hay seguimiento para guardar la postura.")
        return runtime.capture_body_pose(command.posture, command.revision, command.target.model_dump())
    if isinstance(command, (CopyTakeExport, VerifyTakeCopy)):
        if exports is None or recording_storage is None:
            raise ValueError("La copia de tomas no está disponible.")
        with exports.lock:
            observed = exports.snapshot()
            if observed.get("id") != command.export_id or observed["status"] != "complete":
                raise RevisionConflict("Cambió el video preparado.")
            if isinstance(command, VerifyTakeCopy):
                return recording_storage.verify_projected(command.delivery_id, command.export_id)
            if (observed.get("preview") or {}).get("status") != "complete" and command.format != "mkv":
                raise ValueError("Solo está listo el archivo MKV.")
            try:
                return recording_storage.start(command.export_id,
                    SaveRequest(destination_id=command.destination_id, format=command.format))
            except CopyBusy as exc:
                raise RevisionConflict(str(exc)) from exc
    if isinstance(command, PresetTarget):
        body = dict(source_revision=command.source_revision, person_id=command.person_id,
                    calibration_id=command.calibration_id)
        if isinstance(command, SavePresetCopy):
            if runtime is not None:
                return runtime.save_preset_copy(command.name, command.revision, **body)
            return store.save_preset_copy(command.name, command.revision)
        if isinstance(command, ReplaceSavedPreset):
            args = (command.preset_id, command.preset_version, command.revision)
            if runtime is not None:
                return runtime.replace_saved_preset(*args, **body)
            return store.replace_saved_preset(*args)
        preset = store.load(command.preset_id, expected_version=command.preset_version)
        if runtime is not None:
            return runtime.apply_saved_preset(preset, command.revision, command.calibration_policy, **body)
        return store.edit(preset, command.revision, reason="preset_apply")
    if isinstance(command, (PrepareTakePreview, CancelTakeExport)):
        if capture is None or exports is None:
            raise ValueError("La preparación de video no está disponible.")
        if isinstance(command, CancelTakeExport):
            return exports.cancel(expected_export_id=command.export_id)
        with capture.lock:
            if capture.recording_active():
                raise ValueError("Terminá la toma en curso antes de preparar el video.")
            recovered = command.recovery_revision is not None
            if recovered:
                capture.expect_recovered_take(command.take_id, command.recovery_revision)
            settings = {}
            if command.profile_edition is not None:
                profile_id, version = command.profile_edition.split(":", 1)
                settings = store.load_capture_profile(profile_id, expected_version=version).export.model_dump()
            return exports.start(command.take_id,
                                 {**settings, "browser_preview": True, "recovered_prefix": recovered},
                                 reuse_preview=not recovered,
                                 expected_export_id=command.previous_export_id)
    if isinstance(command, SelectPreparedTake):
        if exports is None:
            raise ValueError("No hay un servicio de exportación disponible.")
        return exports.select_prepared(command.export_id, command.edition, expected_export_id=command.previous_export_id)
    if isinstance(command, SaveTakeProfile):
        if capture is None or exports is None:
            raise ValueError("No se pueden guardar los ajustes de esta toma.")
        take_id, export_settings = exports.profile_settings(command.export_id, command.edition)
        capture_settings = capture.take_settings(take_id)
        if capture_settings is None:
            raise RevisionConflict("No están disponibles los ajustes de grabación de esta toma.")
        return store.save_capture_profile({
            "name": command.name.strip(), "capture": capture_settings,
            "export": {**export_settings, "recovered_prefix": False},
        }, create_only=True)
    if isinstance(command, (StartCapture, StopCapture)):
        if capture is None:
            raise ValueError("La grabación del laboratorio no está disponible.")
        if isinstance(command, StartCapture):
            settings = {"max_seconds": command.max_seconds}
            if command.profile_edition is not None:
                profile_id, version = command.profile_edition.split(":", 1)
                settings = store.load_capture_profile(profile_id, expected_version=version).capture.model_dump()
            # A saved device preference never opts the current visitor into camera capture.
            settings["record_camera"] = command.record_camera
            return capture.start(settings,
                                 source_revision=command.source_revision, expected_capture_id=command.previous_capture_id)
        return capture.stop(expected_capture_id=command.capture_id)
    if isinstance(command, RecoverTake):
        if capture is None:
            raise ValueError("No hay un servicio de recuperación disponible.")
        return capture.recover(command.take_id, expected_revision=command.recovery_revision)
    if isinstance(command, (StartHostCamera, StartIndexedCamera, StopHostCamera)):
        if host_camera is None:
            raise ValueError("Los controles de cámara del laboratorio no están disponibles.")
        if isinstance(command, StartHostCamera):
            return host_camera.start_named(command.device_id, command.rotation, command.source_revision)
        if isinstance(command, StartIndexedCamera):
            return host_camera.start_indexed(command.index, command.rotation, command.source_revision)
        return host_camera.stop_camera(command.source_revision)
    if isinstance(command, (PrepareInboxVideo, CancelInboxVideo)):
        if runtime is None or perception is None:
            raise ValueError("La preparación de seguimiento no está disponible.")
        if isinstance(command, CancelInboxVideo):
            return runtime.library.cancel_inbox(command.job_id)
        with capture.lock if capture is not None else nullcontext():
            if capture is not None and capture.recording_active():
                raise ValueError("Terminá la toma en curso antes de preparar seguimiento.")
            return runtime.prepare_inbox_video(media_id=command.media_id, previous_job_id=command.previous_job_id,
                                               source_revision=command.source_revision, settings=perception)
    if isinstance(command, (SelectTrackedSource, OpenSavedVideo)):
        if runtime is None:
            raise ValueError("El motor corporal no está disponible.")
        if isinstance(command, OpenSavedVideo):
            return runtime.open_saved_video(media_id=command.media_id, source_revision=command.source_revision)
        return runtime.select_tracked_source(job_id=command.job_id, source_revision=command.source_revision)
    if isinstance(command, CameraPersonTarget):
        if runtime is None:
            raise ValueError("El motor corporal no está disponible.")
        target = dict(source_revision=command.source_revision, stream_id=command.stream_id, person_id=command.person_id)
        if isinstance(command, SelectCameraPerson):
            return runtime.select_camera_person(**target, previous_person_id=command.previous_person_id)
        return runtime.calibrate_camera_person(**target, previous_calibration_id=command.previous_calibration_id)
    if isinstance(command, VideoTarget):
        if runtime is None:
            raise ValueError("Este control requiere una fuente de video lista.")
        target = dict(job_id=command.job_id, generation=command.generation, expected_epoch=command.epoch)
        if isinstance(command, SetVideoPlaying):
            return runtime.play_tracked_video(**target, playing=command.playing)
        if isinstance(command, SeekVideo):
            return runtime.seek_tracked_video(**target, position_s=command.position_s)
        if isinstance(command, CalibrateVideo):
            return runtime.calibrate_tracked_video(**target, person_id=command.person_id,
                                                   previous_calibration_id=command.previous_calibration_id)
        return runtime.select_tracked_person(**target, person_id=command.person_id,
                                             previous_person_id=command.previous_person_id)

    if isinstance(command, History):
        return store.history(command.revision, redo=command.action == "redo")
    if isinstance(command, ApplyMacro):
        return store.apply_macro(command.macro_id, command.value, command.revision)

    preset, current_revision, _ = store.configuration()
    if command.revision != current_revision:
        raise RevisionConflict("La configuración cambió en otra interfaz.")
    document = preset.model_dump()
    if isinstance(command, SetMaster):
        document["master"] = command.master
    elif isinstance(command, SetOutputGain):
        document["output_gain"] = command.gain
    elif isinstance(command, SetPerformanceControl):
        document[command.control] = command.value
    elif isinstance(command, SetPauseBehavior):
        document["pause_behavior"] = command.behavior
    elif isinstance(command, SetAlgorithmSection):
        changed = AlgorithmSettings.model_validate(document["algorithm"] | command.values)
        if command.section == "joints":
            selected = changed.joints
            current = preset.algorithm.joints
            changed.joints = [joint for joint in current if joint in selected] + [
                joint for joint in selected if joint not in current
            ]
        document["algorithm"] = changed.model_dump()
    elif isinstance(command, SetMovementResponse):
        document["response"].update(command.settings.model_dump())
    elif isinstance(command, SetZoneResponse):
        document["response"]["zones"][command.zone - 1] = command.settings.model_dump()
    elif isinstance(command, (SetVoiceRoute, ReplaceActiveVoiceRoute, RemoveVoiceRoute, EditVoiceRoute,
                              EditVoiceRouteTerm, AppendVoiceRouteTerm, RemoveVoiceRouteTerm)):
        edit_voice_route(document, command)
    elif isinstance(command, CreateVoiceRoute):
        lower, upper = {"gain": (0, 1), "phase_deg": (-180, 180)}.get(command.target, (-1, 1))
        route = Route(id=f"voice-route-{uuid4().hex}", voice=command.voice, target=command.target,
                      terms=[route_term(command.source)], enabled=False,
                      clamp_min=lower, clamp_max=upper)
        document["routes"].append(route.model_dump())
    elif isinstance(command, SetBodyVolume):
        document["body_volume"] = command.settings.model_dump()
    else:
        voice = next((voice for voice in document["voices"] if voice["id"] == command.voice), None)
        if voice is None:
            raise ValueError("Esa voz ya no pertenece al preset activo.")
        if isinstance(command, SetVoiceSwitch):
            voice[command.control] = command.enabled
        elif isinstance(command, SetVoiceTimbre):
            voice.update(ratio=command.ratio, detune=command.detune, phase_deg=command.phase_deg,
                         pan=command.pan, shape=command.shape)
        else:
            voice["gain"] = command.gain
    return store.edit(Preset.model_validate(document), command.revision)


class SpatializerChange(Contract):
    control: str = Field(max_length=8)
    stream: str = Field(min_length=1, max_length=128)
    expected: Number
    target: Number


class SpatializerNature(Contract):
    stream: str = Field(min_length=1, max_length=128)
    expected: str = Field(pattern=r"^[a-f0-9]{64}$")
    sample: list[Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]] = Field(max_length=1)


class SpatializerRecording(Contract):
    stream: str = Field(min_length=1, max_length=128)
    revisionNumber: int = Field(ge=0, le=2147483647)
    operation: Literal["start", "stop"]
    take: str = Field(pattern=r"^(?:[0-9a-f]{32})?$")


class SpatializerMixRevision(Contract):
    stream: str = Field(min_length=1, max_length=128)
    mixRevision: str = Field(pattern=r"^[a-f0-9]{64}$")


class SpatializerPreset(SpatializerMixRevision):
    operation: Literal["apply", "save"]
    selection: list[Annotated[str, Field(pattern=r"^[a-f0-9]{64}/[a-f0-9]{64}$")]] = Field(default_factory=list, max_length=1)
    name: str = Field(default="", max_length=64)


def spatializer_controls(dump, *, writable, samples=None):
    values = dump["values"] if dump else {}
    observed = {
        control: value for control, (address, _, _) in SPATIALIZER_CONTROLS.items()
        if isinstance(value := values.get(address), (float, int)) and math.isfinite(value)
        and (not control.startswith("solo") or value in (0, 1))
    }
    confirmed = "master" in observed and "mix" in observed
    sample_path = values.get(NATURE_PATH)
    layer = None
    if confirmed and isinstance(sample_path, str):
        choices = samples or {}
        layer = {"revision": nature_revision(sample_path), "active": bool(sample_path),
                 "selected": next((key for key, path in choices.items() if str(path) == sample_path), None),
                 "choices": [{"id":key,"label":" ".join(path.stem.split())[:100] or "Muestra"}
                             for key, path in sorted(choices.items(), key=lambda item: item[1].name.casefold())]}
    recording = dump.get("recording") if dump else None
    state = {
        "confirmed": confirmed,
        "writable": confirmed and writable,
        "stream": dump["stream_id"] if confirmed else None,
        "mixRevision": mix_revision(values) if confirmed else None,
        "controls": observed if confirmed else {},
        "nature": layer,
    }
    if recording is not None:
        state["recording"] = recording if recording in RECORDER_STATES else "unknown"
    if confirmed and dump.get("managedRecorder") is not None:
        state["managedRecorder"] = dump["managedRecorder"]
    return state
