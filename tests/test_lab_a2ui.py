from fastapi.testclient import TestClient

from harmonic_weaver.lab.app import create_app


def action(client, name, control, revision, **context):
    return client.post("/api/a2ui/weaver/actions", json={
        "version": "1.0",
        "action": {
            "name": name, "surfaceId": "weaver", "sourceComponentId": control,
            "timestamp": "2026-11-23T00:00:00Z",
            "context": {"revision": revision, **context},
        },
    })


def data(response):
    return response.json()[0]["updateDataModel"]["value"]


def test_a2ui_uses_the_ordinary_weaver_preset_and_history(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        first = client.get("/api/a2ui/weaver").json()[0]
        revision = first["createSurface"]["dataModel"]["revision"]
        assert first["version"] == "1.0"
        assert first["createSurface"]["components"][0]["id"] == "root"

        state = client.get("/api/state").json()
        original = state["preset"]["master"]
        changed = action(client, "setMaster", "apply_master", revision, master=0.61)
        assert changed.status_code == 200
        assert data(changed)["master"] == 0.61
        assert client.get("/api/state").json()["preset"] == {**state["preset"], "master": 0.61}

        stale = action(client, "setMaster", "apply_master", revision, master=0.12)
        assert stale.status_code == 409
        assert stale.json()["messages"][0]["updateDataModel"]["value"]["master"] == 0.61
        assert client.get("/api/state").json()["preset"]["master"] == 0.61

        undo = action(client, "undo", "undo", revision + 1)
        assert data(undo)["master"] == original
        redo = action(client, "redo", "redo", revision + 2)
        assert data(redo)["master"] == 0.61
        assert action(client, "setMaster", "undo", revision + 3, master=0.1).status_code == 422
        assert action(client, "setMaster", "apply_master", revision + 3, master=2).status_code == 422
        assert client.get("/api/a2ui/weaver", headers={"Origin": "https://other.invalid"}).status_code == 403

    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        assert client.get("/api/state").json()["preset"]["master"] == 0.61


def test_spatializer_readback_uses_its_loopback_osc_contract(tmp_path):
    import socket
    from concurrent.futures import ThreadPoolExecutor

    from harmonic_weaver.contract_codec import decode_bundle, encode_bundle, encode_message
    from harmonic_weaver.drivers.spatializer import SPATIALIZER_CONTRACT_ID

    contract = SPATIALIZER_CONTRACT_ID
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as engine, ThreadPoolExecutor(1) as worker:
        engine.bind(("127.0.0.1", 0))
        engine.settimeout(2)

        def reply():
            packet, peer = engine.recvfrom(4096)
            assert decode_bundle(packet) == [("/beacon/hello/request", [])]
            engine.sendto(encode_message("/beacon/hello",
                ["beacon-spatial", "stream", "1.0.0", "test", contract, 7]), peer)
            packet, query_peer = engine.recvfrom(4096)
            assert query_peer == peer
            assert decode_bundle(packet) == [("/beacon/state", [contract])]
            engine.sendto(encode_bundle([
                encode_message("/beacon/state/begin", ["stream", 7, contract]),
                encode_message("/beacon/master", [0.75]),
                encode_message("/beacon/mix", [0.5]),
                encode_message("/beacon/state/end", ["stream", 7]),
            ]), peer)

        observed = worker.submit(reply)
        app = create_app(tmp_path, spatializer_osc_port=engine.getsockname()[1])
        with TestClient(app, base_url="http://127.0.0.1") as client:
            response = client.get("/api/a2ui/spatializer")
            assert response.status_code == 200
            message = response.json()[0]
            assert message["createSurface"]["dataModel"]["master"] == 0.75
            assert message["createSurface"]["dataModel"]["mix"] == 0.5
            assert client.get("/api/a2ui/spatializer").json() == [message]
        observed.result()


def test_weaver_live_updates_all_projections_from_either_write_path(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        with client.websocket_connect("ws://127.0.0.1/api/a2ui/weaver/live") as web:
            with client.websocket_connect("ws://127.0.0.1/api/a2ui/weaver/live") as other:
                initial = web.receive_json()
                assert other.receive_json() == initial
                revision = initial[0]["createSurface"]["dataModel"]["revision"]

                assert action(client, "setMaster", "apply_master", revision, master=0.42).status_code == 200
                for projection in (web, other):
                    update = projection.receive_json()[0]["updateDataModel"]["value"]
                    assert update["master"] == 0.42
                    assert update["revision"] == revision + 1

                preset = client.get("/api/state").json()["preset"]
                response = client.put("/api/configuration", json={
                    "expected_revision": revision + 1, "preset": {**preset, "master": 0.56},
                })
                assert response.status_code == 200
                for projection in (other, web):
                    update = projection.receive_json()[0]["updateDataModel"]["value"]
                    assert update["master"] == 0.56
                    assert update["revision"] == revision + 2
