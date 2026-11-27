"""A2UI controls backed by the headless Weaver Stage."""

from hashlib import sha256
from itertools import islice
import re
from time import time_ns
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, FiniteFloat, StringConstraints

from .a2ui_transport import event_stream, initial_message, local_request, path, project
from .engine import WeaverError
from .engine.compiler import _combine_range

SURFACE = "router"
SCENE_LIMIT = 16
ROUTE_LIMIT = 32
COMBINATIONS = {"mean": "Promedio", "sum": "Suma", "min": "Mínimo", "max": "Máximo"}
Identity = Annotated[str, Field(min_length=1, max_length=128)]


class StageRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sessionId: Identity
    revision: int = Field(ge=0, strict=True)


class RouterContext(StageRevision):
    sceneId: Identity


class SelectScene(RouterContext):
    sceneVersion: int = Field(ge=1, strict=True)


class SetRouteEnabled(RouterContext):
    routeId: Identity
    routeVersion: int = Field(ge=1, strict=True)
    enabled: bool = Field(strict=True)


SceneName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class CreateScene(StageRevision):
    sceneName: SceneName


class DuplicateScene(SelectScene):
    sceneName: SceneName


class CreateRoute(StageRevision):
    scene: tuple[Identity]
    input: list[Identity] = Field(min_length=1, max_length=8)
    destination: tuple[Identity]
    bindings: str = Field(strict=True, max_length=256)
    combine: tuple[Literal["mean", "sum", "min", "max"]] = ("mean",)


class SetRouteScale(StageRevision):
    scale: tuple[Identity]
    start: FiniteFloat
    end: FiniteFloat


class RemoveRoute(StageRevision):
    route: tuple[Identity]


class RouterAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Literal["selectScene", "setRouteEnabled", "createScene", "duplicateScene", "createRoute", "setRouteScale",
                  "removeRoute"]
    surfaceId: Literal["router"]
    sourceComponentId: Identity
    timestamp: AwareDatetime
    context: SelectScene | SetRouteEnabled | CreateScene | DuplicateScene | CreateRoute | SetRouteScale | RemoveRoute


class RouterEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal["1.0"]
    action: RouterAction


def control_id(prefix, value):
    return prefix + "_" + sha256(value.encode()).hexdigest()[:16]


def button(components, children, identifier, text, operation, **context):
    children.append(identifier)
    components.extend([
        {"id": identifier, "component": "Button", "child": identifier + "_label",
         "action": {"event": {"name": operation, "context": {
             "sessionId": path("confirmed/sessionId"), "revision": path("confirmed/revision"), **context,
         }}}},
        {"id": identifier + "_label", "component": "Text", "text": text},
    ])


def route_catalog(state):
    inputs = {
        f"{source['source_id']}.{channel['name']}": channel['range']
        for source in state['sources'] if source['kind'] == 'external' and source['gate_state'] != 'incompatible'
        for channel in source['channel_specs']
    }
    destinations = {
        f"{instrument['instrument_id']}.{capability['name']}.{argument['name']}": (
            instrument['instrument_id'], capability['name'], argument, capability['parameters'],
        )
        for instrument in state['instruments'] if instrument['gate_state'] != 'incompatible'
        for capability in instrument['capabilities'] if capability.get('write') is True
        for argument in capability['arguments'] if 'range' in argument
    }
    return inputs, destinations


def picker(components, children, identifier, label, values, *, multiple=False, filterable=True):
    children.append(identifier)
    components.append({"id": identifier, "component": "ChoicePicker", "label": label, "filterable": filterable,
                       "variant": "multipleSelection" if multiple else "mutuallyExclusive",
                       "value": path(f"draft/{identifier}"),
                       "options": [{"value": value, "label": name} for value, name in values]})


def author_route_controls(components, children, scenes, inputs, destinations):
    if not scenes:
        return
    if not inputs or not destinations:
        children.append("route_unavailable")
        components.append({"id": "route_unavailable", "component": "Text",
                           "text": "Para agregar una ruta, esta sesión necesita una entrada y un destino registrados."})
        return

    def destination_label(key, parameters):
        values = ', '.join(f"{name}={spec['bounds'][0]}…{spec['bounds'][1]}" for name, spec in parameters.items())
        return f"{key} ({values})" if values else key

    def scene_label(scene):
        count = len(scene['routes'])
        return f"{scene['name']} · {count} {'ruta' if count == 1 else 'rutas'}"

    picker(components, children, "route_scene", "Escena inactiva", ((s['scene_id'], scene_label(s)) for s in scenes))
    picker(components, children, "route_input", "Entradas (hasta 8)", ((key, key) for key in inputs), multiple=True)
    picker(components, children, "route_combine", "Combinar si hay varias entradas", COMBINATIONS.items(), filterable=False)
    picker(components, children, "route_destination", "Destino",
           ((key, destination_label(key, entry[3])) for key, entry in destinations.items()))
    children.append("route_bindings")
    bindings = path("draft/routeBindings")
    components.append({"id": "route_bindings", "component": "TextField",
                       "label": "Parámetros del destino, por ejemplo N=3", "value": bindings})
    button(components, children, "create_route", "Agregar ruta a la escena", "createRoute",
           scene=path("draft/route_scene"), input=path("draft/route_input"),
           combine=path("draft/route_combine"), destination=path("draft/route_destination"), bindings=bindings)


def editable_scales(scenes):
    for scene in scenes:
        for route in scene['routes']:
            for index, transform in enumerate(route['transforms']):
                if transform['type'] == 'scale_range':
                    choice = control_id('scale', f"{scene['scene_id']}/{route['route_id']}/{route['route_version']}/{index}")
                    yield choice, scene, route, index


def scale_controls(components, children, scenes):
    choices = []
    for choice, scene, route, index in editable_scales(scenes):
        start, end = route['transforms'][index]['out']
        name = route.get('label') or route['route_id']
        choices.append((choice, f"{scene['name'][:80]} · {name[:100]} · paso {index+1}: {start} → {end}"))
        if len(choices) == ROUTE_LIMIT:
            break
    if not choices:
        return
    picker(components, children, "route_scale", "Escala de una ruta inactiva", choices)
    for identifier, label in (("scale_start", "Salida para el inicio del rango"),
                              ("scale_end", "Salida para el fin del rango")):
        children.append(identifier)
        components.append({"id": identifier, "component": "TextField", "variant": "number",
                           "label": label, "value": path(f"draft/{identifier}")})
    button(components, children, "set_route_scale", "Guardar valores de salida", "setRouteScale",
           scale=path("draft/route_scale"), start=path("draft/scale_start"), end=path("draft/scale_end"))


def removable_routes(scenes):
    for scene in scenes:
        for route in scene["routes"]:
            identity = f"{scene['scene_id']}/{scene['scene_version']}/{route['route_id']}/{route['route_version']}"
            identifier = control_id("remove", identity)
            yield identifier, scene, route


def route_removal_controls(components, children, scenes):
    choices = [(identifier, f"{scene['name'][:80]} · {(route.get('label') or route['route_id'])[:100]}")
               for identifier, scene, route in islice(removable_routes(scenes), ROUTE_LIMIT)]
    if choices:
        picker(components, children, "remove_route_choice", "Ruta de una escena inactiva", choices)
        button(components, children, "remove_route", "Quitar ruta seleccionada", "removeRoute",
               route=path("draft/remove_route_choice"))


def stage_view(stage, state, revision):
    active = state["stage"]["active_scene_id"]
    scenes, routes = state["scenes"], state["routes"]
    scene = next((item for item in scenes if item["scene_id"] == active), None)
    confirmed = {"sessionId": stage.server_stream_id, "revision": revision,
                 "runtimeMode": stage.runtime_mode,
                 "activeScene": scene["name"] if scene else "Sin escena activa",
                 "status": "Salidas en pausa de seguridad" if state["stage"]["panic"]["active"] else "Ruteo disponible"}
    data = {"confirmed": confirmed, "draft": {"sceneName": "", "route_scene": [], "route_input": [],
                                               "route_destination": [], "routeBindings": "", "route_combine": ["mean"],
                                               "route_scale": [], "scale_start": "", "scale_end": "",
                                               "remove_route_choice": []}}
    children = ["stage_mode", "active_scene", "status"]
    components = [
        {"id": "root", "component": "Column", "children": children},
        {"id": "stage_mode", "component": "Text", "text": (
            "Ruteos de la sesión en vivo" if stage.runtime_mode == "performance"
            else "Preparación de ruteos · sin conexión a instrumentos físicos"
        )},
        {"id": "active_scene", "component": "Text", "text": path("confirmed/activeScene")},
        {"id": "status", "component": "Text", "text": path("confirmed/status")},
    ]
    children.extend(["scene_lifetime", "scene_name"])
    name = path("draft/sceneName")
    components.extend([
        {"id": "scene_lifetime", "component": "Text", "text": "Las escenas nuevas se conservan durante esta sesión de Ruteos."},
        {"id": "scene_name", "component": "TextField", "label": "Nombre de la nueva escena", "value": name},
    ])
    button(components, children, "create_scene", "Crear escena vacía", "createScene", sceneName=name)
    if scene is not None:
        button(components, children, "duplicate_scene", "Duplicar escena activa", "duplicateScene",
               sceneId=active, sceneVersion=scene["scene_version"], sceneName=name)
    inactive_scenes = sorted((item for item in scenes if item["scene_id"] != active),
                             key=lambda item: (item["updated_at_us"], item["scene_id"]), reverse=True)
    for item in inactive_scenes[:SCENE_LIMIT]:
        scene_id = item["scene_id"]
        button(components, children, control_id("scene", scene_id),
               "Activar escena · " + item["name"][:100], "selectScene",
               sceneId=scene_id, sceneVersion=item["scene_version"])
    for route in routes[:ROUTE_LIMIT]:
        route_id = route["route_id"]
        text = "Desactivar · " if route["enabled"] else "Activar · "
        button(components, children, control_id("route", route_id),
               text + (route.get("label") or route_id)[:100], "setRouteEnabled",
               sceneId=active, routeId=route_id, routeVersion=route["route_version"],
               enabled=not route["enabled"])
    authored_scenes = [s for s in inactive_scenes if 'routes' in s]
    author_route_controls(components, children, authored_scenes, *route_catalog(state))
    scale_controls(components, children, authored_scenes)
    route_removal_controls(components, children, authored_scenes)
    if len(inactive_scenes) > SCENE_LIMIT or len(routes) > ROUTE_LIMIT:
        children.append("patchbay")
        components.append({"id": "patchbay", "component": "Text",
                           "text": "Abrí el editor de ruteos para ver o preparar todas las escenas."})
    return data, components


def create_stage_router(stage):
    router = APIRouter(prefix="/api/a2ui/router")

    def snapshot():
        return stage.engine.snapshot_transaction(("stage", "scenes", "routes", "sources", "instruments"))[:2]

    def current():
        return stage_view(stage, *snapshot())

    def check(request):
        if not local_request(request.headers):
            raise HTTPException(403, "Abrí el panel autorizado para acceder a Ruteos.")
        session = request.query_params.get("session")
        if session is not None and session != stage.server_stream_id:
            raise HTTPException(409, "Esta sesión de Ruteos ya no está disponible.")

    @router.get("")
    def read(request: Request):
        check(request)
        return JSONResponse([initial_message(SURFACE, *current())], headers={"Cache-Control": "no-store"})

    @router.get("/events")
    async def events(request: Request):
        check(request)
        return event_stream(SURFACE, current, .25, model_key="confirmed")

    @router.websocket("/live")
    async def live(websocket: WebSocket):
        await project(websocket, local_request, SURFACE, current, .25, model_key="confirmed")

    @router.post("/actions")
    def action(request: Request, envelope: RouterEnvelope):
        check(request)
        change = envelope.action
        ctx = change.context
        state, revision = snapshot()
        if ctx.sessionId != stage.server_stream_id or ctx.revision != revision:
            raise HTTPException(409, "El ruteo cambió. Revisá los controles antes de volver a aplicar.")
        try:
            if change.name == "selectScene" and isinstance(ctx, SelectScene):
                if change.sourceComponentId != control_id("scene", ctx.sceneId):
                    raise HTTPException(422, "El control no corresponde a la escena.")
                stage.command("scene.switch", {"scene_id": ctx.sceneId,
                              "expected_scene_version": ctx.sceneVersion, "expected_stage_revision": revision})
            elif change.name == "setRouteEnabled" and isinstance(ctx, SetRouteEnabled):
                if change.sourceComponentId != control_id("route", ctx.routeId):
                    raise HTTPException(422, "El control no corresponde a la ruta.")
                if ctx.sceneId != state["stage"]["active_scene_id"]:
                    raise HTTPException(409, "La escena activa cambió.")
                route = next((item for item in state["routes"] if item["route_id"] == ctx.routeId), None)
                if route is None or route["route_version"] != ctx.routeVersion:
                    raise HTTPException(409, "La ruta cambió. Revisá su estado.")
                if route["enabled"] != ctx.enabled:
                    route.pop("runtime", None)
                    route.update(enabled=ctx.enabled, route_version=ctx.routeVersion + 1)
                    stage.command("route.update", {"scene_id": ctx.sceneId, "route_id": ctx.routeId,
                                  "expected_route_version": ctx.routeVersion,
                                  "expected_stage_revision": revision, "route": route})
            elif change.name == "createScene" and isinstance(ctx, CreateScene):
                if change.sourceComponentId != "create_scene":
                    raise HTTPException(422, "El control no corresponde a la creación de escenas.")
                publish_scene(stage, revision, ctx.sceneName)
            elif change.name == "duplicateScene" and isinstance(ctx, DuplicateScene):
                if change.sourceComponentId != "duplicate_scene":
                    raise HTTPException(422, "El control no corresponde a la duplicación de escenas.")
                scene = next((item for item in state["scenes"] if item["scene_id"] == ctx.sceneId), None)
                if (ctx.sceneId != state["stage"]["active_scene_id"] or scene is None
                        or scene["scene_version"] != ctx.sceneVersion):
                    raise HTTPException(409, "La escena activa cambió.")
                publish_scene(stage, revision, ctx.sceneName, template=scene)
            elif change.name == "createRoute" and isinstance(ctx, CreateRoute):
                if change.sourceComponentId != "create_route":
                    raise HTTPException(422, "El control no corresponde a la creación de rutas.")
                publish_route(stage, state, revision, ctx)
            elif change.name == "setRouteScale" and isinstance(ctx, SetRouteScale):
                if change.sourceComponentId != "set_route_scale":
                    raise HTTPException(422, "El control no corresponde a la escala de la ruta.")
                update_route_scale(stage, state, revision, ctx)
            elif change.name == "removeRoute" and isinstance(ctx, RemoveRoute):
                if change.sourceComponentId != "remove_route":
                    raise HTTPException(422, "El control no corresponde a la eliminación de rutas.")
                remove_route(stage, state, revision, ctx)
            else:
                raise HTTPException(422, "La acción no corresponde al ruteo.")
        except WeaverError as exc:
            if exc.code == "revision_conflict":
                raise HTTPException(409, "El ruteo cambió. Revisá los controles antes de volver a aplicar.") from exc
            raise HTTPException(422, "El motor no pudo aplicar el cambio de ruteo.") from exc
        return initial_message(SURFACE, *current())

    return router


def publish_scene(stage, revision, name, *, template=None):
    scene = dict(template) if template is not None else {
        "description": "", "tags": [], "aggregators": [], "routes": [], "transition": {"policy": "reset"},
    }
    timestamp = time_ns() // 1000
    scene.update(scene_id=f"scene-{uuid4().hex}", scene_version=1, name=name,
                 created_at_us=timestamp, updated_at_us=timestamp)
    stage.command("scene.upsert", {"scene": scene, "expected_stage_revision": revision})


def publish_route(stage, state, revision, context):
    scene_id, = context.scene
    scene = next((s for s in state['scenes'] if s['scene_id'] == scene_id), None)
    if scene is None or 'routes' not in scene or scene_id == state['stage']['active_scene_id']:
        raise HTTPException(409, "Elegí una escena de ruteos inactiva.")
    inputs, destinations = route_catalog(state)
    sources = context.input
    destination, = context.destination
    if len(set(sources)) != len(sources) or any(source not in inputs for source in sources) or destination not in destinations:
        raise HTTPException(422, "La entrada o el destino ya no está disponible.")
    instrument, capability, argument, parameters = destinations[destination]
    bindings = {}
    if context.bindings.strip():
        for entry in context.bindings.split(','):
            match = re.fullmatch(r'\s*([A-Za-z][A-Za-z0-9_]*)\s*=\s*(-?[0-9]{1,10})\s*', entry)
            if not match or match[1] in bindings:
                raise HTTPException(422, "Revisá los parámetros del destino.")
            bindings[match[1]] = int(match[2])
    if bindings.keys() != parameters.keys() or any(
        not spec['bounds'][0] <= bindings[name] <= spec['bounds'][1] for name, spec in parameters.items()
    ):
        raise HTTPException(422, "Completá los parámetros dentro del rango del destino.")
    transforms = []
    source_range = inputs[sources[0]]
    if len(sources) > 1:
        operator, = context.combine
        transforms.append({"type": "combine", "operator": operator})
        source_range = _combine_range(operator, [tuple(inputs[source]) for source in sources], None)
    transforms.append({"type": "scale_range", "in": list(source_range), "out": argument['range'], "clamp": True})
    route = {"route_id": f"route-{uuid4().hex}", "route_version": 1, "enabled": True,
             "label": f"{', '.join(sources)} → {destination}", "inputs": [{"channel": source} for source in sources], "transforms": transforms,
             "destination": {"instrument_id": instrument, "capability": capability, "argument": argument['name'],
                             "bindings": bindings},
             "validity": {"held": "accept", "min_confidence": 0, "invalid": "suppress"}}
    stage.command("route.create", {"scene_id": scene_id, "route": route, "expected_stage_revision": revision})


def update_route_scale(stage, state, revision, context):
    active = state['stage']['active_scene_id']
    scenes = (s for s in state['scenes'] if 'routes' in s and s['scene_id'] != active)
    selected, = context.scale
    match = next(((scene, route, index) for key, scene, route, index in editable_scales(scenes) if key == selected), None)
    if match is None:
        raise HTTPException(409, "La escala cambió. Volvé a seleccionarla.")
    scene, route, index = match
    version = route['route_version']
    route['route_version'] += 1
    route['transforms'][index]['out'] = [context.start, context.end]
    stage.command("route.update", {"scene_id": scene['scene_id'], "route_id": route['route_id'],
                                  "route": route, "expected_route_version": version, "expected_stage_revision": revision})


def remove_route(stage, state, revision, context):
    active = state["stage"]["active_scene_id"]
    scenes = (scene for scene in state["scenes"] if "routes" in scene and scene["scene_id"] != active)
    selected, = context.route
    match = next(((scene, route) for key, scene, route in removable_routes(scenes) if key == selected), None)
    if match is None:
        raise HTTPException(409, "La ruta cambió o su escena está activa. Volvé a elegir una ruta inactiva.")
    scene, route = match
    stage.command("route.delete", {"scene_id": scene["scene_id"], "route_id": route["route_id"],
                                  "expected_route_version": route["route_version"],
                                  "expected_stage_revision": revision})
