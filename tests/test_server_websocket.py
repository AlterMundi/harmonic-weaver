from __future__ import annotations

import pytest


fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from harmonic_weaver.server import PROTOCOL_VERSION, STAGE_CONTRACT_ID, create_app
from harmonic_weaver.stage_projection import control_id

from engine_fixtures import ready_engine, route, scene


def client_message(message_type: str, request_id: str, payload: dict) -> dict:
    return {
        "type": message_type,
        "protocol_version": PROTOCOL_VERSION,
        "request_id": request_id,
        "payload": payload,
    }


@pytest.mark.parametrize(("mode", "label"), [
    ("preparation", "Preparación de ruteos · sin conexión a instrumentos físicos"),
    ("performance", "Ruteos de la sesión en vivo"),
])
def test_router_projection_identifies_the_stage_mode(mode, label):
    engine = ready_engine()[0] if mode == "performance" else None
    with TestClient(create_app(engine, runtime_mode=mode), base_url="http://127.0.0.1") as client:
        health = client.get("/health").json()
        projection = client.get("/api/a2ui/router").json()[0]["createSurface"]
        state = projection["dataModel"]["confirmed"]
        assert health["runtime_mode"] == state["runtimeMode"] == mode
        assert health["server_stream_id"] == state["sessionId"]
        assert client.get("/api/a2ui/router", params={"session": state["sessionId"]}).status_code == 200
        for path in ("/api/a2ui/router", "/api/a2ui/router/events"):
            assert client.get(path, params={"session": "replaced"}).status_code == 409
        assert next(component["text"] for component in projection["components"]
                    if component["id"] == "stage_mode") == label


def test_empty_stage_cannot_announce_a_performance():
    with pytest.raises(ValueError, match="running instrument engine"):
        create_app(runtime_mode="performance")


def test_router_projection_changes_the_authoritative_stage_and_rejects_stale_write():
    engine, *_ = ready_engine()
    engine.upsert_scene(scene(routes=[route("test-route", voice=0)]), engine.stage_revision)
    engine.switch_scene("main", 1, engine.stage_revision)
    with TestClient(create_app(engine), base_url="http://127.0.0.1") as client:
        assert client.get("/api/a2ui/router", headers={"origin": "https://other.invalid"}).status_code == 403
        with client.websocket_connect("ws://127.0.0.1/api/a2ui/router/live") as live:
            first = live.receive_json()[0]["createSurface"]
            data = first["dataModel"]["confirmed"]
            envelope = {"version": "1.0", "action": {
                "surfaceId": "router", "name": "setRouteEnabled",
                "sourceComponentId": control_id("route", "test-route"),
                "timestamp": "2026-11-27T03:00:00Z",
                "context": {"sessionId": data["sessionId"], "revision": data["revision"],
                            "sceneId": "main", "routeId": "test-route", "routeVersion": 1, "enabled": False},
            }}
            assert client.post("/api/a2ui/router/actions", json=envelope).status_code == 200
            assert not engine.snapshot(("routes",))["routes"][0]["enabled"]
            change = live.receive_json()
            assert change[0]["updateDataModel"]["value"]["revision"] == data["revision"] + 1
            assert client.post("/api/a2ui/router/actions", json=envelope).status_code == 409


def test_router_authors_inactive_scenes_in_the_native_stage():
    engine, *_ = ready_engine()
    definition = route("original", voice=0)
    engine.upsert_scene(scene(routes=[definition]), engine.stage_revision)
    engine.switch_scene("main", 1, engine.stage_revision)
    generation = engine.snapshot(("stage",))["stage"]["activation_generation"]

    with TestClient(create_app(engine), base_url="http://127.0.0.1") as client:
        url = "ws://127.0.0.1/api/a2ui/router/live"
        with client.websocket_connect(url) as first, client.websocket_connect(url) as second:
            state = first.receive_json()[0]["createSurface"]["dataModel"]
            assert second.receive_json()[0]["createSurface"]["dataModel"] == state
            context = {key: state["confirmed"][key] for key in ("sessionId", "revision")}

            def send(name, source, **fields):
                return client.post("/api/a2ui/router/actions", json={"version": "1.0", "action": {
                    "surfaceId": "router", "name": name, "sourceComponentId": source,
                    "timestamp": "2026-11-27T03:00:00Z", "context": {**context, **fields},
                }})

            assert send("createScene", "create_scene", sceneName="  ").status_code == 422
            assert send("createScene", "duplicate_scene", sceneName="Ensayo").status_code == 422
            assert send("createScene", "create_scene", sceneName=" Ensayo ").status_code == 200
            assert send("createScene", "create_scene", sceneName="Otro").status_code == 409
            changes = first.receive_json()
            assert second.receive_json() == changes
            assert changes[0]["updateDataModel"]["path"] == "/confirmed"
            assert any(item.get("text") == "Activar escena · Ensayo"
                       for item in changes[1]["updateComponents"]["components"])
            context["revision"] += 1
            assert send("duplicateScene", "duplicate_scene", sceneName="Copia", sceneId="main", sceneVersion=2).status_code == 409
            assert send("duplicateScene", "duplicate_scene", sceneName="Copia", sceneId="main", sceneVersion=1).status_code == 200
            assert first.receive_json() == second.receive_json()

    snapshot = engine.snapshot(("stage", "scenes"))
    authored = {item["name"]: item for item in snapshot["scenes"]}
    assert authored["Ensayo"]["routes"] == []
    assert authored["Copia"]["routes"] == [definition]
    assert authored["Copia"]["scene_version"] == 1
    assert authored["Copia"]["scene_id"] != "main"
    assert snapshot["stage"]["active_scene_id"] == "main"
    assert snapshot["stage"]["activation_generation"] == generation


def test_router_prepares_a_route_from_stage_contracts_without_activating_it():
    engine, recorder, *_ = ready_engine(channels={"modulation": (0.0, 2.0), "pressure": (-1.0, 1.0)})
    engine.upsert_scene(scene(), engine.stage_revision)
    engine.switch_scene("main", 1, engine.stage_revision)
    engine.upsert_scene(scene("next"), engine.stage_revision)
    generation = engine.snapshot(("stage",))["stage"]["activation_generation"]
    outputs = tuple(recorder.records)

    with TestClient(create_app(engine, runtime_mode="performance"), base_url="http://127.0.0.1") as client:
        with client.websocket_connect("ws://127.0.0.1/api/a2ui/router/live") as live:
            view = live.receive_json()[0]["createSurface"]
            confirmed = view["dataModel"]["confirmed"]
            choices = {c["id"]: c["options"] for c in view["components"] if c["component"] == "ChoicePicker"}
            assert choices["route_scene"] == [{"label": "Next · 0 rutas", "value": "next"}]
            assert {item["value"] for item in choices["route_input"]} == {"sensor.modulation", "sensor.pressure"}
            context = {"sessionId": confirmed["sessionId"], "revision": confirmed["revision"],
                       "scene": ["next"], "input": ["sensor.modulation", "sensor.pressure"],
                       "destination": ["synth.voice_gain.gain"], "bindings": "N=3", "combine": ["sum"]}

            def write(**fields):
                return client.post("/api/a2ui/router/actions", json={"version": "1.0", "action": {
                    "surfaceId": "router", "name": "createRoute", "sourceComponentId": "create_route",
                    "timestamp": "2026-11-27T03:00:00Z", "context": {**context, **fields},
                }})

            assert write(scene=["main"]).status_code == 409
            assert write(bindings="N=99").status_code == 422
            assert write(bindings="N=2,N=3").status_code == 422
            assert write(input=["sensor.unknown"]).status_code == 422
            assert write(input=["sensor.pressure"] * 2).status_code == 422
            assert write().status_code == 200
            assert write().status_code == 409
            changes = live.receive_json()
            picker = next(c for c in changes[1]["updateComponents"]["components"] if c["id"] == "route_scene")
            assert picker["options"] == [{"label": "Next · 1 ruta", "value": "next"}]
            scale, = next(c["options"] for c in changes[1]["updateComponents"]["components"] if c["id"] == "route_scale")

            def scale_write(revision, start="0.8", end="0.2", selected=scale["value"]):
                return client.post("/api/a2ui/router/actions", json={"version": "1.0", "action": {
                    "surfaceId": "router", "name": "setRouteScale", "sourceComponentId": "set_route_scale",
                    "timestamp": "2026-11-27T03:00:00Z", "context": {
                        "sessionId": confirmed["sessionId"], "revision": revision,
                        "scale": [selected], "start": start, "end": end,
                    },
                }})

            revision = changes[0]["updateDataModel"]["value"]["revision"]
            assert scale_write(revision, start="inf").status_code == 422
            assert scale_write(revision, start="2", end="3").status_code == 422
            assert scale_write(revision).status_code == 200
            fresh = live.receive_json()
            fresh_scale, = next(c["options"] for c in fresh[1]["updateComponents"]["components"] if c["id"] == "route_scale")
            assert fresh_scale["label"].endswith("0.8 → 0.2")
            assert fresh_scale["value"] != scale["value"]
            assert scale_write(revision + 1).status_code == 409

    state = engine.snapshot(("stage", "scenes"))
    draft = next(item for item in state["scenes"] if item["scene_id"] == "next")
    route_written, = draft["routes"]
    assert route_written["destination"]["bindings"] == {"N": 3}
    assert route_written["route_version"] == 2
    assert route_written["transforms"] == [{"type": "combine", "operator": "sum"},
                                           {"type": "scale_range", "in": [-1.0, 3.0],
                                            "out": [0.8, 0.2], "clamp": True}]
    assert state["stage"]["active_scene_id"] == "main"
    assert state["stage"]["activation_generation"] == generation
    assert tuple(recorder.records) == outputs


def test_router_removes_only_the_selected_version_in_an_inactive_scene():
    engine, recorder, *_ = ready_engine()
    engine.upsert_scene(scene(routes=[route()]), engine.stage_revision)
    engine.switch_scene("main", 1, engine.stage_revision)
    engine.upsert_scene(scene("next", routes=[route()]), engine.stage_revision)
    before = engine.snapshot(("stage", "routes"))
    outputs = tuple(recorder.records)

    with TestClient(create_app(engine, runtime_mode="performance"), base_url="http://127.0.0.1") as client:
        def envelope():
            return client.get("/api/a2ui/router").json()[0]["createSurface"]

        def write(selected, control="remove_route"):
            confirmed = envelope()["dataModel"]["confirmed"]
            return client.post("/api/a2ui/router/actions", json={"version": "1.0", "action": {
                "surfaceId": "router", "name": "removeRoute", "sourceComponentId": control,
                "timestamp": "2026-11-27T03:00:00Z",
                "context": {"sessionId": confirmed["sessionId"], "revision": confirmed["revision"],
                            "route": [selected]},
            }})

        def choice(view):
            option, = next(c["options"] for c in view["components"] if c["id"] == "remove_route_choice")
            return option["value"]

        original = route()
        stale = choice(envelope())
        active = control_id("remove", f"main/1/{original['route_id']}/1")
        assert write(active).status_code == 409
        updated = {**original, "route_version": 2, "label": "Actualizada"}
        engine.update_route("next", original["route_id"], 1, updated, engine.stage_revision)
        assert write(stale).status_code == 409  # Fresh Stage revision, obsolete route selection.
        current = choice(envelope())
        assert current != stale
        assert write(current, "create_route").status_code == 422
        with client.websocket_connect("ws://127.0.0.1/api/a2ui/router/live") as first, \
                client.websocket_connect("ws://127.0.0.1/api/a2ui/router/live") as second:
            assert first.receive_json() == second.receive_json()
            assert write(current).status_code == 200
            assert first.receive_json() == second.receive_json()
        assert write(current).status_code == 409

    state = engine.snapshot(("stage", "scenes", "routes"))
    draft = next(item for item in state["scenes"] if item["scene_id"] == "next")
    assert draft["routes"] == []
    assert state["routes"] == before["routes"]
    assert state["stage"]["active_scene_id"] == "main"
    assert state["stage"]["activation_generation"] == before["stage"]["activation_generation"]
    assert tuple(recorder.records) == outputs


def test_websocket_handshake_snapshot_and_route_create_event_round_trip() -> None:
    engine, _recorder, _source, _instrument = ready_engine()
    engine.upsert_scene(scene(routes=[]), engine.stage_revision)
    engine.switch_scene("main", 1, engine.stage_revision)
    app = create_app(engine)

    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["contract_id"] == STAGE_CONTRACT_ID

        with client.websocket_connect("/ws") as socket:
            first = socket.receive_json()
            assert first["type"] == "server.hello"
            assert first["payload"]["gate_state"] == "awaiting_client"
            socket.send_json(
                client_message(
                    "client.hello",
                    "hello-1",
                    {
                        "client_id": "pytest-client",
                        "expected_contract_id": STAGE_CONTRACT_ID,
                        "supported_protocol_versions": [PROTOCOL_VERSION],
                    },
                )
            )
            ready = socket.receive_json()
            assert ready["type"] == "server.hello"
            assert ready["payload"]["gate_state"] == "ready"

            socket.send_json(client_message("state.subscribe", "subscribe-1", {"topics": ["stage", "routes"]}))
            snapshot = socket.receive_json()
            assert snapshot["type"] == "state.snapshot"
            assert snapshot["request_id"] == "subscribe-1"
            revision = snapshot["stage_revision"]

            socket.send_json(
                client_message(
                    "route.create",
                    "create-1",
                    {
                        "scene_id": "main",
                        "expected_stage_revision": revision,
                        "route": route("ws-route", voice=0),
                    },
                )
            )
            responses = [socket.receive_json(), socket.receive_json()]
            ack = next(item for item in responses if item["type"] == "command.ack")
            event = next(item for item in responses if item["type"] == "state.event")
            assert ack["request_id"] == "create-1"
            assert ack["payload"]["command_type"] == "route.create"
            assert event["payload"]["action"] == "route.created"
            assert event["event_seq"] > snapshot["payload"]["snapshot_event_seq"]
