"""A2UI 1.0 view of the same revisioned Weaver configuration used by the Lab."""
import asyncio
import math
from typing import Literal

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, Field

from ..drivers.spatializer import BeaconStateReader
from .contracts import Contract, Number, Preset
from .store import RevisionConflict, SessionStore

CATALOG = "https://a2ui.org/specification/v1_0/catalogs/basic/catalog.json"
SURFACE = "weaver"
OPERATIONS = {"apply_master": "setMaster", "undo": "undo", "redo": "redo"}


class ActionContext(Contract):
    revision: int = Field(ge=0, strict=True)
    master: Number | None = Field(default=None, ge=0, le=1)


class Action(Contract):
    name: Literal["setMaster", "undo", "redo"]
    surfaceId: Literal["weaver"]
    sourceComponentId: Literal["apply_master", "undo", "redo"]
    timestamp: AwareDatetime = Field(strict=False)
    context: ActionContext
    userMessage: str | None = None
    catalogId: str | None = None
    metadata: dict | None = None


class ActionEnvelope(Contract):
    version: Literal["1.0"]
    action: Action


def path(name):
    return {"@path": f"/{name}"}


def button(component_id, label, **context):
    return [
        {"id": component_id, "component": "Button", "child": f"{component_id}_label",
         "action": {"event": {"name": OPERATIONS[component_id],
                              "context": {"revision": path("revision"), **context}}}},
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


def surface(state):
    preset = state["preset"]
    body, audio = runtime_state(state)
    data = {
        "preset": preset["name"],
        "fundamental": f"Fundamental · {preset['fundamental_hz']:g} Hz",
        "master": preset["master"],
        "revision": state["session"]["desired_revision"],
        "body": f"HarMoCAP · {body}",
        "audio": f"Shaper · {audio}",
    }
    history = [
        component_id for component_id in ("undo", "redo")
        if state[f"can_{component_id}"]
    ]
    components = [
        {"id": "root", "component": "Column",
         "children": ["preset", "fundamental", "master", "actions", "body", "audio"]},
        {"id": "preset", "component": "Text", "text": path("preset")},
        {"id": "fundamental", "component": "Text", "text": path("fundamental")},
        {"id": "master", "component": "Slider", "label": "Volumen maestro",
         "min": 0, "max": 1, "steps": 100, "value": path("master")},
        {"id": "actions", "component": "Row", "children": ["apply_master", *history]},
        *button("apply_master", "Aplicar volumen", master=path("master")),
        *button("undo", "Deshacer"),
        *button("redo", "Rehacer"),
        {"id": "body", "component": "Text", "text": path("body")},
        {"id": "audio", "component": "Text", "text": path("audio")},
    ]
    return data, components


def update_messages(state):
    data, components = surface(state)
    return [
        {"version": "1.0", "updateDataModel": {"surfaceId": SURFACE, "path": "/", "value": data}},
        {"version": "1.0", "updateComponents": {"surfaceId": SURFACE, "components": components}},
    ]


def apply_action(store: SessionStore, action: Action):
    if OPERATIONS[action.sourceComponentId] != action.name:
        raise ValueError("La acción no corresponde al control.")
    revision = action.context.revision
    master = action.context.master
    if action.name != "setMaster":
        if master is not None:
            raise ValueError("El historial no recibe un valor de volumen.")
        return store.history(revision, redo=action.name == "redo")

    if master is None:
        raise ValueError("Falta el volumen.")
    preset, current_revision, _ = store.configuration()
    if revision != current_revision:
        raise RevisionConflict("La configuración cambió en otra interfaz.")
    return store.edit(Preset.model_validate({**preset.model_dump(), "master": master}), revision)


def spatializer_surface(reader: BeaconStateReader | None):
    dump = reader.read() if reader else None
    values = dump["values"] if dump else {}
    master = values.get("/beacon/master")
    mix = values.get("/beacon/mix")
    confirmed = all(isinstance(value, (float, int)) and math.isfinite(value) for value in (master, mix))
    data = {"status": "Estado del motor confirmado" if confirmed else "Motor sin confirmar"}
    children = ["engine_status"]
    components = [{"id": "engine_status", "component": "Text", "text": path("status")}]
    if confirmed:
        data.update(master=master, mix=mix, masterLabel=f"Volumen maestro · {master:.0%}",
                    mixLabel=f"Mezcla espacial · {mix:.0%}")
        children.extend(["master_label", "mix_label"])
        components.extend([
            {"id": "master_label", "component": "Text", "text": path("masterLabel")},
            {"id": "mix_label", "component": "Text", "text": path("mixLabel")},
        ])
    components.insert(0, {"id": "root", "component": "Column", "children": children})
    return data, components


def initial_message(surface_id, data, components):
    return {"version": "1.0", "createSurface": {
        "surfaceId": surface_id, "catalogId": CATALOG, "dataModel": data, "components": components,
    }}


def live_changes(surface_id, before, after):
    previous_data, previous_components = before
    data, components = after
    if data.get("revision") != previous_data.get("revision") or data.keys() != previous_data.keys():
        entries = [("/", data)]
    else:
        entries = [(f"/{key}", value) for key, value in data.items() if previous_data[key] != value]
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


def router(store: SessionStore, snapshot, spatializer: BeaconStateReader | None, local_request):
    endpoints = APIRouter(prefix="/api/a2ui")

    @endpoints.get("/weaver")
    def read_surface():
        return JSONResponse([initial_message(SURFACE, *surface(snapshot()))], headers={"Cache-Control": "no-store"})

    @endpoints.websocket("/weaver/live")
    async def weaver_live(websocket: WebSocket):
        await project(websocket, local_request, SURFACE, lambda: surface(snapshot()), .1)

    @endpoints.get("/spatializer")
    def read_spatializer():
        return JSONResponse([initial_message("spatializer", *spatializer_surface(spatializer))],
                            headers={"Cache-Control": "no-store"})

    @endpoints.websocket("/spatializer/live")
    async def spatializer_live(websocket: WebSocket):
        await project(websocket, local_request, "spatializer", lambda: spatializer_surface(spatializer), 1)

    @endpoints.post("/weaver/actions")
    def perform_action(envelope: ActionEnvelope):
        try:
            apply_action(store, envelope.action)
        except RevisionConflict:
            return JSONResponse({
                "message": "La configuración cambió en otra interfaz. Revisá el valor y volvé a intentarlo.",
                "messages": update_messages(snapshot()),
            }, status_code=409)
        return update_messages(snapshot())

    return endpoints
