"""A2UI controls backed by the headless Weaver Stage."""

from hashlib import sha256
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .a2ui_transport import event_stream, initial_message, local_request, path, project
from .engine import WeaverError

SURFACE = "router"
SCENE_LIMIT = 16
ROUTE_LIMIT = 32
Identity = Annotated[str, Field(min_length=1, max_length=128)]


class RouterContext(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sessionId: Identity
    revision: int = Field(ge=0, strict=True)
    sceneId: Identity


class SelectScene(RouterContext):
    sceneVersion: int = Field(ge=1, strict=True)


class SetRouteEnabled(RouterContext):
    routeId: Identity
    routeVersion: int = Field(ge=1, strict=True)
    enabled: bool = Field(strict=True)


class RouterAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Literal["selectScene", "setRouteEnabled"]
    surfaceId: Literal["router"]
    sourceComponentId: Identity
    timestamp: AwareDatetime
    context: SelectScene | SetRouteEnabled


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
             "sessionId": path("sessionId"), "revision": path("revision"), **context,
         }}}},
        {"id": identifier + "_label", "component": "Text", "text": text},
    ])


def stage_view(stage, state, revision):
    active = state["stage"]["active_scene_id"]
    scenes, routes = state["scenes"], state["routes"]
    scene = next((item for item in scenes if item["scene_id"] == active), None)
    data = {"sessionId": stage.server_stream_id, "revision": revision,
            "activeScene": scene["name"] if scene else "Sin escena activa",
            "status": "Salidas en pausa de seguridad" if state["stage"]["panic"]["active"] else "Ruteo disponible"}
    children = ["active_scene", "status"]
    components = [
        {"id": "root", "component": "Column", "children": children},
        {"id": "active_scene", "component": "Text", "text": path("activeScene")},
        {"id": "status", "component": "Text", "text": path("status")},
    ]
    for item in scenes[:SCENE_LIMIT]:
        scene_id = item["scene_id"]
        if scene_id != active:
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
    if not scenes or len(scenes) > SCENE_LIMIT or len(routes) > ROUTE_LIMIT:
        children.append("patchbay")
        components.append({"id": "patchbay", "component": "Text",
                           "text": "Abrí el editor de ruteos para ver o preparar todas las escenas."})
    return data, components


def create_stage_router(stage):
    router = APIRouter(prefix="/api/a2ui/router")

    def snapshot():
        return stage.engine.snapshot_transaction(("stage", "scenes", "routes"))[:2]

    def current():
        return stage_view(stage, *snapshot())

    def check(request):
        if not local_request(request.headers):
            raise HTTPException(403, "Abrí el panel autorizado para acceder a Ruteos.")

    @router.get("")
    def read(request: Request):
        check(request)
        return JSONResponse([initial_message(SURFACE, *current())], headers={"Cache-Control": "no-store"})

    @router.get("/events")
    async def events(request: Request):
        check(request)
        return event_stream(SURFACE, current, .25)

    @router.websocket("/live")
    async def live(websocket: WebSocket):
        await project(websocket, local_request, SURFACE, current, .25)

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
            else:
                raise HTTPException(422, "La acción no corresponde al ruteo.")
        except WeaverError as exc:
            if exc.code == "revision_conflict":
                raise HTTPException(409, "El ruteo cambió. Revisá los controles antes de volver a aplicar.") from exc
            raise HTTPException(422, "El motor no pudo aplicar el cambio de ruteo.") from exc
        return initial_message(SURFACE, *current())

    return router
