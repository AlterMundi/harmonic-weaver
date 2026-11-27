"""A2UI 1.0 view of the same revisioned Weaver configuration used by the Lab."""
import asyncio
import json
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import AwareDatetime, Field

from ..drivers.spatializer import BeaconStateChanged, BeaconStateReader, SPATIALIZER_CONTROLS
from .contracts import FACE_HOME_HZ, FACE_MAX_HZ, Contract, Number
from .controls import (
    History, SeekVideo, SelectVideoPerson, SetFaceFundamental, SetMaster, SetOutputGain,
    SetVideoPlaying, SetVoiceGain, SetVoiceSwitch,
    SpatializerChange, apply_control, controls_state, spatializer_controls,
)
from .store import RevisionConflict, SessionStore

CATALOG = "https://a2ui.org/specification/v1_0/catalogs/basic/catalog.json"
SURFACE = "weaver"
MixSurface = Literal["weaver", "shaper"]
SHAPER_ACTIONS = {"setOutputGain", "setVoiceGain", "setVoiceSwitch"}
OPERATIONS = {"apply_master": "setMaster", "apply_output": "setOutputGain", "undo": "undo", "redo": "redo"}


class ActionContext(Contract):
    sessionId: str = Field(min_length=1, max_length=128)
    revision: int = Field(ge=0, strict=True)
    master: Number | None = Field(default=None, ge=0, le=1)
    voice: int | None = Field(default=None, ge=1, le=32)
    gain: Number | None = Field(default=None, ge=0, le=4)
    control: Literal["muted", "solo"] | None = None
    enabled: bool | None = None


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


class Action(Contract):
    name: Literal["setMaster", "setVoiceGain", "setVoiceSwitch", "setOutputGain", "undo", "redo",
                  "setVideoPlaying", "seekVideo", "selectVideoPerson"]
    surfaceId: MixSurface
    sourceComponentId: str = Field(max_length=24)
    timestamp: AwareDatetime = Field(strict=False)
    context: ActionContext | VideoContext | SeekContext | PersonContext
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
    name: Literal["setSpatializerControl"]
    surfaceId: Literal["spatializer"]
    sourceComponentId: str = Field(max_length=24)
    timestamp: AwareDatetime = Field(strict=False)
    context: SpatializerChange
    userMessage: str | None = None
    catalogId: str | None = None
    metadata: dict | None = None


class SpatializerEnvelope(Contract):
    version: Literal["1.0"]
    action: SpatializerAction


def local_request(headers):
    host = headers.get("host", "")
    if urlsplit(f"http://{host}").hostname not in {"localhost", "127.0.0.1", "::1"}:
        return False
    origin = headers.get("origin")
    return origin is None or origin in {f"http://{host}", f"https://{host}"}


def path(name):
    return {"@path": f"/{name}"}


def button(component_id, label, operation=None, *, revision=True, **context):
    if revision:
        context = {"sessionId": path("sessionId"), "revision": path("revision"), **context}
    return [
        {"id": component_id, "component": "Button", "child": f"{component_id}_label",
         "action": {"event": {"name": operation or OPERATIONS[component_id],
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


def surface(state, surface_id: MixSurface = SURFACE):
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
    history = [
        component_id for component_id in ("undo", "redo")
        if controls[f"can_{component_id}"]
    ]
    components = [
        {"id": "root", "component": "Column",
         "children": ["preset", "fundamental", "master", "actions", "body", "audio",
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
    if controls["video"] is not None:
        data["video"], video_components = video_control(controls["video"])
        components[0]["children"].append("video_transport")
        components.extend(video_components)
    return data, components


def update_messages(state, surface_id: MixSurface = SURFACE):
    data, components = surface(state, surface_id)
    return [
        {"version": "1.0", "updateDataModel": {"surfaceId": surface_id, "path": "/", "value": data}},
        {"version": "1.0", "updateComponents": {"surfaceId": surface_id, "components": components}},
    ]


def domain_command(action: Action):
    context = action.context
    target = {"session_id": context.sessionId}
    if isinstance(context, VideoSessionContext):
        target.update(job_id=context.jobId, generation=context.generation, epoch=context.epoch)
        if (action.name, action.sourceComponentId) == ("setVideoPlaying", "toggle_video") and isinstance(context, VideoContext):
            return SetVideoPlaying(**target, playing=context.playing)
        if (action.name, action.sourceComponentId) == ("seekVideo", "apply_seek") and isinstance(context, SeekContext):
            return SeekVideo(**target, position_s=context.positionS)
        if (action.name, action.sourceComponentId) == ("selectVideoPerson", "apply_person") and isinstance(context, PersonContext):
            return SelectVideoPerson(**target, person_id=context.person[0], previous_person_id=context.previousPersonId or None)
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
    if state["writable"]:
        data["stream"] = state["stream"]
        data["controls"] = {}
        groups = {"gains": [], "position": [], "filters": []}
        for control, value in values.items():
            _, low, high = SPATIALIZER_CONTROLS[control]
            if not low-1e-6 <= value <= high+1e-6:
                continue
            kind = control.rstrip("0123456789")
            band = control[len(kind):]
            label, group, divisions = {
                "master": ("Volumen del espacializador", None, 100),
                "mix": ("Mezcla espacial", None, 100),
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
        for group, title in (("gains", "Ganancias"), ("position", "Posición"), ("filters", "Filtros")):
            if groups[group]:
                tabs.append({"title": title, "child": group})
                components.append({"id": group, "component": "Column", "children": groups[group]})
        if tabs:
            children.append("bands")
            components.append({"id": "bands", "component": "Tabs", "tabs": tabs})
    components.insert(0, {"id": "root", "component": "Column", "children": children})
    return data, components


def initial_message(surface_id, data, components):
    return {"version": "1.0", "createSurface": {
        "surfaceId": surface_id, "catalogId": CATALOG, "dataModel": data, "components": components,
    }}


def live_changes(surface_id, before, after):
    previous_data, previous_components = before
    data, components = after
    if (data.get("revision") != previous_data.get("revision") or data.keys() != previous_data.keys()
            or data.get("stream") != previous_data.get("stream")):
        entries = [("/", data)]
    else:
        entries = []
        for key, value in data.items():
            if previous_data[key] == value:
                continue
            if surface_id == "spatializer" and key == "controls" and value.keys() == previous_data[key].keys():
                entries.extend((f"/controls/{control}", setting) for control, setting in value.items()
                               if previous_data[key][control] != setting)
            else:
                entries.append((f"/{key}", value))
    messages = [
        {"version": "1.0", "updateDataModel": {"surfaceId": surface_id, "path": pointer, "value": value}}
        for pointer, value in entries
    ]
    if components != previous_components:
        messages.append({"version": "1.0", "updateComponents": {
            "surfaceId": surface_id, "components": components,
        }})
    return messages


async def project(websocket: WebSocket, local_request, surface_id, read, interval):
    if not local_request(websocket.headers):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    reader = asyncio.create_task(websocket.receive())
    try:
        previous = None
        while not reader.done():
            current = await asyncio.to_thread(read)
            messages = ([initial_message(surface_id, *current)] if previous is None
                        else live_changes(surface_id, previous, current))
            if messages:
                await asyncio.wait_for(websocket.send_json(messages), timeout=2)
            previous = current
            await asyncio.wait({reader}, timeout=interval)
    except (WebSocketDisconnect, OSError, RuntimeError, TimeoutError):
        pass
    finally:
        reader.cancel()


def event_stream(surface_id, read, interval):
    async def events():
        previous = await asyncio.to_thread(read)
        heartbeat = asyncio.get_running_loop().time() + 5
        yield "data: " + json.dumps([initial_message(surface_id, *previous)]) + "\n\n"
        while True:
            await asyncio.sleep(interval)
            current = await asyncio.to_thread(read)
            messages = live_changes(surface_id, previous, current)
            previous = current
            now = asyncio.get_running_loop().time()
            if messages:
                yield "data: " + json.dumps(messages) + "\n\n"
            elif now >= heartbeat:
                yield ": keepalive\n\n"
            else:
                continue
            heartbeat = now + 5

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store"})


def spatializer_router(spatializer: BeaconStateReader | None, local_request, spatializer_write=False):
    endpoints = APIRouter()
    native = APIRouter()

    def spatializer_state():
        return spatializer_controls(spatializer.read() if spatializer else None, writable=spatializer_write)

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
        return spatializer_controls(dump, writable=True)

    @native.get("/api/lab/spatializer/controls")
    def read_spatializer_domain():
        return JSONResponse(spatializer_state(), headers={"Cache-Control": "no-store"})

    @native.post("/api/lab/spatializer/controls")
    def write_spatializer_domain(command: SpatializerChange):
        return change_spatializer(command)

    def read_spatializer_surface():
        return spatializer_surface(spatializer_state())

    @endpoints.post("/spatializer/actions")
    def write_spatializer(envelope: SpatializerEnvelope):
        action = envelope.action
        if action.sourceComponentId != f"apply_{action.context.control}":
            raise ValueError("El control no pertenece al espacializador.")
        return initial_message("spatializer", *spatializer_surface(change_spatializer(action.context)))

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
           runtime=None, spatializer_write=False):
    endpoints = APIRouter()
    native = APIRouter()

    def mount_mix(surface_id: MixSurface):
        def current():
            return surface(snapshot(), surface_id)

        @endpoints.get(f"/{surface_id}")
        def read_surface():
            return JSONResponse([initial_message(surface_id, *current())],
                                headers={"Cache-Control": "no-store"})

        @endpoints.websocket(f"/{surface_id}/live")
        async def live(websocket: WebSocket):
            await project(websocket, local_request, surface_id, current, .1)

        @endpoints.get(f"/{surface_id}/events")
        async def events():
            return event_stream(surface_id, current, .1)

        @endpoints.post(f"/{surface_id}/actions")
        def perform_action(envelope: ActionEnvelope):
            action = envelope.action
            if action.surfaceId != surface_id or (surface_id == "shaper" and action.name not in SHAPER_ACTIONS):
                raise HTTPException(422, "El control no pertenece a este instrumento.")
            try:
                apply_control(store, domain_command(action), runtime)
            except RevisionConflict:
                return JSONResponse({
                    "message": "El laboratorio cambió en otra interfaz. Revisá el estado y volvé a intentarlo.",
                    "messages": update_messages(snapshot(), surface_id),
                }, status_code=409)
            return update_messages(snapshot(), surface_id)

    mount_mix("weaver")
    mount_mix("shaper")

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
