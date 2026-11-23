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
