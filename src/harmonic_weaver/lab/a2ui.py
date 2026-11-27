"""A2UI 1.0 view of the same revisioned Weaver configuration used by the Lab."""
import re
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.background import BackgroundTask
from pydantic import AwareDatetime, Field, ValidationError

from ..a2ui_transport import event_stream, initial_message, local_request, path, project
from ..drivers.spatializer import BeaconStateChanged, BeaconStateReader, SPATIALIZER_CONTROLS, SPATIALIZER_MIX_CONTROLS
from ..drivers.spatializer_takes import SpatializerTakes
from .contracts import FACE_HOME_HZ, FACE_MAX_HZ, BodyVolumeSettings, Contract, Identifier, Number, Preset, VoiceParameter, ZoneSettings
from .media import INBOX_FILE_LIMIT
from .controls import (
    CalibrateVideo, CancelInboxVideo, History, PrepareInboxVideo, OpenSavedVideo, SeekVideo, SelectTrackedSource, SelectVideoPerson, SetFaceFundamental, SetMaster, SetOutputGain, SetShaperOutput,
    SetVideoPlaying, SetVoiceGain, SetVoiceSwitch, SetVoiceTimbre,
    StartHostCamera, StartIndexedCamera, StopHostCamera,
    SelectCameraPerson, CalibrateCameraPerson, StartCapture, StopCapture, RecoverTake, PrepareTakePreview, CancelTakeExport,
    CaptureProfileEdition, SelectPreparedTake, SaveTakeProfile, PerformanceControl, PauseBehavior, SetPauseBehavior,
    MovementResponseTuning, SetMovementResponse, SetZoneResponse, SetBodyVolume,
    CopyTakeExport, VerifyTakeCopy,
    ApplySavedPreset, ReplaceSavedPreset, SavePresetCopy, ApplyMacro, SetPerformanceControl, MarkPerformance, MarkObservation,
    CaptureBodyPose, ALGORITHM_FIELDS, AlgorithmSection, SetAlgorithmSection, SetVoiceRoute, CreateVoiceRoute,
    ReplaceActiveVoiceRoute, RemoveVoiceRoute, EditVoiceRoute, EditVoiceRouteTerm, AppendVoiceRouteTerm,
    RemoveVoiceRouteTerm, VoiceRouteSettings, VoiceRouteTerm, route_macro_targets,
    SpatializerChange, SpatializerNature, SpatializerPreset, SpatializerMixRevision, SpatializerRecording, apply_control, controls_state, spatializer_controls,
)
from .routing import signal_catalog
from .store import RevisionConflict, SessionStore

SURFACE = "weaver"
VOICE_ROUTE_VIEW_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,79}(?:\.(?:[0-9]|[12][0-9]|3[01]))?$"
VoiceRouteView = Annotated[str | None, Query(pattern=VOICE_ROUTE_VIEW_PATTERN)]
PRESET_FILE_LIMIT = 256 * 1024
ControlSurface = Literal["weaver", "shaper", "harmocap"]
SHAPER_ACTIONS = {"setOutputGain", "setVoiceGain", "setVoiceSwitch", "setShaperOutput"}
TRACKING_ACTIONS = {"calibrateVideo", "selectTrackedSource", "startHostCamera", "startIndexedCamera", "stopHostCamera",
                    "startCapture", "stopCapture", "recoverTake",
                    "prepareTakePreview", "cancelTakeExport", "selectPreparedTake", "saveTakeProfile", "copyTakeExport", "verifyTakeCopy",
                    "openSavedVideo", "prepareInboxVideo", "cancelInboxVideo"}
HARMOCAP_ACTIONS = {"setVideoPlaying", "seekVideo", "selectVideoPerson", "selectCameraPerson",
                   "calibrateCameraPerson", "markPerformance", *TRACKING_ACTIONS}
OPERATIONS = {"apply_master": "setMaster", "apply_output": "setOutputGain", "undo": "undo", "redo": "redo"}


class ActionContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0, strict=True)
    master: Number | None = Field(default=None, ge=0, le=1)
    voice: int | None = Field(default=None, ge=1, le=32)
    gain: Number | None = Field(default=None, ge=0, le=4)
    control: Literal["muted", "solo"] | None = None
    enabled: bool | None = None


class PresetContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0, strict=True)
    sourceRevision: int = Field(ge=-1, strict=True)
    personId: str = Field(max_length=128)
    calibrationId: str = Field(max_length=128)


class SelectedPresetContext(PresetContext):
    selection: list[str] = Field(min_length=1, max_length=1)


class ApplyPresetContext(SelectedPresetContext):
    policy: list[Literal["auto", "current", "saved"]] = Field(min_length=1, max_length=1)


class CopyPresetContext(PresetContext):
    name: str = Field(min_length=1, max_length=100)


class PerformanceContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0, strict=True)
    control: PerformanceControl
    value: Number


class PauseBehaviorContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0, strict=True)
    behavior: list[PauseBehavior] = Field(min_length=1, max_length=1)


class VoiceTimbreContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0, strict=True)
    voice: int = Field(ge=1, le=32)
    ratio: Number | Annotated[str, Field(max_length=32)]
    detune: Number
    phase_deg: Number
    pan: Number
    shape: Number


class MovementResponseContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0, strict=True)
    settings: MovementResponseTuning


class ZoneResponseContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0, strict=True)
    zone: int = Field(ge=1, le=6)
    settings: ZoneSettings


class BodyVolumeContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0, strict=True)
    enabled: bool
    mode: list[Literal["scale", "pose"]] = Field(min_length=1, max_length=1)
    closed_ratio: Number
    open_ratio: Number
    smoothing_s: Number


class AlgorithmContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0, strict=True)
    section: AlgorithmSection
    values: dict[str, bool | int | Number | list[str]] = Field(max_length=17)


class VoiceRouteContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0)
    route: list[Identifier] = Field(min_length=1, max_length=1)
    enabled: bool


class CreateVoiceRouteContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0)
    voice: list[str] = Field(min_length=1, max_length=1)
    target: list[VoiceParameter] = Field(min_length=1, max_length=1)
    source: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(min_length=1, max_length=1)


class VoiceRouteEditContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0)
    routeId: Identifier


class ReplaceVoiceRouteContext(VoiceRouteEditContext):
    replacedId: Identifier


class EditRouteSettingsContext(VoiceRouteEditContext):
    voice: list[str] = Field(min_length=1, max_length=1)
    parameter: list[VoiceParameter] = Field(min_length=1, max_length=1)
    mix: list[Literal["sum", "mean", "max", "product"]] = Field(min_length=1, max_length=1)
    missing: list[Literal["silence", "zero"]] = Field(min_length=1, max_length=1)
    clamp_min: Number
    clamp_max: Number
    smoothing_s: Number


class RouteTermTargetContext(VoiceRouteEditContext):
    index: int = Field(ge=0, le=31)


class RouteTermAppendContext(VoiceRouteEditContext):
    source: list[str] = Field(min_length=1, max_length=1)


class RouteTermEditContext(RouteTermTargetContext):
    source: list[str] = Field(min_length=1, max_length=1)
    weight: Number
    offset: Number
    exponent: Number
    deadband: Number
    absolute: bool


class MacroContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0, strict=True)
    macroId: str = Field(min_length=1, max_length=80)
    value: Number = Field(ge=0, le=1)


class MarkPerformanceContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    target: MarkObservation


class CaptureBodyPoseContext(MarkPerformanceContext):
    revision: int = Field(ge=0, strict=True)
    posture: Literal["closed", "open"]


class ShaperOutputContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    sourceRevision: int = Field(ge=0)
    engine: str = Field(pattern=r"^[a-f0-9]{32}$")
    outputRevision: int = Field(ge=0)
    device: list[str] = Field(min_length=1, max_length=1)
    rate: int | str = Field(union_mode="left_to_right")
    blockSize: list[Literal["128", "256", "512", "1024", "2048"]] = Field(min_length=1, max_length=1)


class VideoSessionContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    jobId: str = Field(min_length=1, max_length=128)
    generation: str = Field(min_length=1, max_length=128)
    epoch: int = Field(ge=0)


class VideoContext(VideoSessionContext):
    playing: bool


class SeekContext(VideoSessionContext):
    positionS: Number = Field(ge=0)


class PersonContext(VideoSessionContext):
    person: list[str] = Field(min_length=1, max_length=1)
    previousPersonId: str = Field(max_length=128)


class CalibrationContext(VideoSessionContext):
    personId: str = Field(min_length=1, max_length=128)
    previousCalibrationId: str = Field(max_length=128)


class SourceContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    sourceRevision: int = Field(ge=0)


class TrackedSourceContext(SourceContext):
    selectedJob: list[str] = Field(min_length=1, max_length=1)


class SavedVideoContext(SourceContext):
    media: list[str] = Field(min_length=1, max_length=1)


class InboxVideoContext(SourceContext):
    inboxVideo: list[str] = Field(min_length=1, max_length=1)
    previousJobId: str = Field(max_length=32)


class CancelInboxContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    inboxJobId: str = Field(pattern=r"^[a-f0-9]{32}$")


class CameraStartContext(SourceContext):
    rotation: list[Literal["0", "90", "180", "270"]] = Field(min_length=1, max_length=1)


class StartCameraContext(CameraStartContext):
    device: list[str] = Field(min_length=1, max_length=1)


class StartIndexedCameraContext(CameraStartContext):
    index: int = Field(ge=0, le=32)


class CameraTrackingContext(SourceContext):
    streamId: str = Field(min_length=1, max_length=128)


class SelectCameraContext(CameraTrackingContext):
    person: list[str] = Field(min_length=1, max_length=1)
    previousPersonId: str = Field(max_length=128)


class CalibrateCameraContext(CameraTrackingContext):
    personId: str = Field(min_length=1, max_length=128)
    previousCalibrationId: str = Field(max_length=128)


class StartCaptureContext(SourceContext):
    previousCaptureId: str = Field(max_length=32)
    duration: list[Literal["30", "60", "120", "300"] | CaptureProfileEdition] = Field(min_length=1, max_length=1)
    recordCamera: bool


class StopCaptureContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    captureId: str = Field(pattern=r"^[a-f0-9]{32}$")


class RecoverTakeContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    takeId: str = Field(pattern=r"^[a-f0-9]{32}$")
    recoveryRevision: str = Field(pattern=r"^[a-f0-9]{64}$")


class PrepareTakeContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    selectedTake: list[Annotated[str, Field(pattern=r"^[a-f0-9]{32}(?::[a-f0-9]{64})?$")]] = Field(min_length=1, max_length=1)
    previousExportId: str = Field(max_length=32)
    exportProfile: list[Literal["default"] | CaptureProfileEdition] = Field(default_factory=list, max_length=1)


class CancelExportContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    exportId: str = Field(pattern=r"^[a-f0-9]{32}$")


class SelectPreparedTakeContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    previousExportId: str = Field(max_length=32)
    historyChoice: list[Annotated[str, Field(pattern=r"^[a-f0-9]{32}:[a-f0-9]{64}$")]] = Field(min_length=1, max_length=1)


class SaveTakeProfileContext(CancelExportContext):
    edition: str = Field(pattern=r"^[a-f0-9]{64}$")
    name: str = Field(min_length=1, max_length=120)


class CopyExportContext(CancelExportContext):
    destination: list[str] = Field(min_length=1, max_length=1)
    format: list[Literal["mp4", "mkv", "both"]] = Field(min_length=1, max_length=1)


class VerifyCopyContext(CancelExportContext):
    deliveryId: str = Field(pattern=r"^[a-f0-9]{32}$")


class Action(Contract):
    name: Literal["setMaster", "setVoiceGain", "setVoiceSwitch", "setVoiceTimbre", "setOutputGain", "undo", "redo",
                  "setVideoPlaying", "seekVideo", "selectVideoPerson", "calibrateVideo", "selectTrackedSource",
                  "startHostCamera", "startIndexedCamera", "stopHostCamera", "selectCameraPerson", "calibrateCameraPerson",
                  "startCapture", "stopCapture", "recoverTake", "prepareTakePreview", "cancelTakeExport", "openSavedVideo", "prepareInboxVideo", "cancelInboxVideo",
                  "selectPreparedTake", "saveTakeProfile", "copyTakeExport", "verifyTakeCopy", "applySavedPreset", "replaceSavedPreset", "savePresetCopy",
                  "setPerformanceControl", "setPauseBehavior", "setMovementResponse", "setZoneResponse",
                  "setBodyVolume", "setAlgorithmSection", "setVoiceRoute", "createVoiceRoute", "replaceActiveVoiceRoute", "removeVoiceRoute", "editVoiceRoute", "editVoiceRouteTerm",
                  "appendVoiceRouteTerm", "removeVoiceRouteTerm", "captureBodyPose", "applyMacro", "markPerformance", "setShaperOutput"]
    surfaceId: ControlSurface
    sourceComponentId: str = Field(max_length=96)
    timestamp: AwareDatetime = Field(strict=False)
    context: (ActionContext | ApplyPresetContext | SelectedPresetContext | CopyPresetContext | PerformanceContext |
              PauseBehaviorContext | VoiceTimbreContext | MovementResponseContext | ZoneResponseContext | BodyVolumeContext |
              AlgorithmContext | VoiceRouteContext | CreateVoiceRouteContext | EditRouteSettingsContext |
              RouteTermAppendContext | RouteTermEditContext | RouteTermTargetContext |
              ReplaceVoiceRouteContext | VoiceRouteEditContext | MacroContext | MarkPerformanceContext | CaptureBodyPoseContext | ShaperOutputContext |
              VideoContext | SeekContext | PersonContext | CalibrationContext |
              TrackedSourceContext | StartCameraContext | StartIndexedCameraContext | SelectCameraContext | CalibrateCameraContext |
              StartCaptureContext | StopCaptureContext | RecoverTakeContext | PrepareTakeContext | CopyExportContext |
              SelectPreparedTakeContext | SaveTakeProfileContext | VerifyCopyContext | CancelExportContext |
              SavedVideoContext | InboxVideoContext | CancelInboxContext | SourceContext)
    userMessage: str | None = None
    catalogId: str | None = None
    metadata: dict | None = None


class ActionEnvelope(Contract):
    version: Literal["1.0"]
    action: Action


class FaceContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0)
    fundamentalHz: Number = Field(ge=FACE_HOME_HZ, le=FACE_MAX_HZ)


class FaceAction(Contract):
    name: Literal["setFaceFundamental"]
    surfaceId: Literal["rostro"]
    sourceComponentId: Literal["apply_tuning", "reset_tuning"]
    timestamp: AwareDatetime = Field(strict=False)
    context: FaceContext
    userMessage: str | None = None
    catalogId: str | None = None
    metadata: dict | None = None


class FaceEnvelope(Contract):
    version: Literal["1.0"]
    action: FaceAction


class SpatializerAction(Contract):
    name: Literal["setSpatializerControl", "setSpatializerNature", "setSpatializerPreset", "resetSpatializerMix", "controlSpatializerRecord"]
    surfaceId: Literal["spatializer"]
    sourceComponentId: str = Field(max_length=24)
    timestamp: AwareDatetime = Field(strict=False)
    context: SpatializerChange | SpatializerNature | SpatializerPreset | SpatializerMixRevision | SpatializerRecording
    userMessage: str | None = None
    catalogId: str | None = None
    metadata: dict | None = None


class SpatializerEnvelope(Contract):
    version: Literal["1.0"]
    action: SpatializerAction


def button(component_id, label, event_name=None, *, revision=True, **context):
    if revision:
        context = {"sessionId": path("sessionId"), "revision": path("revision"), **context}
    return [
        {"id": component_id, "component": "Button", "child": f"{component_id}_label",
         "action": {"event": {"name": event_name or OPERATIONS[component_id],
                              "context": context}}},
        {"id": f"{component_id}_label", "component": "Text", "text": label},
    ]


def runtime_state(state):
    source = state.get("source")
    shaper = state.get("shaper")
    body = "Sin fuente seleccionada"
    if not source:
        body = "Motor corporal sin iniciar"
    elif source["kind"] == "camera":
        camera = source.get("camera") or {}
        age = camera.get("sample_age_ms")
        if state.get("motion_frame") and age is not None and 0 <= age < 1000:
            body = "Recibiendo movimiento"
        else:
            body = "Sin movimiento reciente"
    elif source["kind"] == "video":
        body = "Fuente de video seleccionada"

    audio = "Sin confirmación del motor"
    if shaper and shaper.get("audio_disabled"):
        audio = "Audio desactivado"
    elif shaper and shaper.get("telemetry_valid"):
        audio = "Motor de audio activo"
    return body, audio


def voice_controls(voices):
    rows = []
    components = []
    data = {}
    for voice in voices:
        voice_id = voice["id"]
        key = f"voice_{voice_id}"
        slider = f"gain_{voice_id}"
        apply = f"apply_gain_{voice_id}"
        rows.append(key)
        data[key] = {"gain": voice["gain"], "label": f"Ganancia · {voice['label']}",
                     "muted": voice["muted"], "solo": voice["solo"]}
        switches = [f"{control}_{voice_id}" for control in ("muted", "solo")]
        components.extend([
            {"id": key, "component": "Column", "children": [slider, apply, *switches]},
            {"id": slider, "component": "Slider", "label": path(f"voices/{key}/label"),
             "min": 0, "max": 2, "steps": 200, "value": path(f"voices/{key}/gain")},
            *button(apply, f"Aplicar ganancia · {voice['label']}", "setVoiceGain", voice=voice_id,
                    gain=path(f"voices/{key}/gain")),
            *button(switches[0], f"{'Activar' if voice['muted'] else 'Silenciar'} · {voice['label']}",
                    "setVoiceSwitch", voice=voice_id, control="muted", enabled=not voice["muted"]),
            *button(switches[1], f"{'Quitar solo' if voice['solo'] else 'Solo'} · {voice['label']}",
                    "setVoiceSwitch", voice=voice_id, control="solo", enabled=not voice["solo"]),
        ])
    return data, [{"id": "voice_gains", "component": "Column", "children": rows}, *components]


def voice_timbre_controls(voices):
    tabs, components, data = [], [], {}
    for voice in voices:
        ident = voice["id"]
        group = f"voice_timbre_{ident}"
        children = []
        tabs.append({"title": f"Voz {ident} · {voice['label']}", "child": group})
        components.append({"id": group, "component": "Column", "children": children})
        data[group] = {"ratio": str(voice["ratio"])}
        values = {}
        for parameter, label, low, high, steps in (
            ("ratio", "Relación armónica", None, None, None),
            ("detune", "Desafinación", -.99, 1, 1990),
            ("phase_deg", "Fase (°)", -360, 360, 720),
            ("pan", "Paneo", -1, 1, 200),
            ("shape", "Forma de onda", 0, 1, 100),
        ):
            key = f"{parameter}_{ident}"
            value = values[parameter] = path(f"voiceTimbre/{group}/{parameter}")
            field = {"id": key, "label": label, "value": value}
            if parameter == "ratio":
                field.update(component="TextField", variant="shortText")
            else:
                data[group][parameter] = voice[parameter]
                field.update(component="Slider", min=low, max=high, steps=steps)
            children.append(key)
            components.append(field)
        apply = f"apply_voice_timbre_{ident}"
        children.append(apply)
        components.extend(button(apply, "Aplicar timbre", "setVoiceTimbre", voice=ident, **values))
    return data, [
        {"id": "voice_timbre_title", "component": "Text", "text": "Timbre por voz"},
        {"id": "voice_timbre_tabs", "component": "Tabs", "tabs": tabs},
        *components,
    ]


def movement_controls(controls, observation, pose_target):
    response, body = controls["response"], controls["body_volume"]
    data = {"movementResponse": response, "bodyVolume": body, "bodyVolumeMode": [body["mode"]]}
    tabs, components = [], []

    def group(key, title, source, fields, extras=()):
        tabs.append({"title": title, "child": key})
        children = []
        components.append({"id": key, "component": "Column", "children": children})
        for name, label, low, high, steps in fields:
            component = f"{key}_{name}"
            children.append(component)
            components.append({"id": component, "component": "Slider", "label": label,
                               "min": low, "max": high, "steps": steps, "value": path(f"{source}/{name}")})
        children.extend(item["id"] for item in extras)
        components.extend(extras)
        return children

    general = group("movement_general", "Respuesta general", "movementResponse", (
        ("core_falloff", "Atenuación hacia el centro", 0, 3, 300),
        ("snap", "Respuesta al impulso", 0, 1, 100),
        ("phase_depth", "Profundidad de fase (°)", 0, 180, 180),
        ("attack_ms", "Ataque del pulso (ms)", 10, 500, 490),
        ("tail_ms", "Caída del pulso (ms)", 50, 3000, 2950),
        ("impulse_threshold", "Umbral de impulso", .01, 2, 199),
    ), [{"id": "pluck_enabled", "component": "CheckBox", "label": "Pulsos de movimiento",
         "value": path("movementResponse/pluck_enabled")}])
    general.append("apply_movement_response")
    components.extend(button("apply_movement_response", "Aplicar respuesta general", "setMovementResponse",
                             settings={key: path(f"movementResponse/{key}") for key in MovementResponseTuning.model_fields}))

    level = observation.get("level")
    observed = observation.get("state") == "observed" and isinstance(level, (int, float)) and 0 <= level <= 1
    volume = group("body_volume_response", "Apertura de brazos", "bodyVolume", (
        ("closed_ratio", "Separación con brazos cerrados", 0, 10, 1000),
        ("open_ratio", "Separación con brazos abiertos", .01, 10, 999),
        ("smoothing_s", "Suavizado (s)", 0, 2, 200),
    ), [
        {"id": "body_volume_observed", "component": "Text",
         "text": f"Apertura observada · {level:.0%}" if observed else "Sin puntos suficientes para medir la apertura"},
        {"id": "body_volume_enabled", "component": "CheckBox", "label": "Controlar volumen con apertura",
         "value": path("bodyVolume/enabled")},
        {"id": "body_volume_mode", "component": "ChoicePicker", "label": "Respuesta a la apertura",
         "variant": "mutuallyExclusive", "value": path("bodyVolumeMode"), "options": [
             {"value": "scale", "label": "Ajusta el sonido del movimiento"},
             {"value": "pose", "label": "Sostiene sonido al abrir"},
         ]},
    ])
    volume.append("apply_body_volume")
    components.extend(button("apply_body_volume", "Aplicar respuesta a la apertura", "setBodyVolume",
                             mode=path("bodyVolumeMode"), **{key: path(f"bodyVolume/{key}") for key in (
                                 "enabled", "closed_ratio", "open_ratio", "smoothing_s",
                             )}))
    if pose_target is not None:
        data["bodyPoseTarget"] = pose_target
        for posture, label in (("closed", "Guardar postura cerrada"), ("open", "Guardar postura abierta")):
            ident = f"capture_body_pose_{posture}"
            volume.append(ident)
            components.extend(button(ident, label, "captureBodyPose",
                                     posture=posture, target=path("bodyPoseTarget")))

    for index in range(len(response["zones"])):
        zone = index + 1
        source = f"movementResponse/zones/{index}"
        children = group(f"movement_zone_{zone}", f"Zona {zone}", source, (
            ("sensitivity", "Sensibilidad", 0, 8, 800),
            ("distance", "Distancia al centro", 0, 5, 500),
            ("speed_range", "Rango de velocidad", .02, 10, 998),
            ("accel_range", "Rango de aceleración", .1, 100, 999),
        ))
        apply = f"apply_movement_zone_{zone}"
        children.append(apply)
        components.extend(button(apply, f"Aplicar zona {zone}", "setZoneResponse", zone=zone, settings=path(source)))
    return data, [
        {"id": "movement_response_title", "component": "Text", "text": "Respuesta al movimiento"},
        {"id": "movement_response_tabs", "component": "Tabs", "tabs": tabs},
        *components,
    ]


ALGORITHM_TABS = {
    "model": "Modelo y referencia", "prediction": "Predicción", "relation": "Relaciones",
    "collective": "Dinámica colectiva", "events": "Eventos", "filter": "Filtro de seguimiento",
    "bounded": "Filtro acotado", "one_euro": "One-Euro", "outliers": "Descarte de saltos",
    "joints": "Articulaciones", "acceleration": "Límites por articulación",
}
ALGORITHM_CHOICES = {
    "id": ("Interpretación del movimiento", {
        "baseline": "Base", "local": "Local", "relational": "Relacional",
        "angular": "Angular", "collective": "Colectivo",
    }),
    "reference": ("Referencia espacial", {
        "camera": "Cámara", "pelvis": "Pelvis", "torso": "Torso", "fixed": "Punto fijo",
    }),
    "relation_reference": ("Referencia para las relaciones", {
        "history": "Historial", "instantaneous": "Instante actual",
    }),
    "collective_support": ("Articulaciones requeridas", {"fixed": "Todas las elegidas", "observed": "Las observadas"}),
    "tracking_smoother": ("Método del filtro", {
        "bounded": "Suavizado acotado", "harmocap_one_euro": "One-Euro", "outlier_gate": "Descarte de saltos",
    }),
}
ALGORITHM_LABELS = {
    "fixed_x": "Punto fijo X", "fixed_y": "Punto fijo Y",
    "smoothing_s": "Suavizado del modelo (s)", "derivative_window_s": "Ventana de derivada (s)",
    "horizon_s": "Horizonte de predicción (s)", "max_gap_s": "Pausa máxima entre muestras (s)",
    "noise_velocity": "Ruido de velocidad (T/s)", "history_s": "Historial relacional (s)",
    "noise_delta": "Ruido de contribución (T/s)", "window_s": "Ventana colectiva (s)",
    "components": "Componentes colectivos", "ridge": "Regularización",
    "lag_s": "Retardo central (s)", "propagation_interval_s": "Intervalo de propagación (s)",
    "event_threshold": "Umbral del evento", "refractory_s": "Pausa entre eventos (s)",
    "event_duration_s": "Duración del candidato (s)", "tracking_filter_enabled": "Filtrar seguimiento",
    "tracking_hip_swap_guard": "Corregir intercambio de caderas",
    "tracking_median_frames": "Mediana causal (cuadros)", "tracking_smoothing_s": "Suavizado (s)",
    "tracking_one_euro_hip_swap_guard": "Corregir intercambio de caderas",
    "tracking_one_euro_mincutoff": "Corte mínimo (Hz)", "tracking_one_euro_beta": "Respuesta a la velocidad (β)",
    "tracking_one_euro_dcutoff": "Corte de derivada (Hz)", "tracking_outlier_tolerance": "Tolerancia de posición (T)",
    "tracking_outlier_recovery_frames": "Cuadros para recuperar la trayectoria",
}
JOINT_LABELS = (
    "Nariz", "Ojo izquierdo", "Ojo derecho", "Oreja izquierda", "Oreja derecha",
    "Hombro izquierdo", "Hombro derecho", "Codo izquierdo", "Codo derecho", "Muñeca izquierda", "Muñeca derecha",
    "Cadera izquierda", "Cadera derecha", "Rodilla izquierda", "Rodilla derecha", "Tobillo izquierdo", "Tobillo derecho",
)


def algorithm_controls(algorithm):
    data, nodes, tabs = {}, [], []
    for section, fields in ALGORITHM_FIELDS.items():
        group = f"algorithm_{section}"
        apply = f"apply_{group}"
        tab = ALGORITHM_TABS[section]
        tabs.append({"title": tab, "child": group})
        children = []
        nodes.append({"id": group, "component": "Column", "children": children})
        bindings = {}
        editors = []
        for field in fields:
            current = algorithm[field]
            if field == "joints":
                editors.extend((f"joint_{i}", label, i in current) for i, label in enumerate(JOINT_LABELS))
            elif field == "tracking_joint_accel_limits":
                editors.extend((f"limit_{i}", f"{label} (T/s²)", current[i]) for i, label in enumerate(JOINT_LABELS))
            elif field in ALGORITHM_CHOICES:
                editors.append((field, ALGORITHM_CHOICES[field][0], [current]))
            else:
                editors.append((field, ALGORITHM_LABELS[field], current))
        for key, label, value in editors:
            control_id = f"algorithm_field_{key}"
            data[key] = value
            bindings[key] = path(f"algorithm/{key}")
            control = {"id": control_id, "label": label, "value": bindings[key]}
            if key in ALGORITHM_CHOICES:
                options = [{"value": name, "label": text} for name, text in ALGORITHM_CHOICES[key][1].items()]
                control.update(component="ChoicePicker", variant="mutuallyExclusive", options=options)
            elif isinstance(value, bool):
                control.update(component="CheckBox")
            else:
                control.update(component="TextField", variant="number")
            children.append(control_id)
            nodes.append(control)
        children.append(apply)
        nodes.extend(button(apply, f"Aplicar · {tab}", "setAlgorithmSection", section=section, values=bindings))
    return data, [
        {"id": "algorithm_title", "component": "Text", "text": "Modelo de movimiento"},
        {"id": "algorithm_tabs", "component": "Tabs", "tabs": tabs},
        *nodes,
    ]


def algorithm_command(context, target):
    section, values = context.section, context.values.copy()
    if section in {"joints", "acceleration"}:
        prefix = "joint" if section == "joints" else "limit"
        keys = [f"{prefix}_{i}" for i in range(len(JOINT_LABELS))]
        if values.keys() != set(keys):
            raise ValueError("Faltan ajustes de articulaciones.")
        settings = [values[key] for key in keys]
        if section == "joints":
            if not all(isinstance(value, bool) for value in settings) or sum(settings) < 2:
                raise ValueError("Elegí al menos dos articulaciones.")
            values = {"joints": [i for i, selected in enumerate(settings) if selected]}
        else:
            values = {"tracking_joint_accel_limits": settings}
    else:
        for key in values.keys() & ALGORITHM_CHOICES.keys():
            option = values[key]
            if not isinstance(option, list) or len(option) != 1:
                raise ValueError(f"Elegí una opción para {ALGORITHM_CHOICES[key][0].lower()}.")
            values[key] = option[0]
    return SetAlgorithmSection(**target, revision=context.revision, section=section, values=values)


VOICE_ROUTE_PARAMETERS = {"gain": "Ganancia", "detune": "Afinación", "phase_deg": "Fase", "pan": "Panorama"}
ZONE_SIGNALS = {
    "gain": "Ganancia", "detune": "Afinación", "phase_deg": "Fase", "speed": "Velocidad",
    "acceleration": "Aceleración", "position_error": "Error de posición", "velocity_error": "Error de velocidad",
    "I": "Alineación con signo (I)", "R": "Componente perpendicular (R)", "A": "Amplitud relativa al ruido (A)", "angle_deg": "Ángulo",
    "angular_velocity": "Velocidad angular con signo", "angular_speed": "Rapidez angular",
    "angular_error": "Error angular", "event": "Evento", "center_score": "Evidencia de propagación",
}
OTHER_SIGNALS = {
    "collective.residual": "Colectivo · Residuo", "collective.change": "Colectivo · Cambio",
    "collective.rank": "Colectivo · Rango", "global.speed": "Cuerpo · Velocidad",
    "global.angle_deg": "Cuerpo · Ángulo",
}


def voice_route_signal_label(signal, catalog):
    if signal not in catalog:
        return "Señal fuera del catálogo"
    parts = signal.split(".")
    if parts[0] == "zone":
        return f"Zona {parts[1]} · {ZONE_SIGNALS.get(parts[2], parts[2])}"
    if parts[:2] == ["collective", "mode"]:
        return f"Colectivo · Modo {parts[2]}"
    return OTHER_SIGNALS.get(signal, signal)


def voice_route_controls(routes, voices):
    voice_labels = {voice["id"]: voice["label"] for voice in voices}
    catalog = signal_catalog()
    route_options = []
    seen = {}
    for route in routes:
        voice_id = route["voice"]
        voice = f"{voice_id} · {voice_labels[voice_id][:16]}"
        parameter = VOICE_ROUTE_PARAMETERS[route["target"]]
        status = "activo" if route["enabled"] else "inactivo"
        terms = route["terms"]
        source = voice_route_signal_label(terms[0]["source"], catalog)
        if len(terms) > 1:
            source += f" + {len(terms) - 1}"
        description = f"{voice} · {parameter} · {source}"
        count = seen[description] = seen.get(description, 0) + 1
        if count > 1:
            description += f" ({count})"
        route_options.append({"value": route["id"], "label": f"{description} · {status}"})

    data = {"routeSelection": [], "routeVoice": [], "routeTarget": [], "routeSource": []}
    nodes = [
        {"id": "voice_routes_title", "component": "Text", "text": "Señales del cuerpo → voces"},
        {"id": "voice_route_tabs", "component": "Tabs", "tabs": [
            {"title": "Ruteos del preset", "child": "voice_route_list"},
            {"title": "Agregar ruteo", "child": "voice_route_create"},
        ]},
    ]

    def choice(key, label, options):
        return {"id": key, "component": "ChoicePicker", "label": label, "variant": "mutuallyExclusive",
                "value": path(key), "options": options, "filterable": len(options) > 10}

    if route_options:
        nodes.extend([
            {"id": "voice_route_list", "component": "Column",
             "children": ["routeSelection", "open_voice_route", "enable_voice_route", "disable_voice_route"]},
            choice("routeSelection", "Conexión", route_options),
            *button("open_voice_route", "Editar conexión", "showVoiceRoute", revision=False, selection=path("routeSelection")),
            *button("enable_voice_route", "Habilitar conexión", "setVoiceRoute",
                    route=path("routeSelection"), enabled=True),
            *button("disable_voice_route", "Deshabilitar conexión", "setVoiceRoute",
                    route=path("routeSelection"), enabled=False),
        ])
    else:
        nodes.append({"id": "voice_route_list", "component": "Text", "text": "Este preset no tiene ruteos."})

    if len(routes) < 128:
        nodes.extend([
            {"id": "voice_route_create", "component": "Column",
             "children": ["routeVoice", "routeTarget", "routeSource", "create_voice_route"]},
            choice("routeVoice", "Voz destino", [
                {"value": str(i), "label": f"{i} · {label[:32]}"} for i, label in voice_labels.items()
            ]),
            choice("routeTarget", "Parámetro", [{"value": key, "label": label} for key, label in VOICE_ROUTE_PARAMETERS.items()]),
            choice("routeSource", "Señal de entrada", [
                {"value": signal, "label": f"{voice_route_signal_label(signal, catalog)} ({unit})"}
                for signal, unit in catalog.items()
            ]),
            *button("create_voice_route", "Guardar conexión inactiva", "createVoiceRoute",
                    voice=path("routeVoice"), target=path("routeTarget"), source=path("routeSource")),
        ])
    else:
        nodes.append({"id": "voice_route_create", "component": "Text", "text": "El preset alcanzó el límite de ruteos."})
    return data, nodes


def voice_route_editor(state, selection):
    route_id, _, part = selection.partition(".")
    preset = state["preset"]
    data = {"sessionId": state["session"]["session_id"], "revision": state["session"]["desired_revision"],
            "routeId": route_id}
    route_index = next((i for i, item in enumerate(preset["routes"]) if item["id"] == route_id), None)
    nodes = [{"id": "root", "component": "Column", "children": []}]
    children = nodes[0]["children"]

    def add(*new):
        for node in new:
            if node["id"].endswith("_label"):
                continue
            children.append(node["id"])
        nodes.extend(new)

    def navigate(ident, label, selected):
        add(*button(ident, label, "showVoiceRoute", revision=False, selection=selected))

    def title(label):
        add({"id": "route_detail_title", "component": "Text", "text": label})

    def choose(key, label, value, options, *, filterable=False):
        data[key] = [value] if value is not None else []
        add({"id": f"edit_route_{key}", "component": "ChoicePicker", "label": label, "variant": "mutuallyExclusive",
             "value": path(key), "options": [{"value": item, "label": text} for item, text in options.items()],
             "filterable": filterable})

    def tune(document, labels):
        for key, label in labels.items():
            data[key] = document[key]
            node = {"id": f"edit_route_{key}", "label": label, "value": path(key)}
            if isinstance(data[key], bool):
                node.update(component="CheckBox")
            else:
                node.update(component="TextField", variant="number")
            add(node)

    navigate("return_to_weaver", "Volver a Weaver", [])
    if route_index is None:
        title("Esta conexión ya no está en el preset activo.")
        return data, nodes

    route = preset["routes"][route_index]
    route_target = {"routeId": path("routeId")}
    catalog = signal_catalog()
    sources = {signal: f"{voice_route_signal_label(signal, catalog)} ({unit})" for signal, unit in catalog.items()}
    terms = route["terms"]
    if part:
        navigate("return_to_route", "Volver a la conexión", [route_id])
        index = int(part)
        if index >= len(terms):
            title("Esta entrada ya no está en la conexión.")
            return data, nodes
        term = terms[index]
        title(f"Entrada {index + 1} · {voice_route_signal_label(term['source'], catalog)}")
        choose("source", "Señal de entrada", term["source"], sources, filterable=True)
        fields = {"weight": "Peso", "offset": "Desplazamiento", "exponent": "Exponente",
                  "deadband": "Zona muerta", "absolute": "Usar valor absoluto"}
        tune(term, fields)
        target = {**route_target, "index": index}
        add(*button("apply_voice_route_term", "Aplicar transformación", "editVoiceRouteTerm", **target,
                    source=path("source"), **{key: path(key) for key in fields}))
        if len(terms) > 1:
            add(*button("remove_voice_route_term", "Quitar esta entrada", "removeVoiceRouteTerm", **target))
        return data, nodes

    title("Editar conexión activa" if route["enabled"] else "Editar conexión inactiva")
    previous = next((item for item in preset["routes"] if item["enabled"] and not route["enabled"]
                     and (item["voice"], item["target"]) == (route["voice"], route["target"])), None)
    if previous is not None:
        prior_source = voice_route_signal_label(previous["terms"][0]["source"], catalog)
        add({"id": "current_voice_route", "component": "Text", "text": f"Conexión actual · {prior_source}"})
        add(*button("replace_active_voice_route", "Reemplazar la conexión activa", "replaceActiveVoiceRoute",
                    **route_target, replacedId=previous["id"]))
    else:
        enabled = route["enabled"]
        ident = "disable_voice_route" if enabled else "enable_voice_route"
        label = "Deshabilitar conexión" if enabled else "Habilitar conexión"
        add(*button(ident, label, "setVoiceRoute", route=[route_id], enabled=not enabled))

    choose("voice", "Voz destino", str(route["voice"]), {
        str(voice["id"]): f'{voice["id"]} · {voice["label"]}' for voice in preset["voices"]
    })
    choose("parameter", "Parámetro", route["target"], VOICE_ROUTE_PARAMETERS)
    choose("mix", "Combinar entradas", route["mix"],
           {"sum": "Sumar", "mean": "Promediar", "max": "Máximo", "product": "Multiplicar"})
    choose("missing", "Cuando falta una señal", route["missing"],
           {"silence": "Silenciar la voz", "zero": "Usar cero para esa entrada"})
    fields = {"clamp_min": "Límite inferior", "clamp_max": "Límite superior", "smoothing_s": "Suavizado (s)"}
    tune(route, fields)
    add(*button("apply_voice_route", "Aplicar ajustes de la conexión", "editVoiceRoute", **route_target,
                **{key: path(key) for key in ("voice", "parameter", "mix", "missing", *fields)}))
    for index, term in enumerate(terms):
        navigate(f"open_voice_term_{index}", f"Entrada {index + 1} · {voice_route_signal_label(term['source'], catalog)}",
                 [f"{route_id}.{index}"])
    if len(terms) < 32:
        choose("source", "Nueva señal", None, sources, filterable=True)
        add(*button("append_voice_route_term", "Agregar entrada", "appendVoiceRouteTerm", **route_target, source=path("source")))
    if any(index == route_index for _, _, index in route_macro_targets(preset)):
        add({"id": "voice_route_macro", "component": "Text", "text": "Un macro usa esta conexión."})
    else:
        add(*button("remove_voice_route", "Quitar conexión del preset", "removeVoiceRoute", **route_target))
    return data, nodes


def video_control(video):
    playing = video["playing"]
    data = {"jobId": video["job_id"], "generation": video["generation"], "epoch": video["epoch"],
            "playing": playing, "status": "Video en reproducción" if playing else "Video en pausa"}
    target = {"sessionId": path("sessionId"), "jobId": path("video/jobId"),
              "generation": path("video/generation"), "epoch": path("video/epoch")}
    components = [
        {"id": "video_transport", "component": "Column", "children": ["video_status", "toggle_video"]},
        {"id": "video_status", "component": "Text", "text": path("video/status")},
        *button("toggle_video", "Pausar video" if playing else "Reproducir video", "setVideoPlaying",
                revision=False, **target, playing=not playing),
    ]
    if video["duration_s"] > 0:
        duration = video["duration_s"]
        data["seekToS"] = min(duration, video["position_s"])
        components[0]["children"].extend(["video_seek", "apply_seek"])
        components.extend([
            {"id": "video_seek", "component": "Slider", "label": "Posición del video (s)",
             "min": 0, "max": duration, "steps": max(1, round(duration * 10)), "value": path("video/seekToS")},
            *button("apply_seek", "Ir a la posición", "seekVideo", revision=False,
                    **target, positionS=path("video/seekToS")),
        ])
    if video["person_ids"]:
        current = video["person_id"]
        data.update(personId=current or "", person=[current] if current in video["person_ids"] else [])
        components[0]["children"].extend(["video_person", "apply_person"])
        components.extend([
            {"id": "video_person", "component": "ChoicePicker", "label": "Persona que guía el instrumento",
             "variant": "mutuallyExclusive", "value": path("video/person"),
             "options": [{"label": f"Persona {index}", "value": value}
                         for index, value in enumerate(video["person_ids"], 1)]},
            *button("apply_person", "Aplicar persona", "selectVideoPerson", revision=False,
                    **target, person=path("video/person"), previousPersonId=path("video/personId")),
        ])
    return data, components


CAMERA_ORIENTATIONS = {"0": "Horizontal", "90": "Vertical · giro a la derecha",
                       "180": "Horizontal · invertida", "270": "Vertical · giro a la izquierda"}


def camera_controls(camera, source):
    target = {"sessionId": path("sessionId"), "sourceRevision": path("sourceRevision")}
    status = {
        "warming": "Preparando la cámara del equipo…",
        "error": "No se pudo abrir la cámara. Revisá la conexión o si otra aplicación la está usando.",
        "stalled": "La cámara dejó de enviar imágenes. Revisá la conexión.",
        "ready": "Cámara del equipo en vivo",
        "idle": "Cámara del equipo apagada",
    }.get(camera["status"], "Cámara del equipo sin confirmar")
    data = {"cameraStatus": status}
    root = {"id": "host_camera", "component": "Column", "children": ["camera_status"]}
    components = [root, {"id": "camera_status", "component": "Text", "text": path("cameraStatus")}]
    children = root["children"]
    message = None
    if camera["recording"]:
        message = "Detené la grabación antes de cambiar o apagar la cámara."
    elif not camera["configured"]:
        message = "Configurá el seguimiento en el equipo del laboratorio."
    else:
        cameras = camera["cameras"]
        active = camera["active_device"]
        default = active if any(c["id"] == active for c in cameras) else cameras[0]["id"] if len(cameras) == 1 else None
        data.update(cameraDevice=[default] if default else [], cameraRotation=[str(camera["rotation"])])
        if cameras:
            children.append("camera_choice")
            components.append({"id": "camera_choice", "component": "ChoicePicker", "label": "Cámara conectada al equipo",
                "variant": "mutuallyExclusive", "value": path("cameraDevice"),
                "options": [{"label": f"{c['label']} · cámara {c['index']}", "value": c["id"]} for c in cameras]})
        children.append("camera_rotation")
        components.append({"id": "camera_rotation", "component": "ChoicePicker", "label": "Orientación",
             "variant": "mutuallyExclusive", "value": path("cameraRotation"),
             "options": [{"label": label, "value": value} for value, label in CAMERA_ORIENTATIONS.items()]})
        if cameras:
            children.append("start_camera")
            components.extend(button("start_camera", "Usar cámara del equipo", "startHostCamera", revision=False, **target,
                    device=path("cameraDevice"), rotation=path("cameraRotation")))
        else:
            message = ("El equipo no ofrece cámaras por nombre. Podés elegir un índice si conocés la cámara."
                       if camera["supported"] else "Este equipo identifica sus cámaras por índice.")
        data["cameraIndex"] = camera["active_index"] if camera["active_index"] is not None else 0
        children.extend(["camera_index", "start_indexed_camera"])
        components.extend([
            {"id": "camera_index", "component": "Slider", "label": "Índice de cámara", "min": 0, "max": 32,
             "steps": 32, "value": path("cameraIndex")},
            *button("start_indexed_camera", "Usar índice de cámara", "startIndexedCamera", revision=False, **target,
                    index=path("cameraIndex"), rotation=path("cameraRotation")),
        ])
    if message:
        children.append("camera_availability")
        components.append({"id": "camera_availability", "component": "Text", "text": message})
    if source.get("kind") == "camera" and not camera["recording"]:
        children.append("stop_camera")
        components.extend(button("stop_camera", "Apagar cámara del equipo", "stopHostCamera", revision=False, **target))
    return data, components


def live_tracking_controls(tracking):
    children = ["live_tracking_status"]
    section = [
        {"id": "live_tracking", "component": "Column", "children": children},
        {"id": "live_tracking_status", "component": "Text",
         "text": ("Persona calibrada para esta cámara" if tracking["calibrated"] else
                  "Persona sin calibrar para esta cámara" if tracking["person_ids"] else
                  "Esperando una persona en el encuadre de la cámara.")},
    ]
    data = {"cameraStream": tracking["stream_id"]}
    people = tracking["person_ids"]
    if not people:
        return data, section
    selected = tracking["person_id"]
    data["livePerson"] = [selected] if selected in people else []
    target = {"sessionId": path("sessionId"), "sourceRevision": path("sourceRevision"), "streamId": path("cameraStream")}
    children.extend(["camera_person", "apply_live_person"])
    section.extend([
        {"id": "camera_person", "component": "ChoicePicker", "label": "Persona que guía el instrumento",
         "variant": "mutuallyExclusive", "value": path("livePerson"),
         "options": [{"label": f"Persona {index}", "value": person} for index, person in enumerate(people, 1)]},
        *button("apply_live_person", "Aplicar persona", "selectCameraPerson", revision=False, **target,
                person=path("livePerson"), previousPersonId=selected or ""),
    ])
    if tracking["can_calibrate"]:
        children.append("calibrate_live")
        section.extend(button("calibrate_live", "Calibrar persona seleccionada", "calibrateCameraPerson", revision=False,
                              **target, personId=selected, previousCalibrationId=tracking["calibration_id"] or ""))
    elif not tracking["calibrated"]:
        children.append("live_calibration_help")
        section.append({"id": "live_calibration_help", "component": "Text",
                        "text": "Para calibrar, poné los hombros y las caderas dentro del encuadre."})
    return data, section


CAPTURE_LABELS = {
    "starting": "Preparando la grabación…",
    "recording": "Grabación en curso",
    "stopping": "Cerrando y guardando la grabación…",
    "complete": "Grabación guardada en el equipo",
    "failed": "No se pudo guardar la grabación completa. Revisá la toma en el laboratorio corporal.",
}


def capture_controls(capture):
    data = {"captureId": capture["id"] or "", "captureStatus": CAPTURE_LABELS.get(capture["status"], "Grabación detenida")}
    children = ["recording_status"]
    section = [
        {"id": "recording", "component": "Column", "children": children},
        {"id": "recording_status", "component": "Text", "text": path("captureStatus")},
    ]
    if capture["status"] in {"starting", "recording"}:
        if capture.get("max_seconds") is not None:
            children.append("recording_limit")
            video = "Con imagen de cámara" if capture["record_camera"] else "Sin imagen de cámara"
            section.append({"id": "recording_limit", "component": "Text",
                            "text": f"Límite · {capture['max_seconds']:g} s · {video}"})
        children.append("stop_capture")
        section.extend(button("stop_capture", "Detener grabación", "stopCapture", revision=False,
                              sessionId=path("sessionId"), captureId=path("captureId")))
    elif capture["status"] != "stopping" and capture["availability"] in {"camera", "video"}:
        camera_available = capture["availability"] == "camera"
        profiles = capture.get("profiles", ())
        data["captureDuration"] = ["120"]
        children.extend(["capture_destination", "capture_duration"])
        section.extend([{"id": "capture_destination", "component": "Text",
                         "text": "El sonido y los datos de la toma se guardan en el equipo del laboratorio."},
                        {"id": "capture_duration", "component": "ChoicePicker",
                        "label": "Duración o perfil de grabación" if profiles else "Duración máxima de la toma",
                        "variant": "mutuallyExclusive", "value": path("captureDuration"),
                        "options": [
                            *[{"label": label, "value": value} for label, value in
                              (("30 segundos", "30"), ("1 minuto", "60"), ("2 minutos", "120"), ("5 minutos", "300"))],
                            *[{"label": f"{profile['label']} · {profile['duration']:g} s",
                               "value": profile["value"]} for profile in profiles],
                        ]}])
        if camera_available:
            data["captureImages"] = False
            children.append("capture_images")
            section.append({"id": "capture_images", "component": "CheckBox",
                            "label": "Incluir imagen de la cámara del equipo", "value": path("captureImages")})
        children.append("start_capture")
        section.extend(button("start_capture", "Iniciar grabación", "startCapture", revision=False,
                              sessionId=path("sessionId"), sourceRevision=path("sourceRevision"),
                              previousCaptureId=path("captureId"), duration=path("captureDuration"),
                              recordCamera=path("captureImages") if camera_available else False))
    elif capture["status"] != "stopping":
        children.append("capture_unavailable")
        section.append({"id": "capture_unavailable", "component": "Text",
                        "text": ("Activá el audio del laboratorio antes de grabar." if capture["availability"] == "audio_disabled"
                                 else "Encendé una cámara o reproducí un video para grabar.")})
    return data, section


TAKE_STATUS = {"starting": "Preparando", "recording": "En curso", "stopping": "Guardando",
               "failed": "Incompleta", "interrupted": "Interrumpida"}
RECOVERY_STATUS = {"recovering": "Recuperando la toma…", "interrupted": "Recuperación interrumpida",
                   "failed": "No se pudo recuperar la toma", "unconfirmed": "Recuperación sin confirmar"}
EXPORT_STATUS = {"rendering": "Preparando el video…", "cancelling": "Cancelando la preparación…",
                 "complete": "Video MP4 listo.",
                 "mkv_ready": "El archivo MKV está listo.",
                 "failed": "No se pudo preparar el video. La toma original sigue en el equipo.",
                 "cancelled": "Preparación cancelada. La toma original sigue en el equipo."}


def take_controls(takes, export, recording, profiles=()):
    children = ["takes_title"]
    section = [{"id": "takes", "component": "Column", "children": children},
               {"id": "takes_title", "component": "Text", "text": "Tomas recientes"}]
    data = {"exportId": export["id"] or "", "exportStatus": EXPORT_STATUS.get(export["status"], "")}
    if history := export.get("history"):
        data["historyChoice"] = []
        children.extend(["prepared_history", "select_prepared_take"])
        section.extend([
            {"id": "prepared_history", "component": "ChoicePicker", "label": "Videos preparados",
             "variant": "mutuallyExclusive", "value": path("historyChoice"), "options": history},
            *button("select_prepared_take", "Seleccionar video guardado", "selectPreparedTake", revision=False,
                    sessionId=path("sessionId"), previousExportId=path("exportId"), historyChoice=path("historyChoice")),
        ])
    available = []
    export_take = None
    for index, take in enumerate(takes, 1):
        ready = take["id"] in export["ready_take_ids"]
        label = take["label"]
        if take["id"] == export["take_id"]:
            export_take = label
        status = TAKE_STATUS.get(take["status"], "MP4 listo" if ready else "Guardada" if take["has_video"] else "Guardada sin imagen")
        if take["can_export"]:
            available.append({"label": label, "value": take["id"]})
        component_id = f"take_{index}"
        children.append(component_id)
        section.append({"id": component_id, "component": "Text", "text": f"{label} · {status}"})
        if recovery := take.get("recovery"):
            if recovery["can_export"]:
                available.append({"label": f"Fragmento recuperado · {label}",
                                  "value": f"{take['id']}:{recovery['revision']}"})
            recovery_status = RECOVERY_STATUS.get(recovery["status"])
            if recovery["status"] == "recovered":
                recovery_status = ("Audio y bitácora recuperados parcialmente" if recovery["journal_ready"]
                                   else "Audio recuperado parcialmente · bitácora sin recuperar")
            if not recovery["durable"]:
                recovery_status = "El resultado de la recuperación no pudo guardarse"
            if recovery_status:
                component = f"take_recovery_{take['id']}"
                children.append(component)
                section.append({"id": component, "component": "Text", "text": recovery_status})
            if recovery["available"]:
                ident = take["id"]
                data.setdefault("takeRecovery", {})[ident] = recovery["revision"]
                component = f"recover_take_{ident}"
                children.append(component)
                action_label = "Recuperar" if recovery["status"] == "idle" else "Reintentar recuperación"
                section.extend(button(component, f"{action_label} · {label}", "recoverTake", revision=False,
                                      sessionId=path("sessionId"), takeId=ident,
                                      recoveryRevision=path(f"takeRecovery/{ident}")))
    if not takes:
        children.append("no_takes")
        section.append({"id": "no_takes", "component": "Text", "text": "Todavía no hay tomas en este equipo."})
    if data["exportStatus"]:
        children.append("export_status")
        section.append({"id": "export_status", "component": "Text", "text": path("exportStatus")})
        if export_take or export.get("recovered_prefix"):
            children.append("export_take")
            label = (" · ".join(filter(None, ("Fragmento recuperado", export_take)))
                     if export.get("recovered_prefix") else export_take)
            section.append({"id": "export_take", "component": "Text",
                            "text": label})
        if video_format := export.get("video_format"):
            children.append("export_video_format")
            section.append({"id": "export_video_format", "component": "Text",
                            "text": f"{video_format['width']} × {video_format['height']} · {video_format['fps']} fps"})
    if export["status"] == "rendering":
        children.append("cancel_export")
        section.extend(button("cancel_export", "Cancelar preparación", "cancelTakeExport", revision=False,
                              sessionId=path("sessionId"), exportId=path("exportId")))
    elif available and not recording and export["status"] != "cancelling":
        data["selectedTake"] = [available[0]["value"]] if len(available) == 1 and ":" not in available[0]["value"] else []
        children.append("take_choice")
        section.append({"id": "take_choice", "component": "ChoicePicker", "label": "Toma para preparar como MP4",
                        "variant": "mutuallyExclusive", "value": path("selectedTake"), "options": available})
        selection = {}
        if profiles:
            data["exportProfile"] = ["default"]
            selection["exportProfile"] = path("exportProfile")
            children.append("export_profile")
            section.append({"id": "export_profile", "component": "ChoicePicker", "label": "Perfil de exportación",
                            "variant": "mutuallyExclusive", "value": path("exportProfile"),
                            "options": [{"value": "default", "label": "Estándar · 720p · 30 fps"},
                                        *[{"value": profile["value"], "label": profile["label"]} for profile in profiles]]})
        children.append("prepare_preview")
        section.extend(button("prepare_preview", "Preparar MP4", "prepareTakePreview", revision=False,
                              sessionId=path("sessionId"), selectedTake=path("selectedTake"),
                              previousExportId=path("exportId"), **selection))
    return data, section


def take_copy_controls(copies, export_status):
    children = ["copy_title"]
    section = [{"id": "take_copies", "component": "Column", "children": children},
               {"id": "copy_title", "component": "Text", "text": "Copias de la toma preparada"}]
    formats = {"mkv": "MKV", **({"mp4": "MP4", "both": "MP4 y MKV"} if export_status == "complete" else {})}
    labels = {row["id"]: f"{'Drive' if row['kind'] == 'drive' else 'Carpeta del equipo'} · {row['label']}"
              for row in copies["destinations"]}
    data = {}
    target = {"sessionId": path("sessionId"), "exportId": path("exportId")}
    if labels:
        data = {"copyDestination": [next(iter(labels))] if len(labels) == 1 else [],
                "copyFormat": ["mp4" if "mp4" in formats else "mkv"]}
        children.extend(["copy_destination", "copy_format", "copy_take"])
        section.extend([
            {"id": "copy_destination", "component": "ChoicePicker", "label": "Destino confirmado",
             "variant": "mutuallyExclusive", "value": path("copyDestination"),
             "options": [{"value": ident, "label": label} for ident, label in labels.items()]},
            {"id": "copy_format", "component": "ChoicePicker", "label": "Formato de la copia",
             "variant": "mutuallyExclusive", "value": path("copyFormat"),
             "options": [{"value": key, "label": label} for key, label in formats.items()]},
            *button("copy_take", "Guardar copia", "copyTakeExport", revision=False, **target,
                    destination=path("copyDestination"), format=path("copyFormat")),
        ])
    else:
        children.append("no_copy_destination")
        section.append({"id": "no_copy_destination", "component": "Text",
                        "text": "Elegí una carpeta en el laboratorio del equipo para guardar una copia."})
    statuses = {"copying": "Guardando", "verifying": "Verificando", "complete": "Copia verificada",
                "unconfirmed": "Guardado sin confirmar"}
    for delivery in copies["deliveries"]:
        ident = delivery["id"]
        label = labels.get(delivery["destination"], "Destino anterior")
        status = statuses[delivery["status"]]
        component = f"copy_status_{ident}"
        children.append(component)
        section.append({"id": component, "component": "Text",
                        "text": f"{label} · {formats.get(delivery['format'], delivery['format'].upper())} · {status}"})
        if delivery["status"] == "unconfirmed" and delivery["destination"] in labels:
            verify = f"verify_copy_{ident}"
            children.append(verify)
            section.extend(button(verify, "Verificar copia", "verifyTakeCopy", revision=False, **target, deliveryId=ident))
    return data, section


def experience_mark_controls(count, target):
    children = ["experience_marks_count"]
    controls = [{"id": "experience_marks", "component": "Column", "children": children},
                {"id": "experience_marks_count", "component": "Text",
                 "text": f"Marcas de interpretación en esta sesión · {count}"}]
    if target:
        children.append("mark_performance")
        controls.extend(button("mark_performance", "Marcar «se siente bien»", "markPerformance", revision=False,
                               sessionId=path("sessionId"), target=path("experienceMarkTarget")))
    return {"experienceMarkTarget": target, "experienceMarkCount": count}, controls


def tracking_surface(state, tracked_sources, saved_videos, camera, capture, inbox, video_preview):
    source = state.get("source") or {}
    job = source.get("job") or {}
    status, _ = runtime_state(state)
    if source.get("kind") == "video":
        cached = job.get("cached_only", False)
        failure = ("No se pudo recuperar el seguimiento guardado. Revisá el video en el equipo del laboratorio."
                   if cached else "No se pudo preparar el seguimiento del video")
        progress = "Cargando el seguimiento guardado…" if cached else "Preparando seguimiento del video"
        status = {"ready": "Seguimiento de video listo", "error": failure,
                  "cancelled": "Seguimiento cancelado"}.get(job.get("status"), progress)
    data = {"sessionId": state["session"]["session_id"], "sourceStatus": status}
    children = ["source_status"]
    components = [
        {"id": "root", "component": "Column", "children": children},
        {"id": "source_status", "component": "Text", "text": path("sourceStatus")},
    ]
    if video_preview is not None:
        data["videoPreview"] = {**video_preview, "sessionId": data["sessionId"]}
    if source:
        data["sourceRevision"] = source["revision"]
    if tracked_sources and source.get("kind") != "camera":
        data["selectedJob"] = [job["id"]] if job.get("status") == "ready" else []
        children.extend(["tracked_source", "apply_source"])
        components.extend([
            {"id": "tracked_source", "component": "ChoicePicker", "label": "Videos con seguimiento listo",
             "variant": "mutuallyExclusive", "value": path("selectedJob"),
             "options": [{"label": candidate["name"], "value": candidate["id"]} for candidate in tracked_sources]},
            *button("apply_source", "Usar este video", "selectTrackedSource", revision=False,
                    sessionId=path("sessionId"), sourceRevision=path("sourceRevision"), selectedJob=path("selectedJob")),
        ])
    if saved_videos and source.get("kind") != "camera":
        data["savedVideo"] = [saved_videos[0]["id"]] if len(saved_videos) == 1 else []
        children.extend(["saved_video", "open_saved_video"])
        components.extend([
            {"id": "saved_video", "component": "ChoicePicker", "label": "Videos de la biblioteca del equipo",
             "variant": "mutuallyExclusive", "value": path("savedVideo"),
             "options": [{"label": item["name"], "value": item["id"]} for item in saved_videos]},
            *button("open_saved_video", "Abrir video guardado", "openSavedVideo", revision=False,
                    sessionId=path("sessionId"), sourceRevision=path("sourceRevision"), media=path("savedVideo")),
        ])
    if camera is not None:
        camera_data, section = camera_controls(camera, source)
        data.update(camera_data)
        components.extend(section)
        children.append("host_camera")
    tracking = (state.get("runtime") or {}).get("camera_tracking")
    if tracking is not None:
        tracking_data, section = live_tracking_controls(tracking)
        data.update(tracking_data)
        components.extend(section)
        children.append("live_tracking")
    if capture is not None:
        capture_data, section = capture_controls(capture)
        data.update(capture_data)
        components.extend(section)
        children.append("recording")
        if "takes" in capture:
            take_data, section = take_controls(capture["takes"], capture["export"],
                                                capture["status"] in {"starting", "recording", "stopping"},
                                                capture.get("profiles", ()))
            data.update(take_data)
            components.extend(section)
            children.append("takes")
            if media := capture.get("prepared_media"):
                data["preparedTake"] = {"sessionId": data["sessionId"], **media}
                if "mp4" in media:
                    children.append("review_prepared_take")
                    components.extend(button("review_prepared_take", "Abrir o cerrar la toma", "reviewPreparedTake",
                        revision=False, take=path("preparedTake")))
            if edition := capture.get("profile_edition"):
                data.update(takeProfileEdition=edition, takeProfileName="")
                children.extend(["take_profile_name", "save_take_profile"])
                components.extend([
                    {"id": "take_profile_name", "component": "TextField", "label": "Nombre del perfil",
                     "variant": "shortText", "value": path("takeProfileName")},
                    *button("save_take_profile", "Guardar ajustes de esta toma", "saveTakeProfile", revision=False,
                            sessionId=path("sessionId"), exportId=path("exportId"),
                            edition=path("takeProfileEdition"), name=path("takeProfileName")),
                ])
            if "copies" in capture:
                copy_data, section = take_copy_controls(capture["copies"], capture["export"]["status"])
                data.update(copy_data)
                components.extend(section)
                children.append("take_copies")
    if inbox is not None:
        labels = {"hashing": "Preparando seguimiento…", "probing": "Preparando seguimiento…",
                  "building": "Preparando seguimiento…", "ready": "Seguimiento listo para usar",
                  "error": "No se pudo preparar el seguimiento. Revisá el video y volvé a intentar.",
                  "cancelled": "Preparación cancelada"}
        current_job, phase = inbox["job_id"], inbox["status"]
        if phase in labels:
            children.append("preparation_status")
            components.append({"id": "preparation_status", "component": "Text", "text": labels[phase]})
        if current_job and phase in {"hashing", "probing", "building"}:
            children.append("cancel_inbox_video")
            components.extend(button("cancel_inbox_video", "Cancelar preparación", "cancelInboxVideo",
                                     revision=False, sessionId=path("sessionId"), inboxJobId=current_job))
        taking = capture and capture["status"] in {"starting", "recording", "stopping"}
        if not taking and source.get("kind") != "camera" and inbox.get("browser_upload_limit"):
            data["browserUploadLimit"] = inbox["browser_upload_limit"]
        if inbox["choices"] and not inbox["busy"] and not taking and source.get("kind") != "camera":
            data["inboxVideo"] = [inbox["choices"][0]["id"]] if len(inbox["choices"]) == 1 else []
            children.extend(["inbox_video", "prepare_inbox_video"])
            components.extend([
                {"id": "inbox_video", "component": "ChoicePicker", "label": "Videos para preparar",
                 "variant": "mutuallyExclusive", "value": path("inboxVideo"),
                 "options": [{"label": item["name"], "value": item["id"]} for item in inbox["choices"]]},
                *button("prepare_inbox_video", "Preparar seguimiento", "prepareInboxVideo", revision=False,
                        sessionId=path("sessionId"), sourceRevision=path("sourceRevision"),
                        previousJobId=current_job or "", inboxVideo=path("inboxVideo")),
            ])
    if inbox is None or not (inbox["choices"] or inbox["job_id"]):
        children.append("source_operator")
        components.append({"id": "source_operator", "component": "Text",
                           "text": ("Agregá un video desde el navegador del equipo del laboratorio."
                                    if inbox and inbox.get("browser_upload_limit") else
                                    "La preparación de videos no está habilitada en este equipo.")})
    video = controls_state(state)["video"]
    if video is None:
        return data, components
    data["video"], transport = video_control(video)
    children.append("video_transport")
    components.extend(transport)
    children.append("calibration_status")
    components.append({"id": "calibration_status", "component": "Text",
                       "text": "Persona calibrada para este video" if video["calibrated"] else "Persona sin calibrar para este video"})
    if video["can_calibrate"]:
        children.append("calibrate_video")
        components.extend(button("calibrate_video", "Calibrar persona seleccionada", "calibrateVideo", revision=False,
            sessionId=path("sessionId"), jobId=path("video/jobId"), generation=path("video/generation"),
            epoch=path("video/epoch"), personId=video["person_id"], previousCalibrationId=video["calibration_id"] or ""))
    elif not video["calibrated"]:
        children.append("calibration_unavailable")
        components.append({"id": "calibration_unavailable", "component": "Text",
                           "text": "Para calibrar, buscá un fotograma con hombros y caderas visibles."})
    return data, components


def performance_controls(controls):
    children = []
    section = [{"id": "performance_controls", "component": "Column", "children": children}]
    values = controls["performance"]
    for control, label, low, high, steps in (
        ("expression", "Realce expresivo", -1, 10, 1100),
        ("transient_mix", "Articulación · mezcla de transientes", 0, 1, 100),
        ("fundamental_hz", "Frecuencia fundamental (Hz)", 10, 440, 4300),
        ("expression_window_s", "Duración del contraste (s)", .02, 1, 98),
        ("transient_decay_s", "Cola de transientes (s)", .02, 2, 198),
        ("release_ms", "Tiempo de liberación (ms)", 0, 2000, 2000),
    ):
        if control == "fundamental_hz":
            children.append("tuning_and_timing")
            section.append({"id": "tuning_and_timing", "component": "Text", "text": "Afinación y tiempos"})
        apply = "apply_" + control
        bound = path("performance/" + control)
        children.extend([control, apply])
        section.extend([
            {"id": control, "component": "Slider", "label": label, "min": low, "max": high,
             "steps": steps, "value": bound},
            *button(apply, "Aplicar " + label[0].lower() + label[1:], "setPerformanceControl", control=control, value=bound),
        ])
    children.extend(["pause_behavior", "apply_pause_behavior"])
    section.extend([
        {"id": "pause_behavior", "component": "ChoicePicker", "label": "Al pausar",
         "variant": "mutuallyExclusive", "value": path("pauseBehavior"), "options": [
             {"value": "release", "label": "Dejar decaer el sonido"},
             {"value": "silence", "label": "Silenciar de inmediato"},
         ]},
        *button("apply_pause_behavior", "Aplicar comportamiento al pausar", "setPauseBehavior",
                behavior=path("pauseBehavior")),
    ])
    presets_macros = controls["macros"]
    macros = {macro["id"]: macro["value"] for macro in presets_macros}
    if macros:
        children.append("preset_macros_title")
        section.append({"id": "preset_macros_title", "component": "Text", "text": "Macros del preset"})
    for macro in presets_macros:
        ident, label = macro["id"], macro["label"][:100]
        slider, apply = "macro_" + ident, "apply_macro_" + ident
        bound = path("macros/" + ident)
        children.extend([slider, apply])
        section.extend([
            {"id": slider, "component": "Slider", "label": label, "min": 0, "max": 1, "steps": 100, "value": bound},
            *button(apply, "Aplicar " + label, "applyMacro", macroId=ident, value=bound),
        ])
    return {"performance": values, "pauseBehavior": [values["pause_behavior"]], "macros": macros}, section


def preset_controls(controls, presets):
    revision = controls["source_revision"]
    person = controls["person_id"]
    options = [{"label": p["name"], "value": f'{p["id"]}:{p["version"]}'} for p in presets]
    selected = next((option["value"] for option, preset in zip(options, presets)
                     if preset["id"] == controls["preset_id"]), None)
    data = {"presetSourceRevision": revision if revision is not None else -1,
            "presetPerson": person or "", "presetCalibrationId": controls["calibration_id"] or "",
            "presetCopyName": "", "presetSelection": [selected] if selected else [],
            "presetCalibrationPolicy": ["current" if person else "auto"]}
    target = {"sourceRevision": path("presetSourceRevision"), "personId": path("presetPerson"),
              "calibrationId": path("presetCalibrationId")}
    children = ["preset_library_title"]
    section = [
        {"id": "preset_library", "component": "Column", "children": children},
        {"id": "preset_library_title", "component": "Text", "text": "Configuraciones guardadas"},
    ]
    if options:
        children.append("preset_choice")
        section.append({"id": "preset_choice", "component": "ChoicePicker", "label": "Preset guardado",
                        "variant": "mutuallyExclusive", "value": path("presetSelection"), "options": options})
        if person:
            children.append("preset_calibration_policy")
            section.append({"id": "preset_calibration_policy", "component": "ChoicePicker", "label": "Calibración",
                            "variant": "mutuallyExclusive", "value": path("presetCalibrationPolicy"),
                            "options": [{"label": "Conservar la actual", "value": "current"},
                                        {"label": "Usar la del preset si coincide", "value": "auto"},
                                        {"label": "Traer la calibración guardada", "value": "saved"}]})
        children.append("apply_saved_preset")
        section.extend(button("apply_saved_preset", "Aplicar preset", "applySavedPreset", **target,
                              selection=path("presetSelection"),
                              policy=path("presetCalibrationPolicy") if person else ["auto"]))
        children.append("replace_saved_preset")
        section.extend(button("replace_saved_preset", "Actualizar preset con los ajustes actuales", "replaceSavedPreset",
                              **target, selection=path("presetSelection")))
    children.extend(["preset_copy_name", "save_preset_copy"])
    section.extend([
        {"id": "preset_copy_name", "component": "TextField", "label": "Nombre de la copia",
         "variant": "shortText", "value": path("presetCopyName")},
        *button("save_preset_copy", "Guardar copia de los ajustes aplicados", "savePresetCopy",
                **target, name=path("presetCopyName")),
    ])
    return data, section


def surface(state, surface_id: ControlSurface = SURFACE, *, tracked_sources=(), saved_videos=(), camera=None,
            capture=None, presets=(), inbox=None, video_preview=None, pose_target=None):
    if surface_id == "harmocap":
        return tracking_surface(state, tracked_sources, saved_videos, camera, capture, inbox, video_preview)
    controls = controls_state(state)
    body, audio = runtime_state(state)
    voices, voice_components = voice_controls(controls["voices"])
    shaper = state.get("shaper") or {}
    has_audio = shaper.get("telemetry_valid", False)
    data = {
        "sessionId": controls["session_id"],
        "preset": controls["preset_name"],
        "fundamental": f"Fundamental · {controls['fundamental_hz']:g} Hz",
        "master": controls["master"],
        "outputGain": controls["output_gain"],
        "fundamentalHz": controls["fundamental_hz"],
        "voices": voices,
        "revision": controls["revision"],
        "body": f"HarMoCAP · {body}",
        "audio": f"Shaper · {audio}",
        "shaperAcknowledgedRevision": shaper.get("acknowledged_revision", -1),
        "shaperAppliedRevision": shaper.get("applied_revision", -1) if has_audio else -1,
    }
    mix_controls = [
        {"id": "audio", "component": "Text", "text": path("audio")},
        {"id": "output_gain", "component": "Slider", "label": "Nivel de salida · Shaper",
         "min": 0, "max": 4, "steps": 400, "value": path("outputGain")},
        *button("apply_output", "Aplicar nivel de salida", gain=path("outputGain")),
        *voice_components,
    ]
    if surface_id == "shaper":
        for key in ("body", "master"):
            del data[key]
        return data, [
            {"id": "root", "component": "Column", "children": ["preset", "fundamental", "audio",
                 "output_gain", "apply_output", "voice_gains"]},
            {"id": "preset", "component": "Text", "text": path("preset")},
            {"id": "fundamental", "component": "Text", "text": path("fundamental")},
            *mix_controls,
        ]
    tracking = controls["camera_tracking"]
    people = tracking["person_ids"] if tracking else []
    person = tracking["person_id"] if tracking else None
    data["liveCalibration"] = ""
    if person in people:
        state_label = "calibrada" if tracking["calibrated"] else "sin calibrar"
        data["liveCalibration"] = f"Persona {people.index(person) + 1} · {state_label}"
    live_children = ["live_calibration"] if data["liveCalibration"] else []
    data["captureStatus"] = CAPTURE_LABELS.get(capture["status"], "") if capture else ""
    if data["captureStatus"]:
        live_children.append("recording_status")
    history = [
        component_id for component_id in ("undo", "redo")
        if controls[f"can_{component_id}"]
    ]
    components = [
        {"id": "root", "component": "Column",
         "children": ["preset", "fundamental", "master", "actions", "body", *live_children, "audio",
                      "output_gain", "apply_output", "voice_gains"]},
        {"id": "preset", "component": "Text", "text": path("preset")},
        {"id": "fundamental", "component": "Text", "text": path("fundamental")},
        {"id": "master", "component": "Slider", "label": "Volumen maestro",
         "min": 0, "max": 1, "steps": 100, "value": path("master")},
        {"id": "actions", "component": "Row", "children": ["apply_master", *history]},
        *button("apply_master", "Aplicar volumen", master=path("master")),
        *button("undo", "Deshacer"),
        *button("redo", "Rehacer"),
        {"id": "body", "component": "Text", "text": path("body")},
        *mix_controls,
    ]
    if "live_calibration" in live_children:
        components.append({"id": "live_calibration", "component": "Text", "text": path("liveCalibration")})
    if data["captureStatus"]:
        components.append({"id": "recording_status", "component": "Text", "text": path("captureStatus")})
    if controls["video"] is not None:
        data["video"], video_components = video_control(controls["video"])
        components[0]["children"].append("video_transport")
        components.extend(video_components)
    if tracking:
        data["sourceRevision"] = controls["source_revision"]
        tracking_data, tracking_components = live_tracking_controls(tracking)
        data.update(tracking_data)
        components[0]["children"].append("live_tracking")
        components.extend(tracking_components)
    performance, performance_section = performance_controls(controls)
    data.update(performance)
    components[0]["children"].append("performance_controls")
    components.extend(performance_section)
    timbre, timbre_section = voice_timbre_controls(controls["voices"])
    data["voiceTimbre"] = timbre
    components[0]["children"].extend(["voice_timbre_title", "voice_timbre_tabs"])
    components.extend(timbre_section)
    motion, motion_section = movement_controls(controls, (state.get("runtime") or {}).get("body_volume") or {}, pose_target)
    data.update(motion)
    components[0]["children"].extend(["movement_response_title", "movement_response_tabs"])
    components.extend(motion_section)
    data["algorithm"], models = algorithm_controls(controls["algorithm"])
    components[0]["children"].extend(["algorithm_title", "algorithm_tabs"])
    components.extend(models)
    route_data, route_nodes = voice_route_controls(state["preset"]["routes"], controls["voices"])
    data.update(route_data)
    components[0]["children"].extend(["voice_routes_title", "voice_route_tabs"])
    components.extend(route_nodes)
    preset_data, library = preset_controls(controls, presets)
    data.update(preset_data)
    components[0]["children"].append("preset_library")
    components.extend(library)
    return data, components


def update_messages(data, components, surface_id):
    return [
        {"version": "1.0", "updateDataModel": {"surfaceId": surface_id, "path": "/", "value": data}},
        {"version": "1.0", "updateComponents": {"surfaceId": surface_id, "components": components}},
    ]


def shaper_output_controls(output, state):
    audio = state.get("shaper") or {}
    if audio.get("audio_disabled"):
        mix = "Audio desactivado"
    elif not audio.get("telemetry_valid"):
        mix = "Confirmación de mezcla no disponible"
    elif audio.get("applied_to_current_frame") and audio.get("applied_revision") == state["session"]["desired_revision"]:
        mix = "Mezcla confirmada por Shaper"
    else:
        mix = "Esperando que Shaper confirme la mezcla"
    children = ["shaper_mix_confirmation", "shaper_device_status"]
    components = [{"id": "shaper_device_controls", "component": "Column", "children": children},
                  {"id": "shaper_mix_confirmation", "component": "Text", "text": mix},
                  {"id": "shaper_device_status", "component": "Text", "text": output["status"]}]
    if "engine" not in output:
        return {}, components
    if not output["editable"]:
        children.append("shaper_device_unavailable")
        components.append({"id": "shaper_device_unavailable", "component": "Text",
                           "text": "Pausá la fuente y detené la grabación para cambiar la salida."})
        return {}, components
    data = {"outputEngine":output["engine"], "outputRevision":output["revision"],
            "outputSourceRevision":output["source_revision"], "outputDevice":[output["device"]],
            "outputRate":str(output["rate"]), "outputBlockSize":[str(output["block_size"])]}
    children.extend(["shaper_device", "shaper_rate", "shaper_block_size", "apply_shaper_device"])
    components.extend([
        {"id": "shaper_device", "component": "ChoicePicker", "label": "Salida de Shaper",
         "variant": "mutuallyExclusive", "value": path("outputDevice"), "options": output["options"]},
        {"id": "shaper_rate", "component": "TextField", "label": "Frecuencia solicitada (Hz)",
         "variant": "number", "value": path("outputRate")},
        {"id": "shaper_block_size", "component": "ChoicePicker", "label": "Tamaño del búfer",
         "variant": "mutuallyExclusive", "value": path("outputBlockSize"),
         "options": [{"value":str(size),"label":f"{size} muestras"} for size in (128,256,512,1024,2048)]},
        *button("apply_shaper_device", "Aplicar salida y búfer de esta sesión", "setShaperOutput", revision=False,
                sessionId=path("sessionId"), sourceRevision=path("outputSourceRevision"),
                engine=path("outputEngine"), outputRevision=path("outputRevision"), device=path("outputDevice"),
                rate=path("outputRate"), blockSize=path("outputBlockSize")),
    ])
    return data, components


def voice_choice(values):
    voice = values[0]
    if voice not in {str(i) for i in range(1, 33)}:
        raise ValueError("Elegí una voz del preset.")
    return int(voice)


def domain_command(action: Action):
    context = action.context
    target = {"session_id": context.sessionId}
    pair = action.name, action.sourceComponentId
    if pair == ("setShaperOutput", "apply_shaper_device") and isinstance(context, ShaperOutputContext):
        rate = context.rate
        if isinstance(rate, str):
            if not rate.isascii() or not rate.isdecimal() or len(rate)>6:
                raise ValueError("Escribí una frecuencia entera en Hz.")
            rate = int(rate)
        return SetShaperOutput(**target, source_revision=context.sourceRevision, engine=context.engine,
                              output_revision=context.outputRevision, device=context.device[0], rate=rate,
                              block_size=int(context.blockSize[0]))
    if pair == ("markPerformance", "mark_performance") and isinstance(context, MarkPerformanceContext):
        return MarkPerformance(**target, target=context.target)
    if isinstance(context, CaptureBodyPoseContext) and pair == ("captureBodyPose", f"capture_body_pose_{context.posture}"):
        return CaptureBodyPose(**target, revision=context.revision, posture=context.posture, target=context.target)
    if isinstance(context, PerformanceContext) and pair == ("setPerformanceControl", "apply_" + context.control):
        return SetPerformanceControl(**target, revision=context.revision, control=context.control, value=context.value)
    if isinstance(context, PauseBehaviorContext) and pair == ("setPauseBehavior", "apply_pause_behavior"):
        return SetPauseBehavior(**target, revision=context.revision, behavior=context.behavior[0])
    if isinstance(context, AlgorithmContext) and pair == ("setAlgorithmSection", f"apply_algorithm_{context.section}"):
        return algorithm_command(context, target)
    if isinstance(context, VoiceRouteContext) and pair == (
        "setVoiceRoute", "enable_voice_route" if context.enabled else "disable_voice_route",
    ):
        return SetVoiceRoute(**target, revision=context.revision, route_id=context.route[0], enabled=context.enabled)
    if isinstance(context, CreateVoiceRouteContext) and pair == ("createVoiceRoute", "create_voice_route"):
        return CreateVoiceRoute(**target, revision=context.revision, voice=voice_choice(context.voice),
                                target=context.target[0], source=context.source[0])
    if isinstance(context, VoiceRouteEditContext):
        route = dict(**target, revision=context.revision, route_id=context.routeId)
        if isinstance(context, ReplaceVoiceRouteContext) and pair == ("replaceActiveVoiceRoute", "replace_active_voice_route"):
            return ReplaceActiveVoiceRoute(**route, replaced_id=context.replacedId)
        if type(context) is VoiceRouteEditContext and pair == ("removeVoiceRoute", "remove_voice_route"):
            return RemoveVoiceRoute(**route)
        if isinstance(context, EditRouteSettingsContext) and pair == ("editVoiceRoute", "apply_voice_route"):
            settings = {key: getattr(context, key) for key in ("clamp_min", "clamp_max", "smoothing_s")}
            return EditVoiceRoute(**route, settings=VoiceRouteSettings(
                voice=voice_choice(context.voice), target=context.parameter[0], mix=context.mix[0],
                missing=context.missing[0], **settings))
        if isinstance(context, RouteTermEditContext) and pair == ("editVoiceRouteTerm", "apply_voice_route_term"):
            term = context.model_dump(include={"weight", "offset", "exponent", "deadband", "absolute"})
            return EditVoiceRouteTerm(**route, index=context.index, term=VoiceRouteTerm(source=context.source[0], **term))
        if isinstance(context, RouteTermAppendContext) and pair == ("appendVoiceRouteTerm", "append_voice_route_term"):
            return AppendVoiceRouteTerm(**route, source=context.source[0])
        if type(context) is RouteTermTargetContext and pair == ("removeVoiceRouteTerm", "remove_voice_route_term"):
            return RemoveVoiceRouteTerm(**route, index=context.index)
    if isinstance(context, MovementResponseContext) and pair == ("setMovementResponse", "apply_movement_response"):
        return SetMovementResponse(**target, revision=context.revision, settings=context.settings)
    if isinstance(context, ZoneResponseContext) and pair == ("setZoneResponse", f"apply_movement_zone_{context.zone}"):
        return SetZoneResponse(**target, revision=context.revision, zone=context.zone, settings=context.settings)
    if isinstance(context, BodyVolumeContext) and pair == ("setBodyVolume", "apply_body_volume"):
        settings = BodyVolumeSettings.model_validate(context.model_dump(exclude={"sessionId", "revision", "mode"})
                                                    | {"mode": context.mode[0]})
        return SetBodyVolume(**target, revision=context.revision, settings=settings)
    if isinstance(context, VoiceTimbreContext) and pair == ("setVoiceTimbre", f"apply_voice_timbre_{context.voice}"):
        ratio = context.ratio
        if isinstance(ratio, str):
            try:
                ratio = float(ratio.replace(",", "."))
            except ValueError as exc:
                raise ValueError("Ingresá una relación armónica numérica.") from exc
        return SetVoiceTimbre(**target, revision=context.revision, voice=context.voice, ratio=ratio,
                              detune=context.detune, phase_deg=context.phase_deg, pan=context.pan, shape=context.shape)
    if isinstance(context, MacroContext) and pair == ("applyMacro", "apply_macro_" + context.macroId):
        return ApplyMacro(**target, revision=context.revision, macro_id=context.macroId, value=context.value)
    if isinstance(context, PresetContext):
        target.update(revision=context.revision, source_revision=None if context.sourceRevision == -1 else context.sourceRevision,
                      person_id=context.personId or None, calibration_id=context.calibrationId or None)
        if isinstance(context, SelectedPresetContext):
            preset_id, separator, version = context.selection[0].partition(":")
            if not separator:
                raise ValueError("Elegí un preset guardado.")
            selected = {"preset_id": preset_id, "preset_version": version}
            if pair == ("applySavedPreset", "apply_saved_preset") and isinstance(context, ApplyPresetContext):
                return ApplySavedPreset(**target, **selected, calibration_policy=context.policy[0])
            if pair == ("replaceSavedPreset", "replace_saved_preset") and type(context) is SelectedPresetContext:
                return ReplaceSavedPreset(**target, **selected)
        if pair == ("savePresetCopy", "save_preset_copy") and isinstance(context, CopyPresetContext):
            return SavePresetCopy(**target, name=context.name)
        raise ValueError("El control no corresponde a la biblioteca de presets.")
    if pair == ("prepareTakePreview", "prepare_preview") and isinstance(context, PrepareTakeContext):
        profile = next(iter(context.exportProfile), "default")
        take_id, _, recovery_revision = context.selectedTake[0].partition(":")
        return PrepareTakePreview(**target, take_id=take_id, recovery_revision=recovery_revision or None,
                                  previous_export_id=context.previousExportId or None,
                                  profile_edition=None if profile == "default" else profile)
    if pair == ("cancelTakeExport", "cancel_export") and type(context) is CancelExportContext:
        return CancelTakeExport(**target, export_id=context.exportId)
    if pair == ("selectPreparedTake", "select_prepared_take") and isinstance(context, SelectPreparedTakeContext):
        export_id, edition = context.historyChoice[0].split(":", 1)
        return SelectPreparedTake(**target, export_id=export_id, edition=edition,
                                  previous_export_id=context.previousExportId or None)
    if pair == ("saveTakeProfile", "save_take_profile") and isinstance(context, SaveTakeProfileContext):
        return SaveTakeProfile(**target, export_id=context.exportId, edition=context.edition, name=context.name)
    if pair == ("copyTakeExport", "copy_take") and isinstance(context, CopyExportContext):
        return CopyTakeExport(**target, export_id=context.exportId, destination_id=context.destination[0], format=context.format[0])
    if isinstance(context, VerifyCopyContext) and pair == ("verifyTakeCopy", f"verify_copy_{context.deliveryId}"):
        return VerifyTakeCopy(**target, export_id=context.exportId, delivery_id=context.deliveryId)
    if isinstance(context, StopCaptureContext):
        if (action.name, action.sourceComponentId) != ("stopCapture", "stop_capture"):
            raise ValueError("El control no corresponde a esta grabación.")
        return StopCapture(**target, capture_id=context.captureId)
    if isinstance(context, RecoverTakeContext) and pair == ("recoverTake", f"recover_take_{context.takeId}"):
        return RecoverTake(**target, take_id=context.takeId, recovery_revision=context.recoveryRevision)
    if isinstance(context, TrackedSourceContext):
        if (action.name, action.sourceComponentId) != ("selectTrackedSource", "apply_source"):
            raise ValueError("El control no corresponde a la fuente de video.")
        return SelectTrackedSource(**target, source_revision=context.sourceRevision, job_id=context.selectedJob[0])
    if pair == ("cancelInboxVideo", "cancel_inbox_video") and isinstance(context, CancelInboxContext):
        return CancelInboxVideo(**target, job_id=context.inboxJobId)
    if isinstance(context, SourceContext):
        target["source_revision"] = context.sourceRevision
        if pair == ("prepareInboxVideo", "prepare_inbox_video") and isinstance(context, InboxVideoContext):
            return PrepareInboxVideo(**target, media_id=context.inboxVideo[0],
                                     previous_job_id=context.previousJobId or None)
        if pair == ("openSavedVideo", "open_saved_video") and isinstance(context, SavedVideoContext):
            return OpenSavedVideo(**target, media_id=context.media[0])
        if pair == ("startCapture", "start_capture") and isinstance(context, StartCaptureContext):
            limit = context.duration[0]
            selection = {"max_seconds": int(limit)} if limit.isdecimal() else {"profile_edition": limit}
            return StartCapture(**target, previous_capture_id=context.previousCaptureId or None,
                                record_camera=context.recordCamera, **selection)
        if isinstance(context, CameraTrackingContext):
            target["stream_id"] = context.streamId
            if pair == ("selectCameraPerson", "apply_live_person") and isinstance(context, SelectCameraContext):
                return SelectCameraPerson(**target, person_id=context.person[0], previous_person_id=context.previousPersonId or None)
            if pair == ("calibrateCameraPerson", "calibrate_live") and isinstance(context, CalibrateCameraContext):
                return CalibrateCameraPerson(**target, person_id=context.personId,
                                             previous_calibration_id=context.previousCalibrationId or None)
        if (action.name, action.sourceComponentId) == ("startHostCamera", "start_camera") and isinstance(context, StartCameraContext):
            return StartHostCamera(**target, device_id=context.device[0], rotation=int(context.rotation[0]))
        if pair == ("startIndexedCamera", "start_indexed_camera") and isinstance(context, StartIndexedCameraContext):
            return StartIndexedCamera(**target, index=context.index, rotation=int(context.rotation[0]))
        if (action.name, action.sourceComponentId) == ("stopHostCamera", "stop_camera") and type(context) is SourceContext:
            return StopHostCamera(**target)
        raise ValueError("El control no corresponde a la cámara.")
    if isinstance(context, VideoSessionContext):
        target.update(job_id=context.jobId, generation=context.generation, epoch=context.epoch)
        if (action.name, action.sourceComponentId) == ("setVideoPlaying", "toggle_video") and isinstance(context, VideoContext):
            return SetVideoPlaying(**target, playing=context.playing)
        if (action.name, action.sourceComponentId) == ("seekVideo", "apply_seek") and isinstance(context, SeekContext):
            return SeekVideo(**target, position_s=context.positionS)
        if (action.name, action.sourceComponentId) == ("selectVideoPerson", "apply_person") and isinstance(context, PersonContext):
            return SelectVideoPerson(**target, person_id=context.person[0], previous_person_id=context.previousPersonId or None)
        if (action.name, action.sourceComponentId) == ("calibrateVideo", "calibrate_video") and isinstance(context, CalibrationContext):
            return CalibrateVideo(**target, person_id=context.personId, previous_calibration_id=context.previousCalibrationId or None)
        raise ValueError("El control no corresponde al video.")

    if not isinstance(context, ActionContext):
        raise ValueError("Falta la revisión del preset.")
    target["revision"] = context.revision
    values = {field for field in ("master", "voice", "gain", "control", "enabled") if getattr(context, field) is not None}
    if action.name == "setVoiceGain":
        if values != {"voice", "gain"} or action.sourceComponentId != f"apply_gain_{context.voice}":
            raise ValueError("El control no corresponde a la voz.")
        return SetVoiceGain(**target, voice=context.voice, gain=context.gain)
    if action.name == "setVoiceSwitch":
        if values != {"voice", "control", "enabled"} or action.sourceComponentId != f"{context.control}_{context.voice}":
            raise ValueError("El control no corresponde a la voz.")
        return SetVoiceSwitch(**target, voice=context.voice, control=context.control, enabled=context.enabled)
    if OPERATIONS.get(action.sourceComponentId) != action.name:
        raise ValueError("La acción no corresponde al control.")
    if action.name == "setMaster":
        if values != {"master"}:
            raise ValueError("Falta el volumen maestro.")
        return SetMaster(**target, master=context.master)
    if action.name == "setOutputGain":
        if values != {"gain"}:
            raise ValueError("Falta el nivel de salida.")
        return SetOutputGain(**target, gain=context.gain)
    if values:
        raise ValueError("El historial no recibe valores de control.")
    return History(**target, action=action.name)


def face_surface(tuning):
    data = {"sessionId": tuning["session_id"], "revision": tuning["revision"],
            "fundamentalHz": tuning["fundamental_hz"], "draftHz": tuning["fundamental_hz"]}
    components = [
        {"id": "root", "component": "Column", "children": ["tuning", "apply_tuning", "reset_tuning"]},
        {"id": "tuning", "component": "Slider", "label": "Fundamental del rostro (Hz)",
         "min": FACE_HOME_HZ, "max": FACE_MAX_HZ, "steps": round((FACE_MAX_HZ-FACE_HOME_HZ)*10),
         "value": path("draftHz")},
        *button("apply_tuning", "Aplicar afinación", "setFaceFundamental", fundamentalHz=path("draftHz")),
        *button("reset_tuning", "Volver a 40,4 Hz", "setFaceFundamental", fundamentalHz=FACE_HOME_HZ),
    ]
    return data, components


def spatializer_surface(state):
    data = {"status": "Estado del motor confirmado" if state["confirmed"] else "Motor sin confirmar"}
    children = ["engine_status"]
    components = [{"id": "engine_status", "component": "Text", "text": path("status")}]
    values = state["controls"]
    if state["confirmed"]:
        master, mix = values["master"], values["mix"]
        data.update(master=master, mix=mix, masterLabel=f"Volumen maestro · {master:.0%}",
                    mixLabel=f"Mezcla espacial · {mix:.0%}")
        children.extend(["master_label", "mix_label"])
        components.extend([
            {"id": "master_label", "component": "Text", "text": path("masterLabel")},
            {"id": "mix_label", "component": "Text", "text": path("mixLabel")},
        ])
    if recording := state.get("recording"):
        data["recordingStatus"] = {
            "idle": "Sin grabación activa",
            "pending": "Esperando confirmación de la grabación",
            "recording": "Grabando la salida de Spatializer",
            "paused": "Grabación en pausa",
            "unavailable": "El grabador no está disponible",
            "unknown": "Grabación sin confirmar",
        }[recording]
        children.append("spatializer_recording")
        components.append({"id": "spatializer_recording", "component": "Text",
                           "text": path("recordingStatus")})
    recorder = state.get("managedRecorder")
    if state["writable"] and recorder is not None:
        data["recorder"] = {**recorder, "stream": state["stream"]}
        status = recorder["status"]
        if status == "idle":
            operation, label = "start", "Grabar salida estéreo (hasta 60 s)"
        elif status in ("recording", "paused") and recorder["take"]:
            operation, label = "stop", "Detener y cerrar la toma"
        else:
            operation = None
        if operation is not None:
            ident = f"{operation}_spatial_record"
            children.append(ident)
            components.extend(button(ident, label, "controlSpatializerRecord", revision=False,
                                     operation=operation, stream=path("recorder/stream"),
                                     revisionNumber=path("recorder/revision"), take=path("recorder/take")))
    routing = state.get("routing")
    if routing is not None:
        connection = {"connected": "Conectada", "partial": "Conexión parcial", "disconnected": "Sin conexión"}
        microphone = {**connection, "connected": "Directo a la salida, sin filtros",
                      "not_selected": "Sin seleccionar", "also_engine_input": "También entra al motor de filtros"}
        status = {
            "checking": "Consultando conexiones de audio…",
            "profile": "Revisá la selección de entrada, salidas y micrófono.",
            "unavailable": "No se pudieron consultar las conexiones de audio.",
        }
        if routing["status"] == "observed":
            labels = {
                "input": f"Entrada elegida · {connection[routing['input']]}",
                "output": f"Salidas elegidas · {connection[routing['output']]}",
                "microphone": f"Micrófono · {microphone[routing['microphone']]}",
            }
        else:
            labels = {"status": status[routing["status"]]}
        data["routing"] = labels
        audio_children = [f"audio_routing_{key}" for key in labels]
        components.extend({"id": f"audio_routing_{key}", "component": "Text", "text": path(f"routing/{key}")}
                          for key in labels)
        components.append({"id": "audio_routing", "component": "Column", "children": audio_children})
        children.append("audio_routing")
    nature = state["nature"]
    if nature is not None:
        data["natureLabel"] = "Capa natural activa" if nature["active"] else "Capa natural detenida"
        children.append("nature_status")
        components.append({"id": "nature_status", "component": "Text", "text": path("natureLabel")})
    if state["writable"]:
        data["stream"] = state["stream"]
        data["controls"] = {}
        groups = {"gains": [], "position": [], "filters": [], "solo": [], "sample": [], "presets": []}
        if SPATIALIZER_MIX_CONTROLS.keys() <= values.keys():
            data["mixRevision"] = state["mixRevision"]
            groups["presets"].append("reset_spatial_mix")
            components.extend(button("reset_spatial_mix", "Restaurar mezcla inicial", "resetSpatializerMix",
                                     revision=False, stream=path("stream"), mixRevision=path("mixRevision")))
        presets = state.get("presets")
        if presets is not None:
            data.update(mixRevision=state["mixRevision"], presetChoice=[], presetName="")
            binding = {"stream": path("stream"), "mixRevision": path("mixRevision")}
            if presets:
                groups["presets"].extend(["preset_choice", "apply_spatial_preset"])
                components.extend([
                    {"id": "preset_choice", "component": "ChoicePicker", "label": "Preset",
                     "variant": "mutuallyExclusive", "value": path("presetChoice"), "options": presets},
                    *button("apply_spatial_preset", "Aplicar preset", "setSpatializerPreset", revision=False,
                            operation="apply", selection=path("presetChoice"), **binding),
                ])
            groups["presets"].extend(["preset_name", "save_spatial_preset"])
            components.extend([
                {"id": "preset_name", "component": "TextField", "label": "Nombre de la copia",
                 "variant": "shortText", "value": path("presetName")},
                *button("save_spatial_preset", "Guardar copia de esta mezcla", "setSpatializerPreset", revision=False,
                         operation="save", name=path("presetName"), **binding),
            ])
        if nature is not None:
            data["natureRevision"] = nature["revision"]
            if nature["choices"]:
                data["sample"] = [nature["selected"]] if nature["selected"] else []
                groups["sample"].extend(["nature_sample", "apply_nature_sample"])
                components.extend([
                    {"id": "nature_sample", "component": "ChoicePicker", "label": "Muestra natural",
                     "variant": "mutuallyExclusive", "value": path("sample"),
                     "options": [{"label": item["label"], "value": item["id"]} for item in nature["choices"]]},
                    *button("apply_nature_sample", "Cargar muestra", "setSpatializerNature", revision=False,
                            stream=path("stream"), expected=path("natureRevision"), sample=path("sample")),
                ])
            if nature["active"]:
                groups["sample"].append("stop_nature_sample")
                components.extend(button("stop_nature_sample", "Detener muestra", "setSpatializerNature", revision=False,
                                         stream=path("stream"), expected=path("natureRevision"), sample=[]))
        for control, value in values.items():
            _, low, high = SPATIALIZER_CONTROLS[control]
            if not low-1e-6 <= value <= high+1e-6:
                continue
            kind = control.rstrip("0123456789")
            band = control[len(kind):]
            if kind == "solo":
                component_id = f"apply_{control}"
                groups["solo"].append(component_id)
                data["controls"][control] = {
                    "observed": value,
                    "target": 1 - value,
                    "label": f"{'Quitar solo' if value else 'Solo'} · banda {band}",
                }
                components.extend(button(
                    component_id, path(f"controls/{control}/label"), "setSpatializerControl",
                    revision=False, control=control, stream=path("stream"),
                    expected=path(f"controls/{control}/observed"),
                    target=path(f"controls/{control}/target"),
                ))
                continue
            label, group, divisions = {
                "master": ("Volumen del espacializador", None, 100),
                "mix": ("Mezcla espacial", None, 100),
                "nature": ("Nivel de la capa natural", "sample", 100),
                "gain": (f"Ganancia · banda {band}", "gains", 20),
                "az": (f"Azimut · banda {band} (°)", "position", 1),
                "dist": (f"Distancia · banda {band}", "position", 10),
                "q": (f"Ancho de banda · banda {band}", "filters", 1000),
            }[kind]
            data["controls"][control] = {"observed": value, "desired": min(high, max(low, value))}
            component_id = f"adjust_{control}"
            (groups[group] if group else children).append(component_id)
            components.extend([
                {"id": component_id, "component": "Column", "children": [control, f"apply_{control}"]},
                {"id": control, "component": "Slider", "label": label, "min": low, "max": high,
                 "steps": round((high-low)*divisions), "value": path(f"controls/{control}/desired")},
                *button(f"apply_{control}", f"Aplicar · {label}", "setSpatializerControl", revision=False,
                        control=control, stream=path("stream"),
                        expected=path(f"controls/{control}/observed"), target=path(f"controls/{control}/desired")),
            ])
        tabs = []
        for group, title in (("gains", "Ganancias"), ("position", "Posición"),
                             ("filters", "Filtros"), ("solo", "Solo"), ("sample", "Capa natural"), ("presets", "Presets")):
            if groups[group]:
                tabs.append({"title": title, "child": group})
                components.append({"id": group, "component": "Column", "children": groups[group]})
        if tabs:
            children.append("bands")
            components.append({"id": "bands", "component": "Tabs", "tabs": tabs})
    if takes := state.get("takes"):
        data["takes"] = {take["id"]: take for take in takes}
        children.extend(["spatializer_takes_title", "spatializer_takes"])
        components.append({"id": "spatializer_takes_title", "component": "Text", "text": "Tomas guardadas"})
        tab_nodes, entries = [], []
        for take in takes:
            take_id = take["id"]
            tab = f"spatializer_take_{take_id}"
            trigger = f"download_{take_id}"
            tab_nodes.append({"title": take["label"], "child": tab})
            entries.append({"id": tab, "component": "Column", "children": [trigger]})
            entries.extend(button(trigger, f"Descargar WAV · {take['duration']:g} s", "downloadSpatializerTake",
                                  revision=False, take=take_id, edition=path(f"takes/{take_id}/edition")))
        components.extend([{"id": "spatializer_takes", "component": "Tabs", "tabs": tab_nodes}, *entries])
    components.insert(0, {"id": "root", "component": "Column", "children": children})
    return data, components


def spatializer_router(spatializer: BeaconStateReader | None, local_request, spatializer_write=False, *,
                       nature_samples=None, presets=None, routing=None, recording_dir=None):
    endpoints = APIRouter()
    native = APIRouter()

    takes = SpatializerTakes(recording_dir) if recording_dir is not None else None

    def catalog_scope(dump):
        recorder = (dump or {}).get("managedRecorder")
        if recorder is None or recorder["status"] == "unavailable":
            return None
        if recorder["status"] == "idle":
            return ""
        return recorder["take"] or None

    @endpoints.get("/spatializer/takes/{take}/{edition}")
    def spatializer_download(take: str, edition: str):
        scope = catalog_scope(spatializer.read() if spatializer else None)
        if (takes is None or scope is None or scope == take
                or not re.fullmatch(r"[0-9a-f]{32}", take)
                or not re.fullmatch(r"[0-9a-f]{64}", edition)):
            raise HTTPException(404, "La toma ya no está disponible.")
        try:
            source, details = takes.open(take, edition)
        except (OSError, RuntimeError, ValueError):
            raise HTTPException(404, "La toma ya no está disponible.") from None
        def chunks():
            with source:
                remaining = details["size"]
                while remaining:
                    payload = source.read(min(remaining, 128 * 1024))
                    if not payload:
                        break
                    remaining -= len(payload)
                    yield payload

        return StreamingResponse(chunks(), media_type="audio/wav", headers={"Content-Length": str(details["size"]),
                                          "Content-Disposition": f'attachment; filename="Spatializer-{take[:8]}.wav"',
                                          "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
                                 background=BackgroundTask(source.close))

    def controls(dump, *, refresh_routing=False):
        projected = spatializer_controls(dump, writable=spatializer_write,
                                         samples=nature_samples.entries() if nature_samples is not None else None)
        if projected["writable"] and presets is not None:
            projected["presets"] = presets.choices()
        if routing is not None:
            projected["routing"] = routing.read() if refresh_routing else routing.current()
        if spatializer is not None and spatializer.observe_recorder:
            projected.setdefault("recording", "unknown")
        if recording_dir is None:
            projected.pop("managedRecorder", None)
        if takes is not None and (scope := catalog_scope(dump)) is not None:
            projected["takes"] = takes.entries(excluded=scope)
        return projected

    def spatializer_state():
        return controls(spatializer.read() if spatializer else None, refresh_routing=True)

    def change_spatializer(command: SpatializerChange):
        if not spatializer_write or spatializer is None:
            raise HTTPException(403, "Este laboratorio accede a Spatializer en modo lectura.")
        if command.control not in SPATIALIZER_CONTROLS:
            raise ValueError("El control no pertenece al espacializador.")
        try:
            dump = spatializer.change(command.control, stream=command.stream, expected=command.expected,
                                      target=command.target)
        except BeaconStateChanged as exc:
            raise HTTPException(409, "Ese control cambió en otra interfaz.") from exc
        except OSError as exc:
            raise HTTPException(503, "Spatializer no confirmó el cambio.") from exc
        return controls(dump)

    @native.get("/api/lab/spatializer/controls")
    def read_spatializer_domain():
        return JSONResponse(spatializer_state(), headers={"Cache-Control": "no-store"})

    @native.post("/api/lab/spatializer/controls")
    def write_spatializer_domain(command: SpatializerChange):
        return change_spatializer(command)

    @native.post("/api/lab/spatializer/nature")
    def write_nature(command: SpatializerNature):
        if not spatializer_write or spatializer is None:
            raise HTTPException(403, "Este laboratorio accede a Spatializer en modo lectura.")
        selected = None
        if command.sample:
            samples = nature_samples.entries() if nature_samples is not None else {}
            selected = samples.get(command.sample[0])
            if selected is None:
                raise HTTPException(409, "La muestra ya no está disponible.")
        try:
            dump = spatializer.select_nature(stream=command.stream, expected=command.expected, sample=selected)
        except BeaconStateChanged as exc:
            raise HTTPException(409, "La capa natural cambió en otra interfaz.") from exc
        except OSError as exc:
            raise HTTPException(503, "Spatializer no confirmó el cambio de muestra.") from exc
        return controls(dump)

    @native.post("/api/lab/spatializer/recording")
    def record_spatializer(command: SpatializerRecording):
        if not spatializer_write or spatializer is None or recording_dir is None:
            raise HTTPException(403, "Esta estación no tiene habilitado el grabador de Spatializer.")
        try:
            return controls(spatializer.control_recording(
                stream=command.stream, revision=command.revisionNumber, operation=command.operation,
                take=command.take, directory=recording_dir))
        except BeaconStateChanged as exc:
            raise HTTPException(409, "Cambió el grabador. Revisá su estado antes de continuar.") from exc
        except OSError as exc:
            raise HTTPException(503, "El motor no confirmó la grabación o el cierre de la toma.") from exc

    @native.post("/api/lab/spatializer/reset")
    def reset_spatializer(command: SpatializerMixRevision):
        if not spatializer_write or spatializer is None:
            raise HTTPException(403, "Este laboratorio accede a Spatializer en modo lectura.")
        try:
            return controls(spatializer.reset_mix(command.stream, command.mixRevision))
        except BeaconStateChanged as exc:
            raise HTTPException(409, "Cambió la mezcla. Revisala antes de restaurarla.") from exc
        except OSError as exc:
            raise HTTPException(503, "Spatializer no confirmó la mezcla inicial.") from exc

    @native.post("/api/lab/spatializer/presets")
    def operate_spatializer_preset(command: SpatializerPreset):
        if not spatializer_write or spatializer is None or presets is None:
            raise HTTPException(403, "La biblioteca de presets no está disponible en esta estación.")
        try:
            if command.operation == "apply":
                if not command.selection or command.name:
                    raise ValueError("Elegí el preset que querés aplicar.")
                targets = presets.load(command.selection[0])
                dump = spatializer.confirmed_mix(command.stream, command.mixRevision, targets)
            else:
                if not command.name or command.selection:
                    raise ValueError("Elegí un nombre para la copia.")
                dump = spatializer.confirmed_mix(command.stream, command.mixRevision)
                presets.save(command.name, dump)
        except BeaconStateChanged as exc:
            message = ("El preset, la mezcla o su versión cambió. Consultá el estado y volvé a elegir."
                       if command.operation == "apply" else "Cambió la mezcla o ya existe un preset con ese nombre.")
            raise HTTPException(409, message) from exc
        except OSError as exc:
            raise HTTPException(503, "No se pudo confirmar la operación del preset.") from exc
        return controls(dump)

    def read_spatializer_surface():
        return spatializer_surface(spatializer_state())

    @endpoints.post("/spatializer/actions")
    def write_spatializer(envelope: SpatializerEnvelope):
        action = envelope.action
        command = action.context
        if action.name == "controlSpatializerRecord" and isinstance(command, SpatializerRecording):
            if action.sourceComponentId == f"{command.operation}_spatial_record":
                return initial_message("spatializer", *spatializer_surface(record_spatializer(command)))
        if action.name == "resetSpatializerMix" and type(command) is SpatializerMixRevision:
            if action.sourceComponentId == "reset_spatial_mix":
                return initial_message("spatializer", *spatializer_surface(reset_spatializer(command)))
        elif action.name == "setSpatializerNature" and isinstance(command, SpatializerNature):
            if action.sourceComponentId == ("apply_nature_sample" if command.sample else "stop_nature_sample"):
                return initial_message("spatializer", *spatializer_surface(write_nature(command)))
        elif action.name == "setSpatializerPreset" and isinstance(command, SpatializerPreset):
            if action.sourceComponentId == f"{command.operation}_spatial_preset":
                return initial_message("spatializer", *spatializer_surface(operate_spatializer_preset(command)))
        elif action.name == "setSpatializerControl" and isinstance(command, SpatializerChange):
            if action.sourceComponentId == f"apply_{command.control}":
                return initial_message("spatializer", *spatializer_surface(change_spatializer(command)))
        raise ValueError("El control no pertenece al espacializador.")

    @endpoints.get("/spatializer")
    def read_spatializer():
        return JSONResponse([initial_message("spatializer", *read_spatializer_surface())],
                            headers={"Cache-Control": "no-store"})

    @endpoints.websocket("/spatializer/live")
    async def spatializer_live(websocket: WebSocket):
        await project(websocket, local_request, "spatializer", read_spatializer_surface, 1)

    @endpoints.get("/spatializer/events")
    async def spatializer_events():
        return event_stream("spatializer", read_spatializer_surface, 1)

    native.include_router(endpoints, prefix="/api/a2ui")
    return native


def router(store: SessionStore, snapshot, spatializer: BeaconStateReader | None, local_request,
           runtime=None, spatializer_write=False, *, host_camera=None, capture=None, exports=None, perception=None,
           recording_storage=None, shaper_output=None):
    endpoints = APIRouter()
    native = APIRouter()

    def mount_controls(surface_id: ControlSurface):
        def current(voice_route=None):
            if surface_id == "weaver" and voice_route is not None:
                return voice_route_editor(store.snapshot(), voice_route)
            state = snapshot()
            choices = ()
            saved = ()
            camera = None
            recording = None
            inbox = None
            video_preview = None
            if surface_id == "harmocap" and runtime is not None:
                source = state["source"]
                if perception is not None:
                    inbox = runtime.library.inbox_state()
                job = source.get("job") or {}
                choices = runtime.library.tracked_choices(job.get("id"))
                if source.get("kind") == "video" and job.get("status") == "ready":
                    video_preview = runtime.video_preview(job["id"], job["generation"])
                if source.get("kind") != "camera":
                    saved = runtime.library.saved_choices()
                if host_camera is not None:
                    camera = host_camera.projection(source)
            if capture is not None and surface_id in {"weaver", "harmocap"}:
                recording = capture.projection(state)
                if surface_id == "harmocap":
                    if exports is not None:
                        recording["takes"] = capture.recent_takes()
                        recording["export"] = exports.projection(take["id"] for take in recording["takes"])
                        recording["prepared_media"] = exports.prepared_media(recording["export"]["id"]) if recording["export"]["id"] else None
                        if recording["export"]["profile_edition"] and capture.take_settings(recording["export"]["take_id"]):
                            recording["profile_edition"] = recording["export"]["profile_edition"]
                        if recording_storage is not None and recording["export"]["status"] in {"complete", "mkv_ready"}:
                            recording["copies"] = recording_storage.projection(recording["export"]["id"])
                    if recording["availability"] in {"camera", "video"} or any(
                        take["can_export"] or (take.get("recovery") or {}).get("can_export")
                        for take in recording.get("takes", ())
                    ):
                        recording["profiles"] = store.capture_profile_choices()
            presets = store.preset_choices() if surface_id == "weaver" else ()
            pose_target = runtime.body_pose_target() if runtime is not None and surface_id == "weaver" else None
            data, components = surface(state, surface_id, tracked_sources=choices, saved_videos=saved,
                                      camera=camera, capture=recording, presets=presets, inbox=inbox,
                                      video_preview=video_preview, pose_target=pose_target)
            if runtime is not None and surface_id in {"weaver", "harmocap"}:
                mark_data, mark_components = experience_mark_controls(store.experience_mark_count(),
                                                                      runtime.experience_mark_target())
                data.update(mark_data)
                components[0]["children"].append("experience_marks")
                components.extend(mark_components)
            if shaper_output is not None and surface_id == "shaper":
                output_data, output_components = shaper_output_controls(shaper_output.projection(state), state)
                data.update(output_data)
                components[0]["children"].append("shaper_device_controls")
                components.extend(output_components)
            return data, components

        @endpoints.get(f"/{surface_id}")
        def read_surface(voice_route: VoiceRouteView = None):
            return JSONResponse([initial_message(surface_id, *current(voice_route))],
                                headers={"Cache-Control": "no-store"})

        @endpoints.websocket(f"/{surface_id}/live")
        async def live(websocket: WebSocket, voice_route: VoiceRouteView = None):
            await project(websocket, local_request, surface_id, lambda: current(voice_route), .1)

        @endpoints.get(f"/{surface_id}/events")
        async def events(voice_route: VoiceRouteView = None):
            return event_stream(surface_id, lambda: current(voice_route), .1)

        @endpoints.post(f"/{surface_id}/actions")
        def perform_action(envelope: ActionEnvelope):
            action = envelope.action
            allowed = {"shaper": SHAPER_ACTIONS, "harmocap": HARMOCAP_ACTIONS}.get(surface_id)
            if (action.surfaceId != surface_id or (allowed is not None and action.name not in allowed)
                    or (action.name == "setShaperOutput" and surface_id != "shaper")
                    or (action.name in TRACKING_ACTIONS and surface_id != "harmocap")):
                raise HTTPException(422, "El control no pertenece a este instrumento.")
            try:
                apply_control(store, domain_command(action), runtime, host_camera=host_camera, capture=capture,
                              exports=exports, perception=perception, recording_storage=recording_storage,
                              shaper_output=shaper_output)
            except RevisionConflict:
                return JSONResponse({
                    "message": "El laboratorio cambió en otra interfaz. Revisá el estado y volvé a intentarlo.",
                    "messages": update_messages(*current(), surface_id),
                }, status_code=409)
            return update_messages(*current(), surface_id)

    @endpoints.get("/harmocap/preview/{session_id}/{job_id}/{generation}")
    def preview_harmocap(session_id: str, job_id: str, generation: str):
        if store.state.session_id != session_id:
            raise HTTPException(404, "La vista previa ya no está disponible.")
        file = runtime.preview_file(job_id, generation) if runtime is not None else None
        if file is None:
            prepared = prepared_artifact(job_id, generation, "mp4")
            if prepared is not None and 0 < prepared[1].st_size <= INBOX_FILE_LIMIT:
                file = (*prepared, "video/mp4")
        if file is None:
            raise HTTPException(404, "La vista previa ya no está disponible.")
        path, info, mime = file
        return FileResponse(path, stat_result=info, media_type=mime, headers={
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        })

    def prepared_artifact(export_id, generation, format):
        if exports is None:
            return None
        with exports.lock:
            media = exports.prepared_media(export_id)
            if not media or media.get(format) != generation:
                return None
            try:
                file = exports.artifact(export_id, "preview.mp4" if format == "mp4" else "capture.mkv")
                return file, file.stat()
            except (OSError, ValueError):
                return None

    @endpoints.get("/harmocap/take/{session_id}/{export_id}/{generation}/{format}")
    def download_take(session_id: str, export_id: str, generation: str, format: Literal["mp4", "mkv"]):
        prepared = prepared_artifact(export_id, generation, format) if store.state.session_id == session_id else None
        if prepared is None:
            raise HTTPException(404, "La toma preparada ya no está disponible.")
        file, info = prepared
        return FileResponse(file, stat_result=info, filename=f"HarmoCap-{export_id[:8]}.{format}", headers={
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        })

    for surface_id in ("weaver", "shaper", "harmocap"):
        mount_controls(surface_id)

    @endpoints.get("/weaver/preset-file/{preset_id}/{version}")
    def export_weaver_preset(preset_id: Identifier, version: str):
        try:
            preset = store.load(preset_id, expected_version=version)
        except RevisionConflict:
            raise HTTPException(409, "Cambió el preset guardado. Volvé a elegirlo antes de descargarlo.")
        return JSONResponse(preset.model_dump(mode="json"), headers={
            "Content-Disposition": f'attachment; filename="Weaver-{preset.id}.json"',
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        })

    @endpoints.post("/weaver/preset-file", status_code=201)
    async def import_weaver_preset(request: Request, session_id: str):
        if request.headers.get("content-type") != "application/json":
            raise HTTPException(415, "Elegí un archivo JSON de Weaver.")
        payload = bytearray()
        async for chunk in request.stream():
            if len(payload) + len(chunk) > PRESET_FILE_LIMIT:
                raise HTTPException(413, "El archivo del preset supera los 256 KiB.")
            payload.extend(chunk)
        if store.state.session_id != session_id:
            raise HTTPException(409, "Cambió la sesión. Volvé a elegir el archivo.")
        try:
            preset = Preset.model_validate_json(payload)
        except ValidationError:
            raise HTTPException(422, "El archivo no contiene un preset válido de Weaver.")
        imported = store.import_preset_copy(preset)
        return {"name": imported["name"]}

    @endpoints.get("/rostro")
    def read_face():
        return JSONResponse([initial_message("rostro", *face_surface(store.face_tuning()))],
                            headers={"Cache-Control": "no-store"})

    @endpoints.websocket("/rostro/live")
    async def live_face(websocket: WebSocket):
        await project(websocket, local_request, "rostro", lambda: face_surface(store.face_tuning()), .1)

    @endpoints.get("/rostro/events")
    async def face_events():
        return event_stream("rostro", lambda: face_surface(store.face_tuning()), .1)

    @endpoints.post("/rostro/actions")
    def tune_face(envelope: FaceEnvelope):
        action = envelope.action
        context = action.context
        if action.sourceComponentId == "reset_tuning" and context.fundamentalHz != FACE_HOME_HZ:
            raise ValueError("El restablecimiento usa la afinación de referencia.")
        try:
            tuning = store.set_face_tuning(SetFaceFundamental(
                session_id=context.sessionId, revision=context.revision,
                fundamental_hz=context.fundamentalHz))
        except RevisionConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        return initial_message("rostro", *face_surface(tuning))

    native.include_router(endpoints, prefix="/api/a2ui")
    native.include_router(spatializer_router(spatializer, local_request, spatializer_write))
    return native
