from fastapi.testclient import TestClient
import pytest

from harmonic_weaver.lab.app import create_app


def action(client, name, component, revision, *, projection="weaver", **context):
    target = client.get("/api/lab/controls").json()["session_id"]
    return client.post(f"/api/a2ui/{projection}/actions", json={
        "version": "1.0",
        "action": {
            "name": name, "surfaceId": projection, "sourceComponentId": component,
            "timestamp": "2026-11-23T00:00:00Z",
            "context": {"sessionId": target, "revision": revision, **context},
        },
    })


def data(response):
    return response.json()[0]["updateDataModel"]["value"]

def test_shaper_mixer_shares_weaver_state_and_limits_its_actions(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        with (
            client.websocket_connect("ws://127.0.0.1/api/a2ui/weaver/live") as weaver,
            client.websocket_connect("ws://127.0.0.1/api/a2ui/shaper/live") as shaper,
        ):
            w = weaver.receive_json()[0]["createSurface"]["dataModel"]
            s = shaper.receive_json()[0]["createSurface"]["dataModel"]
            assert s["sessionId"] == w["sessionId"]
            assert s["revision"] == w["revision"]
            assert "master" not in s and "video" not in s
            revision = s["revision"]
            assert action(client, "setMaster", "apply_master", revision,
                          projection="shaper", master=.2).status_code == 422
            result = action(client, "setVoiceSwitch", "solo_2", revision,
                            projection="shaper", voice=2, control="solo", enabled=True)
            assert result.status_code == 200
            assert result.json()[0]["updateDataModel"]["surfaceId"] == "shaper"
            for viewer in (weaver, shaper):
                assert viewer.receive_json()[0]["updateDataModel"]["value"]["voices"]["voice_2"]["solo"] is True
            assert action(client, "setOutputGain", "apply_output", revision,
                          projection="shaper", gain=.7).status_code == 409
            result = action(client, "setOutputGain", "apply_output", revision + 1, gain=.7)
            assert result.status_code == 200
            assert shaper.receive_json()[0]["updateDataModel"]["value"]["outputGain"] == .7
            assert client.get("/api/lab/controls").json()["output_gain"] == .7


def test_shaper_output_uses_the_owned_engine_and_refuses_stale_settings(tmp_path):
    from types import SimpleNamespace
    from harmonic_weaver.lab.runtime import LaboratoryRuntime
    from harmonic_weaver.lab.store import SessionStore

    engine = "a"*32
    settings = {"revision": 0, "device": None, "requested_sample_rate": 48000, "sample_rate": 48000,
                "block_size": 1024, "devices":[{"id":2,"name":"Estéreo","hostapi":"JACK"}]}
    writes = []
    def configure(body=None):
        if body is not None:
            writes.append(body)
            settings.update(revision=1, device=body["device"],
                            requested_sample_rate=body["sample_rate"], block_size=body["block_size"])
        return settings.copy()

    def read_audio():
        return {"shaper":{"applied_revision":0,"applied_to_current_frame":True,"telemetry_valid":True},
                "voice_frame":{"audio_health":{"engine_id":engine}}}

    store = SessionStore(tmp_path)
    audio = SimpleNamespace(snapshot=read_audio, output_settings=configure, close=lambda:None)
    runtime = LaboratoryRuntime(store, audio=audio, camera=SimpleNamespace(close=lambda:None))
    runtime.start = lambda:None
    app = create_app(tmp_path, store=store, runtime=runtime)
    route = "/api/a2ui/shaper"
    try:
        with TestClient(app, base_url="http://127.0.0.1") as client:
            def surface():
                return client.get(route).json()[0]["createSurface"]

            before = surface()
            assert "Mezcla confirmada" in str(before)
            menu = next(node for node in before["components"] if node["id"]=="shaper_device")
            device = menu["options"][1]["value"]
            context = {"sessionId":store.state.session_id,"sourceRevision":0,"engine":engine,"outputRevision":0,
                       "device":[device],"rate":"96000","blockSize":["256"]}
            def send(**changes):
                return client.post(route+"/actions",json={"version":"1.0","action":{
                    "name":"setShaperOutput","surfaceId":"shaper","sourceComponentId":"apply_shaper_device",
                    "timestamp":"2026-11-27T00:00:00Z","context":{**context,**changes}}})

            runtime.transport.play(True)
            assert all(node["id"]!="apply_shaper_device" for node in surface()["components"])
            assert send().status_code==422
            runtime.transport.play(False)
            assert send(engine="b"*32).status_code==409
            assert send(device=["device-2-"+"0"*16]).status_code==409
            assert not writes
            assert send().status_code==200
            assert writes==[{"expected_revision":0,"device":2,"sample_rate":96000,"block_size":256}]
            current=surface()
            assert current["dataModel"]["outputRevision"]==1
            assert "48000 Hz" in str(current) and "256 muestras" in str(current)
            assert send().status_code==409
            assert len(writes)==1
            assert client.get("/api/state").json()["session"]["desired_revision"]==0
    finally:
        store.close()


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


def test_preset_library_shares_native_choices_and_saves_a_copy(tmp_path):
    from harmonic_weaver.lab.contracts import Preset

    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        saved = Preset(name="Ensayo", master=.45)
        assert client.post("/api/presets", json=saved.model_dump()).status_code == 200

        def view():
            return client.get("/api/a2ui/weaver").json()[0]["createSurface"]

        def send(operation, component, revision, **context):
            session = client.get("/api/lab/controls").json()["session_id"]
            return client.post("/api/a2ui/weaver/actions", json={"version": "1.0", "action": {
                "name": operation, "sourceComponentId": component, "surfaceId": "weaver",
                "timestamp": "2026-11-27T00:00:00Z",
                "context": {"sessionId": session, "revision": revision, "sourceRevision": -1,
                            "personId": "", "calibrationId": "", **context}}})

        def selection():
            picker = next(item for item in view()["components"] if item["id"] == "preset_choice")
            return [entry["value"] for entry in picker["options"] if entry["label"] == "Ensayo"]

        previous = selection()
        changed = saved.model_copy(update={"master": .32})
        assert client.post("/api/presets?overwrite=true", json=changed.model_dump()).status_code == 200
        revision = view()["dataModel"]["revision"]
        assert send("applySavedPreset", "apply_saved_preset", revision, selection=previous, policy=["auto"]).status_code == 409
        applied = send("applySavedPreset", "apply_saved_preset", revision, selection=selection(), policy=["auto"])
        assert applied.status_code == 200
        shaper = client.get("/api/a2ui/shaper").json()[0]["createSurface"]["dataModel"]
        assert shaper["preset"] == "Ensayo"
        assert client.get("/api/state").json()["preset"]["master"] == .32

        assert send("savePresetCopy", "save_preset_copy", revision, name="Copia").status_code == 409
        assert send("savePresetCopy", "save_preset_copy", revision + 1, name="Copia").status_code == 200
        assert send("savePresetCopy", "save_preset_copy", revision + 1, name="Copia").status_code == 422
        copies = client.get("/api/presets").json()
        assert {preset["name"] for preset in copies} == {"Ensayo", "Copia"}
        copy, = (preset for preset in copies if preset["name"] == "Copia")
        assert copy["id"] != saved.id and copy["master"] == .32
        assert view()["dataModel"]["preset"] == "Ensayo"
        assert {row["name"] for row in client.get("/api/lab/controls").json()["saved_presets"]} == {"Ensayo", "Copia"}

        current_selection = selection()
        assert action(client, "setMaster", "apply_master", revision + 1, master=.54).status_code == 200
        current_revision = revision + 2
        assert send("replaceSavedPreset", "replace_saved_preset", revision + 1, selection=current_selection).status_code == 409
        assert send("replaceSavedPreset", "replace_saved_preset", current_revision, selection=previous).status_code == 409
        assert send("replaceSavedPreset", "replace_saved_preset", current_revision, selection=current_selection).status_code == 200
        assert send("replaceSavedPreset", "replace_saved_preset", current_revision, selection=current_selection).status_code == 409
        updated = client.get(f"/api/presets/{saved.id}").json()
        assert (updated["master"], updated["name"], updated["id"]) == (.54, "Ensayo", saved.id)
        assert view()["dataModel"]["revision"] == current_revision

        edition = "/".join(selection()[0].split(":"))
        files = "/api/a2ui/weaver/preset-file"
        exported = client.get(f"{files}/{edition}")
        assert exported.json() == updated and exported.headers["content-disposition"].startswith("attachment;")
        assert client.get(f"{files}/" + "/".join(current_selection[0].split(":"))).status_code == 409
        session = view()["dataModel"]["sessionId"]
        payload = {**exported.json(), "name": "Importado", "master": .18}
        assert client.post(files, params={"session_id":"stale"}, json=payload).status_code == 409
        assert client.post(files, params={"session_id":session}, json=payload).status_code == 201
        assert client.post(files, params={"session_id":session}, json=payload).status_code == 422
        assert client.post(files, params={"session_id":session}, json={**payload, "master":9}).status_code == 422
        assert client.post(files, params={"session_id":session}, content=b"x"*(256*1024+1),
                           headers={"Content-Type":"application/json"}).status_code == 413
        imported, = (row for row in client.get("/api/presets").json() if row["name"]=="Importado")
        assert imported["id"] != saved.id and imported["master"] == .18
        assert client.get("/api/state").json()["preset"]["master"] == .54


def test_weaver_macros_and_performance_use_the_same_revision_and_native_mapping(tmp_path):
    from harmonic_weaver.lab.contracts import Macro, MacroTarget, Preset

    ident = "performance-intensity-with-a-long-stable-id"
    preset = Preset(macros=[Macro(id=ident, label="Intensidad", value=.7, targets=[
        MacroTarget(path="master", minimum=0., maximum=1.),
        MacroTarget(path="expression", minimum=0., maximum=5.),
    ])])
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        assert client.put("/api/configuration", json={"preset": preset.model_dump(), "expected_revision": 0}).status_code == 200
        with client.websocket_connect("ws://127.0.0.1/api/a2ui/weaver/live") as second:
            view = second.receive_json()[0]["createSurface"]
            assert view["dataModel"]["macros"][ident] == .7
            assert action(client, "applyMacro", "apply_macro_other", 1, macroId=ident, value=.4).status_code == 422
            changed = action(client, "applyMacro", "apply_macro_" + ident, 1, macroId=ident, value=.4)
            assert changed.status_code == 200
            streamed = second.receive_json()[0]["updateDataModel"]["value"]
            assert streamed["macros"][ident] == .4
            assert streamed["master"] == .4 and streamed["performance"]["expression"] == 2.
            assert action(client, "applyMacro", "apply_macro_" + ident, 1, macroId=ident, value=.8).status_code == 409
            native = client.post(f"/api/macros/{ident}", json={"expected_revision": 2, "value": .2})
            assert native.status_code == 200
            assert second.receive_json()[0]["updateDataModel"]["value"]["master"] == .2
            assert action(client, "setPerformanceControl", "apply_transient_mix", 3,
                          control="transient_mix", value=2).status_code == 422
            changed = action(client, "setPerformanceControl", "apply_transient_mix", 3,
                             control="transient_mix", value=.35)
            assert changed.status_code == 200
            assert second.receive_json()[0]["updateDataModel"]["value"]["performance"]["transient_mix"] == .35
            assert client.get("/api/lab/controls").json()["performance"]["transient_mix"] == .35

            with client.websocket_connect("ws://127.0.0.1/api/a2ui/shaper/live") as shaper:
                assert shaper.receive_json()[0]["createSurface"]["dataModel"]["fundamentalHz"] == 40.4
                assert action(client, "setPerformanceControl", "apply_fundamental_hz", 4,
                              control="fundamental_hz", value=441).status_code == 422
                assert action(client, "setPerformanceControl", "apply_fundamental_hz", 4,
                              control="fundamental_hz", value=44.4).status_code == 200
                assert shaper.receive_json()[0]["updateDataModel"]["value"]["fundamentalHz"] == 44.4
                assert second.receive_json()[0]["updateDataModel"]["value"]["performance"]["fundamental_hz"] == 44.4
                assert action(client, "setPerformanceControl", "apply_release_ms", 4,
                              control="release_ms", value=250).status_code == 409
            for revision, control, value in [(5, "release_ms", 250), (6, "transient_decay_s", .37),
                                             (7, "expression_window_s", .23)]:
                assert action(client, "setPerformanceControl", "apply_" + control, revision,
                              control=control, value=value).status_code == 200
                assert second.receive_json()[0]["updateDataModel"]["value"]["performance"][control] == value
            assert action(client, "setPauseBehavior", "apply_pause_behavior", 8, behavior=["silence"]).status_code == 200
            assert second.receive_json()[0]["updateDataModel"]["value"]["pauseBehavior"] == ["silence"]
            state = client.get("/api/state").json()["preset"]
            assert {key: state[key] for key in ("fundamental_hz", "release_ms", "transient_decay_s",
                                                "expression_window_s", "pause_behavior")} == {
                "fundamental_hz": 44.4, "release_ms": 250, "transient_decay_s": .37,
                "expression_window_s": .23, "pause_behavior": "silence",
            }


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


def test_gain_input_is_tied_to_the_existing_voice(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        initial = client.get("/api/a2ui/weaver").json()[0]["createSurface"]["dataModel"]
        revision = initial["revision"]
        changed = action(client, "setVoiceGain", "apply_gain_2", revision, voice=2, gain=1.25)
        assert changed.status_code == 200
        assert data(changed)["voices"]["voice_2"]["gain"] == 1.25
        assert client.get("/api/state").json()["preset"]["voices"][1]["gain"] == 1.25
        assert action(client, "setVoiceGain", "apply_gain_2", revision + 1, voice=1, gain=0.0).status_code == 422
        assert action(client, "setVoiceGain", "apply_gain_7", revision + 1, voice=7, gain=0.0).status_code == 422
        assert action(client, "setVoiceGain", "apply_gain_2", revision, voice=2, gain=0.0).status_code == 409


def test_weaver_voice_timbre_uses_verified_voice_and_preset_revision(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        with client.websocket_connect("ws://127.0.0.1/api/a2ui/weaver/live") as peer:
            view = peer.receive_json()[0]["createSurface"]
            revision = view["dataModel"]["revision"]
            first = view["dataModel"]["voiceTimbre"]["voice_timbre_1"]
            fields = dict(voice=2, ratio="2,25", detune=.2, phase_deg=90, pan=-.35, shape=.6)
            assert action(client, "setVoiceTimbre", "apply_voice_timbre_1", revision, **fields).status_code == 422
            assert action(client, "setVoiceTimbre", "apply_voice_timbre_2", revision,
                          **{**fields, "ratio": "nan"}).status_code == 422
            assert action(client, "setVoiceTimbre", "apply_voice_timbre_2", revision,
                          **{**fields, "shape": 1.1}).status_code == 422
            result = action(client, "setVoiceTimbre", "apply_voice_timbre_2", revision, **fields)
            assert result.status_code == 200, result.text
            model = peer.receive_json()[0]["updateDataModel"]["value"]["voiceTimbre"]
            assert model["voice_timbre_2"] == {
                "ratio": "2.25", "detune": .2, "phase_deg": 90, "pan": -.35, "shape": .6,
            }
            assert model["voice_timbre_1"] == first
            assert action(client, "setVoiceTimbre", "apply_voice_timbre_2", revision, **fields).status_code == 409
            voice = client.get("/api/state").json()["preset"]["voices"][1]
            assert (voice["ratio"], voice["detune"], voice["phase_deg"], voice["pan"], voice["shape"]) == (
                2.25, .2, 90, -.35, .6,
            )


def test_weaver_movement_controls_share_the_preset_and_validate_zone_and_pose(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        with client.websocket_connect("ws://127.0.0.1/api/a2ui/weaver/live") as peer:
            initial = peer.receive_json()[0]["createSurface"]["dataModel"]
            revision = initial["revision"]
            response = initial["movementResponse"]
            settings = {key: value for key, value in response.items() if key != "zones"}
            assert action(client, "setMovementResponse", "apply_movement_response", revision,
                          settings=response).status_code == 422
            assert action(client, "setMovementResponse", "apply_movement_response", revision,
                          settings={**settings, "attack_ms": 140, "pluck_enabled": False}).status_code == 200
            current = peer.receive_json()[0]["updateDataModel"]["value"]["movementResponse"]
            assert current == {**response, "attack_ms": 140, "pluck_enabled": False}
            zone = {**response["zones"][1], "sensitivity": 3}
            assert action(client, "setZoneResponse", "apply_movement_zone_1", revision + 1,
                          zone=2, settings=zone).status_code == 422
            assert action(client, "setZoneResponse", "apply_movement_zone_2", revision,
                          zone=2, settings=zone).status_code == 409
            assert action(client, "setZoneResponse", "apply_movement_zone_2", revision + 1,
                          zone=2, settings=zone).status_code == 200
            updated = peer.receive_json()[0]["updateDataModel"]["value"]["movementResponse"]
            assert updated["zones"] == [response["zones"][0], zone, *response["zones"][2:]]
            desired = dict(mode=["pose"], enabled=True, smoothing_s=.2, closed_ratio=1.4, open_ratio=3.1)
            assert action(client, "setBodyVolume", "apply_body_volume", revision + 2,
                          **{**desired, "open_ratio": 1}).status_code == 422
            assert action(client, "setBodyVolume", "apply_body_volume", revision + 2, **desired).status_code == 200
            volume = {**desired, "mode": "pose"}
            assert peer.receive_json()[0]["updateDataModel"]["value"]["bodyVolume"] == volume
            preset = client.get("/api/state").json()["preset"]
            assert preset["body_volume"] == volume and preset["response"] == updated


def test_video_transport_is_shared_and_rejects_stale_source(tmp_path):
    from pathlib import Path
    from time import sleep

    from harmonic_weaver.lab.contracts import Joint, MotionFrame, Person, PerceptionSettings
    from harmonic_weaver.lab.media import VideoLibrary, VideoJob
    from harmonic_weaver.lab.routing import PreparedRoutes
    from harmonic_weaver.lab.runtime import LaboratoryRuntime
    from harmonic_weaver.lab.store import SessionStore

    class InactiveAudio:
        def start(self):
            pass

        def close(self):
            pass

        def submit(self, targets, revision):
            pass

        def snapshot(self):
            return {"shaper": {"applied_revision": -1, "audio_disabled": True}}

    class TestCamera:
        active = False

        def start(self, index, settings):
            self.active = True

        def close(self):
            self.active = False

        def snapshot(self):
            return {}

        def latest(self):
            return None

    store = SessionStore(tmp_path, prepare=PreparedRoutes)
    library = VideoLibrary(tmp_path)
    job = VideoJob("example", Path("fixture.mp4"), PerceptionSettings(checkpoint="not-used"),
                   status="ready", generation="generation-1", duration_s=60, media_id="video-fixture",
                   cache_key="tracking-fixture", person_ids=["body-a","body-b"])
    library.jobs[job.id] = job
    joints = [Joint(index=index, position=[x, y], confidence=1, state="observed")
              for index, x, y in [(5, .2, .3), (6, .4, .3), (11, .2, .7), (12, .4, .7)]]
    frame = MotionFrame(source_id="video-fixture", stream_id="tracking-fixture", sequence=0, source_time_s=0,
                        available_monotonic_s=0, timestamp_origin="synthetic", width=640, height=480,
                        persons=[Person(person_id=name, joints=joints) for name in job.person_ids])
    library.frame_at = lambda job_id, position: frame
    runtime = LaboratoryRuntime(store, library=library, camera=TestCamera(), audio=InactiveAudio())
    runtime.kind, runtime.job_id = "video", job.id
    app = create_app(tmp_path, store=store, runtime=runtime)

    def play(client, video):
        return client.post("/api/a2ui/harmocap/actions", json={
            "version": "1.0",
            "action": {
                "name": "setVideoPlaying", "surfaceId": "harmocap", "sourceComponentId": "toggle_video",
                "timestamp": "2026-11-23T00:00:00Z",
                "context": {"sessionId": store.state.session_id,
                            "jobId": video["jobId"], "generation": video["generation"],
                            "epoch": video["epoch"], "playing": not video["playing"]},
            },
        })

    try:
        with TestClient(app, base_url="http://127.0.0.1") as client:
            with client.websocket_connect("ws://127.0.0.1/api/a2ui/weaver/live") as other:
                initial = other.receive_json()[0]["createSurface"]["dataModel"]
                assert not initial["video"]["playing"]
                assert play(client, {**initial["video"], "generation": "earlier"}).status_code == 409
                assert not runtime.transport.playing
                assert play(client, initial["video"]).status_code == 200
                messages = other.receive_json()
                updates = [message["updateDataModel"]["value"] for message in messages
                           if message.get("updateDataModel", {}).get("path") == "/video"]
                assert updates[0]["playing"]
                assert play(client, initial["video"]).status_code == 409
                assert runtime.transport.playing
                assert client.post("/api/transport", json={"playing": False}).status_code == 200
                assert not runtime.transport.playing
                current = client.get("/api/lab/controls").json()
                target = {k:current["video"][k] for k in ("job_id","generation","epoch")}
                target["session_id"] = current["session_id"]
                seek = {"action":"seekVideo",**target,"position_s":12.5}
                assert client.post("/api/lab/controls",json={**seek,"position_s":75}).status_code == 422
                assert client.post("/api/lab/controls",json=seek).status_code == 200
                assert runtime.transport.position() == 12.5
                assert client.post("/api/lab/controls",json=seek).status_code == 409
                current = client.get("/api/a2ui/weaver").json()[0]["createSurface"]["dataModel"]["video"]
                envelope={"version":"1.0","action":{"name":"selectVideoPerson","surfaceId":"weaver",
                    "sourceComponentId":"apply_person","timestamp":"2026-11-23T00:00:00Z",
                    "context":{"sessionId":target["session_id"],"jobId":current["jobId"],
                        "generation":current["generation"],"epoch":current["epoch"],
                        "person":["body-b"],"previousPersonId":current["personId"]}}}
                selected=client.post("/api/a2ui/weaver/actions",json=envelope)
                assert selected.status_code == 200
                assert data(selected)["video"]["person"] == ["body-b"]
                assert store.source_selection("video-fixture")["person_id"] == "body-b"
                assert client.post("/api/a2ui/weaver/actions",json=envelope).status_code == 409

            for _ in range(40):
                if client.get("/api/lab/controls").json()["video"]["can_calibrate"]:
                    break
                sleep(.05)
            else:
                pytest.fail("The runtime did not observe the selected person at the new transport position")
            with client.websocket_connect("ws://127.0.0.1/api/a2ui/harmocap/live") as tracking:
                view = tracking.receive_json()[0]["createSurface"]
                assert view["dataModel"]["sourceStatus"] == "Seguimiento de video listo"
                assert not {"motion_frame", "torso_scale", "path"}.intersection(view["dataModel"])
                video = view["dataModel"]["video"]
                assert video["personId"] == "body-b"
                command = {"version": "1.0", "action": {"name": "calibrateVideo", "surfaceId": "harmocap",
                    "sourceComponentId": "calibrate_video", "timestamp": "2026-11-23T00:00:00Z",
                    "context": {"sessionId": store.state.session_id, "jobId": video["jobId"],
                                "generation": video["generation"], "epoch": video["epoch"],
                                "personId": "body-b", "previousCalibrationId": ""}}}
                calibrated = client.post("/api/a2ui/harmocap/actions", json=command)
                assert calibrated.status_code == 200, calibrated.text
                assert client.post("/api/a2ui/harmocap/actions", json=command).status_code == 409
                update = tracking.receive_json()
                components = next(m["updateComponents"]["components"] for m in update if "updateComponents" in m)
                assert any(item.get("text") == "Persona calibrada para este video" for item in components)
                native = client.get("/api/lab/controls").json()["video"]
                assert native["calibrated"]
                assert native["calibration_id"] == runtime.calibration.id

            alternate = VideoJob("second", tmp_path / "private" / "ensayo.mp4", job.settings,
                                 status="ready", generation="generation-2", duration_s=30,
                                 media_id="second-media", cache_key="second-tracking")
            library.jobs[alternate.id] = alternate
            view_response = client.get("/api/a2ui/harmocap")
            assert str(alternate.path.parent) not in view_response.text
            view = view_response.json()[0]["createSurface"]
            picker = next(c for c in view["components"] if c["id"] == "tracked_source")
            assert picker["options"] == [{"label": "fixture.mp4", "value": job.id},
                                         {"label": "ensayo.mp4", "value": alternate.id}]
            command = {"version": "1.0", "action": {"name": "selectTrackedSource", "surfaceId": "harmocap",
                "sourceComponentId": "apply_source", "timestamp": "2026-11-23T00:00:00Z",
                "context": {"sessionId": store.state.session_id, "sourceRevision": view["dataModel"]["sourceRevision"],
                            "selectedJob": [alternate.id]}}}
            assert client.post("/api/a2ui/harmocap/actions", json=command).status_code == 200
            assert client.post("/api/a2ui/harmocap/actions", json=command).status_code == 409
            assert client.get("/api/a2ui/weaver").json()[0]["createSurface"]["dataModel"]["video"]["jobId"] == alternate.id
            assert client.get("/api/state").json()["source"]["job"]["id"] == alternate.id
            assert store.last_video()["path"] == str(alternate.path)
            assert not runtime.transport.playing and alternate.thread is None

            runtime.open_camera(0, job.settings)
            context = command["action"]["context"]
            context["sourceRevision"] = client.get("/api/lab/controls").json()["source_revision"]
            assert client.post("/api/a2ui/harmocap/actions", json=command).status_code == 422
            assert runtime.camera.active
            camera_view = client.get("/api/a2ui/harmocap").json()[0]["createSurface"]
            assert all(c["id"] != "tracked_source" for c in camera_view["components"])
    finally:
        store.close()


@pytest.mark.parametrize("browser_staged", [False, True])
def test_harmocap_prepares_only_staged_video_and_leaves_source_unselected(tmp_path, monkeypatch, browser_staged):
    from harmonic_weaver.lab.contracts import PerceptionSettings
    from harmonic_weaver.lab.media import VideoLibrary
    from harmonic_weaver.lab.runtime import LaboratoryRuntime
    from harmonic_weaver.lab.store import SessionStore
    from tests.test_lab_media import FakeWorker

    store = SessionStore(tmp_path)
    library = VideoLibrary(tmp_path, worker_factory=FakeWorker)
    runtime = LaboratoryRuntime(store, library=library)
    monkeypatch.setattr(runtime, "start", lambda: None)
    model = tmp_path / "checkpoint.pt"
    model.write_bytes(b"model")
    settings = PerceptionSettings(checkpoint=str(model))
    inbox = tmp_path / "video-inbox"
    inbox.mkdir()
    source_dir = inbox / "browser" if browser_staged else inbox
    source_dir.mkdir(exist_ok=True)
    video = source_dir / "guitar test.mp4"
    video.write_bytes(b"first")
    (inbox / "elsewhere.mp4").symlink_to(model)
    (inbox / "notes.txt").write_text("Private")
    app = create_app(tmp_path, store=store, runtime=runtime, perception=settings)

    with TestClient(app, base_url="http://127.0.0.1") as client:
        native = "/api/lab/controls"
        surface = "/api/a2ui/harmocap"
        with client.websocket_connect("ws://127.0.0.1" + surface + "/live") as other:
            initial = other.receive_json()[0]["createSurface"]
            picker = next(c for c in initial["components"] if c["id"] == "inbox_video")
            assert [item["label"] for item in picker["options"]] == [video.name]
            assert str(tmp_path) not in str(initial)
            previous = initial["dataModel"]["inboxVideo"][0]
            video.write_bytes(b"replaced")
            command = {"action": "prepareInboxVideo", "session_id": store.state.session_id,
                       "source_revision": 0, "previous_job_id": None, "media_id": previous}
            assert client.post(native, json=command).status_code == 409
            assert library.jobs == {}
            selected = client.get(native).json()["video_preparation"]["choices"][0]["id"]
            action = {"name": "prepareInboxVideo", "sourceComponentId": "prepare_inbox_video",
                      "surfaceId": "harmocap", "timestamp": "2026-11-27T00:00:00Z",
                      "context": {"sessionId": store.state.session_id, "sourceRevision": 0,
                                  "previousJobId": "", "inboxVideo": [selected]}}
            assert client.post(surface + "/actions", json={"version": "1.0", "action": action}).status_code == 200
            job_id = next(iter(library.jobs))
            library.jobs[job_id].thread.join(timeout=3)
            assert library.snapshot(job_id)["status"] == "ready"
            for _ in range(3):
                changes = other.receive_json()
                if "Seguimiento listo para usar" in str(changes):
                    break
            assert "Seguimiento listo para usar" in str(changes)
            assert runtime.kind is None
            assert runtime.source_revision == 0
            assert client.post(native, json={**command, "media_id": selected}).status_code == 409
            assert client.post(native, json={"action": "cancelInboxVideo", "session_id": store.state.session_id,
                                             "job_id": "1" * 32}).status_code == 409
            result = client.post(native, json={"action": "selectTrackedSource", "session_id": store.state.session_id,
                                               "job_id": job_id, "source_revision": 0})
            assert result.status_code == 200
            assert runtime.job_id == job_id and not runtime.transport.playing
            prepared = client.get(surface).json()[0]["createSurface"]["dataModel"]["videoPreview"]
            assert prepared == {"sessionId": store.state.session_id, "jobId": job_id,
                                "generation": library.snapshot(job_id)["generation"],
                                "epoch": runtime.transport.epoch, "position": 0, "playing": False}
            preview = surface + "/preview/" + "/".join(prepared[key] for key in ("sessionId", "jobId", "generation"))
            ranged = client.get(preview, headers={"Range": "bytes=1-3"})
            assert ranged.status_code == 206 and ranged.content == b"epl"
            assert ranged.headers["cache-control"] == "private, no-store"
            assert client.get(preview + "0").status_code == 404
            video.write_bytes(b"changed!")
            assert client.get(preview).status_code == 404
            assert "videoPreview" not in client.get(surface).json()[0]["createSurface"]["dataModel"]

    store.close()


def test_harmocap_browser_stages_video_without_switching_source(tmp_path, monkeypatch):
    from harmonic_weaver.lab.contracts import PerceptionSettings
    from harmonic_weaver.lab.media import VideoLibrary
    from harmonic_weaver.lab.runtime import LaboratoryRuntime
    from harmonic_weaver.lab.store import SessionStore

    store = SessionStore(tmp_path)
    library = VideoLibrary(tmp_path)
    runtime = LaboratoryRuntime(store, library=library)
    monkeypatch.setattr(runtime, "start", lambda: None)
    settings = PerceptionSettings(checkpoint=str(tmp_path / "checkpoint.pt"))
    app = create_app(tmp_path, store=store, runtime=runtime, perception=settings)
    surface = "/api/a2ui/harmocap"
    with TestClient(app, base_url="http://127.0.0.1") as client:
        params = {"session_id": store.state.session_id, "source_revision": 0, "name": "Ensayo.mp4"}
        headers = {"Content-Type": "application/octet-stream", "X-HarMoCAP-Upload": "stage-video-v1"}
        def stage(**kw):
            return client.post(surface + "/staged-video", **{
                "headers": headers, "params": params, "content": b"fixture bytes", **kw,
            })

        assert stage().status_code == 422  # The inbox is opt-in.
        inbox = tmp_path / "video-inbox"
        inbox.mkdir()
        assert stage(headers={"Origin": "https://outside.example", **headers}).status_code == 403
        assert stage(headers={"Content-Type": "application/octet-stream"}).status_code == 415
        assert stage(params={**params, "name": "../Ensayo.mp4"}).status_code == 422
        assert stage(params={**params, "source_revision": 7}).status_code == 409
        assert stage(headers={**headers, "Content-Length": str(512 * 1024**2 + 1)}).status_code == 413
        assert stage(headers={**headers, "Content-Length": "17"}).status_code == 400
        assert list((inbox / "browser").iterdir()) == []
        response = stage()
        assert response.status_code == 201
        assert response.json() == {"status": "staged"}
        assert stage(content=b"other").status_code == 422
        assert (inbox / "browser" / params["name"]).read_bytes() == b"fixture bytes"
        assert len(list((inbox / "browser").iterdir())) == 1
        projected = client.get(surface).json()[0]["createSurface"]
        picker = next(item for item in projected["components"] if item["id"] == "inbox_video")
        assert len(picker["options"]) == 1 and picker["options"][0]["label"] == "Ensayo.mp4"
        assert str(tmp_path) not in str(projected)
        assert runtime.kind is None and runtime.source_revision == 0 and not library.jobs
    store.close()


def test_harmocap_host_camera_shares_device_lifecycle_without_exposing_frames(tmp_path, monkeypatch):
    from contextlib import closing
    from harmonic_weaver.lab.capture import CaptureSession
    from harmonic_weaver.lab.contracts import Joint, MotionFrame, Person, PerceptionSettings
    from harmonic_weaver.lab.routing import PreparedRoutes
    from harmonic_weaver.lab.runtime import LaboratoryRuntime
    from harmonic_weaver.lab.store import SessionStore

    device = "cam-" + "a" * 32
    row = {"id": device, "label": "Cámara de prueba", "index": 1,
           "available": True, "_path": "/private/fake-camera"}

    class Inventory:
        def snapshot(self):
            return {"supported": True, "cameras": [row]}

        def resolve(self, identifier):
            if identifier != device:
                raise ValueError("La cámara ya no está conectada.")
            return row

    class Camera:
        active = {}
        starts = 0
        frame = None

        def start(self, index, settings, *, device_path=None, device_id=None):
            assert device_path == (row["_path"] if device_id else None)
            self.starts += 1
            self.active = {"status": "warming", "device_id": device_id, "index": index,
                           "stream_id": f"test-stream-{self.starts}",
                           "rotation_degrees": settings.camera_rotation_degrees, "perception": settings.model_dump()}

        def close(self):
            self.active = {}
            self.frame = None

        def latest(self):
            return self.frame

        def snapshot(self):
            return self.active.copy()

    class Silence:
        def start(self):
            pass

        def close(self):
            pass

        def submit(self, targets, revision):
            pass

        def snapshot(self):
            return {"shaper": {"applied_revision": -1, "audio_disabled": True}}

    camera = Camera()
    timestamp = 100.0
    settings = PerceptionSettings(checkpoint="/private/fixture.pt")
    with closing(SessionStore(tmp_path, prepare=PreparedRoutes)) as store:
        runtime = LaboratoryRuntime(store, camera=camera, audio=Silence(), clock=lambda: timestamp)
        app = create_app(tmp_path, store=store, runtime=runtime, perception=settings)
        app.state.camera_devices = Inventory()
        with TestClient(app, base_url="http://127.0.0.1") as client:
            def view():
                response = client.get("/api/a2ui/harmocap")
                assert "/private/" not in response.text
                return response.json()[0]["createSurface"]

            def send(name, component, revision, *, surface="harmocap", **context):
                target = {"sessionId": store.state.session_id, **context}
                if revision is not None:
                    target["sourceRevision"] = revision
                return client.post(f"/api/a2ui/{surface}/actions", json={"version": "1.0", "action": {
                    "name": name, "surfaceId": surface, "sourceComponentId": component,
                    "timestamp": "2026-11-27T00:00:00Z",
                    "context": target,
                }})

            initial = view()["dataModel"]
            assert initial["cameraDevice"] == [device]
            assert camera.starts == 0
            target = dict(device=[device], rotation=["90"])
            assert send("startHostCamera", "start_camera", initial["sourceRevision"], **target).status_code == 200
            assert send("startHostCamera", "start_camera", initial["sourceRevision"], **target).status_code == 409
            current = view()["dataModel"]
            assert current["cameraRotation"] == ["90"]
            assert "Preparando la cámara" in current["cameraStatus"]
            assert send("startHostCamera", "start_camera", current["sourceRevision"], **target).status_code == 200
            assert camera.starts == 1
            assert client.get("/api/state").json()["source"]["camera"]["rotation_degrees"] == 90
            assert all(c["id"] != "calibrate_live" for c in view()["components"])
            joints = [Joint(index=i, position=[x, y], confidence=1, state="observed")
                      for i, x, y in [(5, .2, .3), (6, .4, .3), (11, .2, .7), (12, .4, .7)]]
            stream = camera.active["stream_id"]
            camera.frame = MotionFrame(source_id="camera-1", stream_id=stream, sequence=0, source_time_s=0,
                available_monotonic_s=timestamp, captured_monotonic_s=timestamp, timestamp_origin="synthetic", width=640,
                height=480, persons=[Person(person_id=person, joints=joints) for person in ["live-a", "live-b"]])
            camera.active["status"] = "ready"
            runtime.tick()
            current = view()["dataModel"]
            assert current["livePerson"] == ["live-a"]
            assert send("selectCameraPerson", "apply_live_person", current["sourceRevision"], streamId=stream,
                        person=["live-b"], previousPersonId="live-a", surface="weaver").status_code == 200
            assert view()["dataModel"]["livePerson"] == ["live-b"]
            calibration = dict(personId="live-b", previousCalibrationId="")
            assert send("calibrateCameraPerson", "calibrate_live", current["sourceRevision"], streamId="old",
                        **calibration).status_code == 409
            assert send("calibrateCameraPerson", "calibrate_live", current["sourceRevision"], streamId=stream,
                        **calibration).status_code == 200
            assert send("calibrateCameraPerson", "calibrate_live", current["sourceRevision"], streamId=stream,
                        **calibration).status_code == 409
            native_tracking = client.get("/api/lab/controls").json()["camera_tracking"]
            assert native_tracking["calibrated"]
            assert client.get("/api/state").json()["calibration"]["person_id"] == "live-b"
            weaver = client.get("/api/a2ui/weaver").json()[0]["createSurface"]["dataModel"]
            assert weaver["liveCalibration"] == "Persona 2 · calibrada"
            assert weaver["livePerson"] == ["live-b"]
            marker = weaver["experienceMarkTarget"]
            assert marker["person_id"] == "live-b"
            with client.websocket_connect("ws://127.0.0.1/api/a2ui/harmocap/live") as peer:
                assert peer.receive_json()[0]["createSurface"]["dataModel"]["experienceMarkCount"] == 0
                assert send("markPerformance", "mark_performance", None, target=marker, surface="weaver").status_code == 200
                update = peer.receive_json()[0]["updateDataModel"]
                assert update["path"] == "/experienceMarkCount" and update["value"] == 1
            marks = client.get("/api/marks/snapshot?category=experience").json()["marks"]
            assert len(marks) == 1
            assert marks[0]["event"]["payload"]["observed_epoch"] == marker["epoch"]
            assert marks[0]["event"]["payload"]["person_id"] == "live-b"
            assert marks[0]["event"]["payload"]["source_id"] == "camera-1"
            assert client.get("/api/lab/controls").json()["experience_marks"]["count"] == 1
            camera.frame = camera.frame.model_copy(update={
                "captured_monotonic_s": timestamp - 5, "available_monotonic_s": timestamp - 5})
            runtime.tick()
            assert send("markPerformance", "mark_performance", None, target=marker, surface="weaver").status_code == 409
            assert view()["dataModel"]["experienceMarkTarget"] is None
            assert all(c["id"] != "calibrate_live" for c in view()["components"])
            assert send("calibrateCameraPerson", "calibrate_live", current["sourceRevision"], streamId=stream,
                        personId="live-b", previousCalibrationId=native_tracking["calibration_id"]).status_code == 409

            camera.active.update(status="error", error="/private/camera-error")
            assert "No se pudo abrir" in view()["dataModel"]["cameraStatus"]

            with monkeypatch.context() as guard:
                guard.setattr(CaptureSession, "recording_active", lambda self: True)
                assert send("stopHostCamera", "stop_camera", current["sourceRevision"]).status_code == 422
                assert camera.active
                assert all(c["id"] != "stop_camera" for c in view()["components"])
            result = client.post("/api/lab/controls", json={"action": "stopHostCamera",
                "session_id": store.state.session_id, "source_revision": current["sourceRevision"]})
            assert result.status_code == 200 and result.json()["host_camera"]["status"] == "idle"
            assert not camera.active
            assert view()["dataModel"]["cameraStatus"] == "Cámara del equipo apagada"

            manual = dict(rotation=["270"], index=2)
            current = view()["dataModel"]
            revision = current["sourceRevision"]
            assert send("startIndexedCamera", "start_camera", revision, **manual).status_code == 422
            for bad_index in (-1, 33, 1.5, "2", True):
                assert send("startIndexedCamera", "start_indexed_camera", revision,
                            **{**manual, "index": bad_index}).status_code == 422
            with monkeypatch.context() as guard:
                guard.setattr(CaptureSession, "recording_active", lambda self: True)
                assert send("startIndexedCamera", "start_indexed_camera", revision, **manual).status_code == 422
                assert all(c["id"] != "start_indexed_camera" for c in view()["components"])
            assert camera.starts == 1
            assert send("startIndexedCamera", "start_indexed_camera", revision, **manual).status_code == 200
            assert send("startIndexedCamera", "start_indexed_camera", revision, **manual).status_code == 409
            current = view()["dataModel"]
            revision = current["sourceRevision"]
            assert current["cameraIndex"] == 2
            assert current["cameraRotation"] == ["270"]
            assert send("startIndexedCamera", "start_indexed_camera", revision, **manual).status_code == 200
            assert camera.starts == 2
            assert send("startIndexedCamera", "start_indexed_camera", revision, **{**manual, "index": 3}).status_code == 200
            assert camera.starts == 3
            native = client.get("/api/state").json()["source"]["camera"]
            assert native["index"] == 3 and native["device_id"] is None and native["rotation_degrees"] == 270
            assert view()["dataModel"]["cameraIndex"] == 3


def test_harmocap_camera_index_is_available_without_named_inventory():
    from harmonic_weaver.lab.a2ui import camera_controls

    data, components = camera_controls({
        "supported": False, "configured": True, "recording": False, "status": "idle",
        "active_device": None, "active_index": None, "rotation": 0, "cameras": [],
    }, {"kind": None})
    assert data["cameraIndex"] == 0
    by_id = {part["id"]:part for part in components}
    assert "start_camera" not in by_id
    assert by_id["start_indexed_camera"]["action"]["event"]["name"] == "startIndexedCamera"


@pytest.mark.parametrize("standalone", [False, True])
def test_spatializer_band_writes_require_opt_in_and_osc_readback(tmp_path, standalone):
    import socket
    from concurrent.futures import ThreadPoolExecutor

    from harmonic_weaver.contract_codec import decode_bundle, encode_bundle, encode_message
    from harmonic_weaver.drivers.spatializer import SPATIALIZER_CONTRACT_ID
    from harmonic_weaver.lab.spatializer_app import create_spatializer_app

    contract = SPATIALIZER_CONTRACT_ID
    address = "/beacon/q/6"
    band_gain = "/beacon/gain/6"
    band_solo = "/beacon/solo/13"
    domain = "/api/lab/spatializer/controls"

    def envelope(*, expected, target):
        return {"version": "1.0", "action": {
            "name": "setSpatializerControl", "surfaceId": "spatializer",
            "sourceComponentId": "apply_q6", "timestamp": "2026-11-23T00:00:00Z",
            "context": {"control": "q6", "stream": "stream", "expected": expected, "target": target},
        }}

    def write(client, expected, target):
        return client.post("/api/a2ui/spatializer/actions", json=envelope(expected=expected, target=target))

    with TestClient(create_app(tmp_path / "read-only"), base_url="http://127.0.0.1") as client:
        assert write(client, 0.25, 0.125).status_code == 403
        assert client.post(domain, json={
            "control": "q6", "stream": "stream", "expected": .25, "target": .125,
        }).status_code == 403

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as engine, ThreadPoolExecutor(1) as worker:
        engine.bind(("127.0.0.1", 0))
        from threading import Event

        engine.settimeout(.1)
        finished = Event()
        writes = []

        def instrument():
            values = {"/beacon/master": 0.75, "/beacon/mix": 0.5, address: 0.25,
                      band_gain: 1.25, band_solo: 0.0, "/beacon/solo/12": 0.5}
            seq = 1
            while not finished.is_set():
                try:
                    packet, peer = engine.recvfrom(4096)
                except socket.timeout:
                    continue
                [(operation, args)] = decode_bundle(packet)
                if operation == "/beacon/hello/request":
                    assert args == []
                    reply = encode_message("/beacon/hello",
                        ["beacon-spatial", "stream", "1.0.0", "test", contract, seq])
                elif operation == "/beacon/state":
                    assert args == [contract]
                    reply = encode_bundle([
                        encode_message("/beacon/state/begin", ["stream", seq, contract]),
                        *(encode_message(field, [value]) for field, value in values.items()),
                        encode_message("/beacon/state/end", ["stream", seq]),
                    ])
                elif operation in {"/beacon/recording/v1/request", "/beacon/recording/v2/request"}:
                    continue  # Legacy recorder status is not implemented by this fixture.
                else:
                    assert operation in {address, band_gain, band_solo}
                    writes.append((operation, args))
                    values[operation] = args[0]
                    seq += 1
                    continue
                engine.sendto(reply, peer)

        observed = worker.submit(instrument)
        try:
            port = engine.getsockname()[1]
            app = (create_spatializer_app(port, writable=True) if standalone else
                   create_app(tmp_path / "write", spatializer_osc_port=port, spatializer_write=True))
            with TestClient(app, base_url="http://127.0.0.1") as client:
                if standalone:
                    assert client.get("/api/a2ui/weaver").status_code == 404
                    assert client.get(domain, headers={"Origin": "https://other.invalid"}).status_code == 403
                assert write(client, 0.25, 0.0).status_code == 422
                assert write(client, 0.5, 0.125).status_code == 409
                response = write(client, 0.25, 0.125)
                assert response.status_code == 200
                projected = response.json()["createSurface"]["dataModel"]["controls"]["q6"]
                assert projected == {"observed": 0.125, "desired": 0.125}
                with client.websocket_connect("ws://127.0.0.1/api/a2ui/spatializer/live") as peer:
                    current = peer.receive_json()[0]["createSurface"]["dataModel"]["controls"]["q6"]
                    assert current == projected
                    state = client.get(domain).json()
                    assert state["controls"]["gain6"] == 1.25
                    action = {"control": "gain6", "stream": state["stream"], "expected": 1.25, "target": 1.5}
                    assert client.post(domain, json={**action, "control": "record"}).status_code == 422
                    written = client.post(domain, json=action)
                    assert written.status_code == 200
                    assert written.json()["controls"]["gain6"] == 1.5
                    updates = peer.receive_json()
                    assert [message["updateDataModel"]["path"] for message in updates] == ["/controls/gain6"]
                    assert updates[0]["updateDataModel"]["value"]["observed"] == 1.5

                    surface = client.get("/api/a2ui/spatializer").json()[0]["createSurface"]
                    assert surface["dataModel"]["controls"]["solo13"]["label"] == "Solo · banda 13"
                    assert "solo12" not in surface["dataModel"]["controls"]
                    solo = next(component for component in surface["components"]
                                if component["id"] == "apply_solo13")
                    assert solo["component"] == "Button"
                    action = {"control": "solo13", "stream": state["stream"], "expected": 0, "target": 1}
                    assert client.post(domain, json={**action, "target": 0.25}).status_code == 422
                    assert client.post(domain, json=action).json()["controls"]["solo13"] == 1
                    update = peer.receive_json()[0]["updateDataModel"]
                    assert update["path"] == "/controls/solo13"
                    assert update["value"] == {"observed": 1, "target": 0, "label": "Quitar solo · banda 13"}
                    assert client.post(domain, json=action).status_code == 409
                    off = envelope(expected=1, target=0)
                    off["action"]["sourceComponentId"] = "apply_solo13"
                    off["action"]["context"]["control"] = "solo13"
                    result = client.post("/api/a2ui/spatializer/actions", json=off)
                    assert result.status_code == 200
                    assert result.json()["createSurface"]["dataModel"]["controls"]["solo13"]["observed"] == 0
                    assert peer.receive_json()[0]["updateDataModel"]["value"]["observed"] == 0
        finally:
            finished.set()
        observed.result()
        assert writes == [(address, [0.125]), (band_gain, [1.5]),
                          (band_solo, [1.0]), (band_solo, [0.0])]


def test_nature_layer_is_confirmed_and_private(tmp_path):
    import socket
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from harmonic_weaver.contract_codec import decode_bundle, encode_bundle, encode_message
    from harmonic_weaver.drivers.spatializer import NATURE_PATH, SPATIALIZER_CONTRACT_ID
    from harmonic_weaver.lab.spatializer_app import create_spatializer_app

    sample = tmp_path / "pond.wav"
    sample.write_bytes(b"test fixture")
    (tmp_path / "elsewhere.wav").symlink_to(sample)
    writes = []
    done = Event()
    contract = SPATIALIZER_CONTRACT_ID
    gain = "/beacon/nature/gain"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as engine, ThreadPoolExecutor(1) as worker:
        engine.bind(("127.0.0.1", 0))
        engine.settimeout(.1)

        def instrument():
            values = {"/beacon/master": .75, "/beacon/mix": .5, gain: 0., NATURE_PATH: ""}
            sequence = 1
            pending = None
            while not done.is_set():
                try:
                    packet, peer = engine.recvfrom(4096)
                except socket.timeout:
                    continue
                [(operation, args)] = decode_bundle(packet)
                if operation == "/beacon/hello/request":
                    engine.sendto(encode_message("/beacon/hello",
                        ["beacon-spatial", "stream", "1.0.0", "test", contract, sequence]), peer)
                elif operation == "/beacon/state":
                    assert args == [contract]
                    engine.sendto(encode_bundle([
                        encode_message("/beacon/state/begin", ["stream", sequence, contract]),
                        *(encode_message(field, [value]) for field, value in values.items()),
                        encode_message("/beacon/state/end", ["stream", sequence]),
                    ]), peer)
                    if pending is not None:
                        values[NATURE_PATH], pending = pending, None
                        sequence += 1
                elif operation in {"/beacon/recording/v1/request", "/beacon/recording/v2/request"}:
                    continue  # Legacy recorder status is not implemented by this fixture.
                else:
                    writes.append((operation, args))
                    if operation == NATURE_PATH:
                        pending = args[0]
                    elif operation == "/beacon/nature/stop":
                        values[NATURE_PATH] = ""
                    elif operation == gain:
                        values[gain] = args[0]
                    else:
                        raise AssertionError(operation)
                    sequence += 1

        observe = worker.submit(instrument)
        port = engine.getsockname()[1]
        domain = "/api/lab/spatializer"
        projection = "/api/a2ui/spatializer"
        try:
            with TestClient(create_spatializer_app(port, writable=False), base_url="http://127.0.0.1") as client:
                layer = client.get(domain + "/controls").json()["nature"]
                assert client.post(domain + "/nature", json={
                    "stream": "stream", "expected": layer["revision"], "sample": [],
                }).status_code == 403
            with TestClient(create_spatializer_app(port, writable=True, sample_root=tmp_path),
                            base_url="http://127.0.0.1") as client:
                state = client.get(domain + "/controls").json()
                choices = state["nature"]["choices"]
                assert [item["label"] for item in choices] == ["pond"]
                assert str(tmp_path) not in str(state)
                choice = choices[0]["id"]
                command = {"stream": "stream", "expected": state["nature"]["revision"], "sample": [choice]}
                with client.websocket_connect("ws://127.0.0.1" + projection + "/live") as peer:
                    peer.receive_json()
                    assert client.post(domain + "/nature", json={**command, "sample":[str(sample)]}).status_code == 422
                    assert client.post(domain + "/nature", json={**command, "sample":["f" * 64]}).status_code == 409
                    response = client.post(projection + "/actions", json={"version": "1.0", "action": {
                        "name": "setSpatializerNature", "surfaceId": "spatializer", "sourceComponentId": "apply_nature_sample",
                        "timestamp": "2026-11-27T00:00:00Z", "context": command}})
                    assert response.status_code == 200
                    assert response.json()["createSurface"]["dataModel"]["sample"] == [choice]
                    assert str(tmp_path) not in response.text
                    assert "Capa natural activa" in str(peer.receive_json())
                    assert client.post(domain + "/nature", json={**command, "sample":[]}).status_code == 409
                    changed = client.post(domain + "/controls", json={
                        "control":"nature","stream":"stream","expected":0.,"target":.25,
                    })
                    assert changed.status_code == 200 and changed.json()["controls"]["nature"] == .25
                    layer = changed.json()["nature"]
                    stopped = client.post(domain + "/nature", json={**command,"expected":layer["revision"],"sample":[]})
                    assert stopped.status_code == 200 and not stopped.json()["nature"]["active"]
        finally:
            done.set()
        observe.result()
    assert writes == [(NATURE_PATH, [str(sample)]), (gain, [.25]), ("/beacon/nature/stop", [])]


def test_spatializer_presets_use_the_confirmed_mix_and_existing_disk_library(tmp_path):
    import json
    import socket
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from harmonic_weaver.contract_codec import decode_bundle, encode_bundle, encode_message
    from harmonic_weaver.drivers.spatializer import SPATIALIZER_CONTRACT_ID, SPATIALIZER_DEFAULT_MIX, NATURE_PATH
    from harmonic_weaver.lab.spatializer_app import create_spatializer_app
    from harmonic_weaver.lab.spatializer_presets import MIX_FIELDS, saved_mix

    contract = SPATIALIZER_CONTRACT_ID
    values = {address: 0 if key.startswith("solo") else .5 for key, (address, _, _) in MIX_FIELDS.items()}
    values[NATURE_PATH] = "/fixture/private-layer.wav"
    document = saved_mix({"values": values})
    document["master"] = 1.1
    document["bands"][5]["q"] = None  # Legacy save, preserve the active filter width.
    document["sensor_mappings"] = {"private_mapping": True}
    preset = tmp_path / "Original.json"
    preset.write_text(json.dumps(document))
    original = preset.read_bytes()
    done = Event()
    writes = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as engine, ThreadPoolExecutor(1) as worker:
        engine.bind(("127.0.0.1", 0))
        engine.settimeout(.1)

        def instrument():
            sequence = 1
            while not done.is_set():
                try:
                    packet, peer = engine.recvfrom(8192)
                except socket.timeout:
                    continue
                commands = decode_bundle(packet)
                message, _ = commands[0]
                if message == "/beacon/hello/request":
                    engine.sendto(encode_message("/beacon/hello",
                        ["beacon-spatial", "stream", "1.0.0", "test", contract, sequence]), peer)
                elif message == "/beacon/state":
                    sequence += 1
                    engine.sendto(encode_bundle([
                        encode_message("/beacon/state/begin", ["stream", sequence, contract]),
                        *(encode_message(field, [value]) for field, value in values.items()),
                        encode_message("/beacon/state/end", ["stream", sequence]),
                    ]), peer)
                elif message in {"/beacon/recording/v1/request", "/beacon/recording/v2/request"}:
                    continue
                elif message == "/beacon/reset":
                    assert commands == [("/beacon/reset", [])]
                    writes.append(commands)
                    values.update({MIX_FIELDS[key][0]:value for key,value in SPATIALIZER_DEFAULT_MIX.items()})
                else:
                    writes.append(commands)
                    for address, (value,) in commands:
                        assert address in values
                        values[address] = value
                        sequence += 1

        observe = worker.submit(instrument)
        port = engine.getsockname()[1]
        projection = "/api/a2ui/spatializer"
        domain = "/api/lab/spatializer"
        try:
            with TestClient(create_spatializer_app(port, writable=True, preset_dir=tmp_path),
                            base_url="http://127.0.0.1") as client:
                state = client.get(domain + "/controls").json()
                selected = state["presets"][0]["value"]
                command = {"operation":"apply","stream":"stream","mixRevision":state["mixRevision"],"selection":[selected]}
                assert "private_mapping" not in str(state)
                preset.write_bytes(original + b" ")
                assert client.post(domain + "/presets", json=command).status_code == 409
                preset.write_bytes(original)
                response = client.post(projection + "/actions", json={"version":"1.0","action":{
                    "name":"setSpatializerPreset","surfaceId":"spatializer","sourceComponentId":"apply_spatial_preset",
                    "timestamp":"2026-11-27T00:00:00Z","context":command}})
                assert response.status_code == 200
                model = response.json()["createSurface"]["dataModel"]
                assert model["master"] == pytest.approx(1.1) and model["controls"]["q6"]["observed"] == .5
                assert client.post(domain + "/presets", json=command).status_code == 409
                save = {"operation":"save","stream":"stream","mixRevision":model["mixRevision"],"name":"Copia de ensayo"}
                assert client.post(domain + "/presets", json=save).status_code == 200
                saved = json.loads((tmp_path / "Copia de ensayo.json").read_bytes())
                assert saved["master"] == pytest.approx(1.1) and saved["bands"][5]["q"] == .5
                assert client.post(domain + "/presets", json=save).status_code == 409
                assert preset.read_bytes() == original and "sensor_mappings" not in saved
                reset = {"stream":"stream","mixRevision":model["mixRevision"]}
                action = {"version":"1.0","action":{"name":"resetSpatializerMix","surfaceId":"spatializer",
                    "sourceComponentId":"reset_spatial_mix","timestamp":"2026-11-27T00:00:00Z","context":reset}}
                assert client.post(projection + "/actions", json={**action, "action":{
                    **action["action"],"sourceComponentId":"apply_spatial_preset"}}).status_code == 422
                result = client.post(projection + "/actions", json=action)
                assert result.status_code == 200
                reset_model = result.json()["createSurface"]["dataModel"]
                assert reset_model["master"] == pytest.approx(.9)
                assert reset_model["controls"]["solo6"]["observed"] == 0
                assert reset_model["controls"]["q6"]["observed"] == pytest.approx(1/6)
                assert reset_model["natureLabel"] == "Capa natural activa"
                assert client.post(domain + "/reset", json=reset).status_code == 409
                assert values[NATURE_PATH] == "/fixture/private-layer.wav"
        finally:
            done.set()
        observe.result()
    assert len(writes) == 2
    assert writes[-1] == [("/beacon/reset", [])]
    assert "/beacon/q/6" not in dict(writes[0])


def test_spatializer_health_requires_the_controls_projected_as_ready(monkeypatch):
    from harmonic_weaver.lab import spatializer_app

    dump = {"stream_id": "engine", "state_seq": 1, "values": {"/beacon/master": 1.0}}
    monkeypatch.setattr(spatializer_app.BeaconStateReader, "read", lambda _: dump)
    with TestClient(spatializer_app.create_spatializer_app(57120), base_url="http://127.0.0.1") as client:
        assert client.get("/health").status_code == 503
        dump["values"]["/beacon/mix"] = 0.5
        assert client.get("/health").json() == {"surface": "spatializer", "ready": True}


def test_direct_actor_and_projection_operate_on_the_same_lab(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        with client.websocket_connect("ws://127.0.0.1/api/a2ui/weaver/live") as projection:
            surface = projection.receive_json()[0]["createSurface"]["dataModel"]
            target = client.get("/api/lab/controls").json()
            assert target["session_id"] == surface["sessionId"]
            assert target["revision"] == surface["revision"]
            assert target["fundamental_hz"] == surface["fundamentalHz"]

            command = {"action": "setVoiceGain", "session_id": target["session_id"],
                       "revision": target["revision"], "voice": 2, "gain": 0.56}
            wrong = client.post("/api/lab/controls", json={**command, "session_id": "another-instance"})
            assert wrong.status_code == 409
            assert client.get("/api/lab/controls").json() == target

            applied = client.post("/api/lab/controls", json=command)
            assert applied.status_code == 200
            assert applied.json()["voices"][1]["gain"] == 0.56
            update = projection.receive_json()[0]["updateDataModel"]["value"]
            assert update["voices"]["voice_2"]["gain"] == 0.56

            projected = action(client, "setVoiceGain", "apply_gain_2", update["revision"], voice=2, gain=0.79)
            assert projected.status_code == 200
            assert client.get("/api/lab/controls").json()["voices"][1]["gain"] == 0.79


def test_face_tuning_is_shared_without_exposing_face_data(tmp_path):
    def a2ui_tune(client, initial, hz, source="apply_tuning"):
        return client.post("/api/a2ui/rostro/actions", json={
            "version": "1.0",
            "action": {
                "name": "setFaceFundamental", "surfaceId": "rostro", "sourceComponentId": source,
                "timestamp": "2026-11-23T00:00:00Z",
                "context": {"sessionId": initial["sessionId"], "revision": initial["revision"],
                            "fundamentalHz": hz},
            },
        })

    endpoint = "/api/lab/rostro/tuning"
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        with client.websocket_connect("ws://127.0.0.1/api/a2ui/rostro/live") as face:
            state = face.receive_json()[0]["createSurface"]["dataModel"]
            assert state["fundamentalHz"] == 40.4
            assert set(state) == {"sessionId", "revision", "fundamentalHz", "draftHz"}
            before = client.get("/api/lab/controls").json()
            assert client.post(endpoint, json={
                "session_id": state["sessionId"], "revision": 0, "fundamental_hz": 55.2,
            }).status_code == 200
            changed = face.receive_json()[0]["updateDataModel"]["value"]
            assert changed["fundamentalHz"] == 55.2
            assert a2ui_tune(client, state, 45.2).status_code == 409
            assert a2ui_tune(client, changed, 45.2, "reset_tuning").status_code == 422
            assert a2ui_tune(client, changed, 46.3).status_code == 200
            assert face.receive_json()[0]["updateDataModel"]["value"]["fundamentalHz"] == 46.3
            tuning = client.get(endpoint).json()
            assert tuning["fundamental_hz"] == 46.3
            assert set(tuning) == {"session_id", "revision", "fundamental_hz"}
            assert client.get("/api/lab/controls").json() == before

    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        restored = client.get(endpoint).json()
        assert restored["fundamental_hz"] == 46.3 and restored["revision"] == 2
        assert restored["session_id"] != tuning["session_id"]
        assert client.post(endpoint, json=tuning).status_code == 409


def test_algorithm_sections_cover_model_and_write_only_the_selected_controls(tmp_path):
    from harmonic_weaver.lab.contracts import AlgorithmSettings
    from harmonic_weaver.lab.controls import ALGORITHM_FIELDS

    fields = [key for group in ALGORITHM_FIELDS.values() for key in group]
    assert len(fields) == len(set(fields))
    assert set(fields) == set(AlgorithmSettings.model_fields) - {"version"}

    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        path = "/api/a2ui/weaver"
        with client.websocket_connect(f"ws://127.0.0.1{path}/live") as viewer:
            first = viewer.receive_json()[0]["createSurface"]
            revision = first["dataModel"]["revision"]
            assert first["dataModel"]["algorithm"]["id"] == ["baseline"]
            original = client.get("/api/lab/controls").json()
            model = {"id": ["relational"], "reference": ["fixed"], "fixed_x": 1.25, "fixed_y": -.75}
            response = action(client, "setAlgorithmSection", "apply_algorithm_model", revision,
                              section="model", values=model)
            assert response.status_code == 200, response.text
            assert viewer.receive_json()[0]["updateDataModel"]["value"]["algorithm"]["id"] == ["relational"]
            observed = client.get("/api/lab/controls").json()
            assert observed["algorithm"] == {
                **original["algorithm"], "id": "relational", "reference": "fixed", "fixed_x": 1.25, "fixed_y": -.75,
            }
            assert observed["voices"] == original["voices"]
            assert observed["fundamental_hz"] == original["fundamental_hz"]
            assert observed["source_revision"] == original["source_revision"]
            assert action(client, "setAlgorithmSection", "apply_algorithm_model", revision,
                          section="model", values=model).status_code == 409

            revision = observed["revision"]
            for projection, component, values in (
                ("harmocap", "apply_algorithm_model", model),
                ("weaver", "apply_algorithm_filter", model),
                ("weaver", "apply_algorithm_model", {**model, "tracking_filter_enabled": True}),
                ("weaver", "apply_algorithm_model", {**model, "fixed_x": 11}),
                ("weaver", "apply_algorithm_model", {**model, "id": []}),
            ):
                rejected = action(client, "setAlgorithmSection", component, revision,
                                  projection=projection, section="model", values=values)
                assert rejected.status_code == 422, rejected.text

            joints = {f"joint_{i}": i in {0, 9, 10} for i in range(17)}
            invalid = action(client, "setAlgorithmSection", "apply_algorithm_joints", revision, section="joints",
                             values={key: key == "joint_0" for key in joints})
            assert invalid.status_code == 422
            result = action(client, "setAlgorithmSection", "apply_algorithm_joints", revision, section="joints", values=joints)
            assert result.status_code == 200, result.text
            assert client.get("/api/lab/controls").json()["algorithm"]["joints"] == [9, 10, 0]
            current = data(result)
            assert current["algorithm"]["joint_0"] is True
            assert current["algorithm"]["joint_5"] is False

            limits = {f"limit_{i}": value for i, value in enumerate(observed["algorithm"]["tracking_joint_accel_limits"])}
            limits["limit_9"] = 192.75
            result = action(client, "setAlgorithmSection", "apply_algorithm_acceleration", current["revision"],
                            section="acceleration", values=limits)
            assert result.status_code == 200, result.text
            assert client.get("/api/lab/controls").json()["algorithm"]["tracking_joint_accel_limits"][9] == 192.75


def test_voice_routes_create_inactive_then_activate_through_shared_preset(tmp_path):
    from harmonic_weaver.lab.routing import PreparedRoutes
    from harmonic_weaver.lab.store import SessionStore

    store = SessionStore(tmp_path, prepare=PreparedRoutes)
    with TestClient(create_app(tmp_path, store=store), base_url="http://127.0.0.1") as client:
        with client.websocket_connect("ws://127.0.0.1/api/a2ui/weaver/live") as peer:
            initial = peer.receive_json()[0]["createSurface"]
            revision = initial["dataModel"]["revision"]
            original = client.get("/api/state").json()["preset"]
            create = {"voice": ["1"], "target": ["gain"], "source": ["zone.1.angular_velocity"]}
            for invalid in ({**create, "source": ["unregistered"]}, {**create, "voice": ["32"]}):
                assert action(client, "createVoiceRoute", "create_voice_route", revision, **invalid).status_code == 422
            response = action(client, "createVoiceRoute", "create_voice_route", revision, **create)
            assert response.status_code == 200, response.text
            revision = data(response)["revision"]

            def route_options():
                updates = peer.receive_json()
                return next(node["options"] for node in updates[1]["updateComponents"]["components"]
                            if node["id"] == "routeSelection")

            added = client.get("/api/state").json()["preset"]["routes"][-1]
            assert added["enabled"] is False
            assert added["terms"][0]["input_unit"] == "deg/s"
            assert next(item["label"] for item in route_options() if item["value"] == added["id"]).endswith("inactivo")
            assert all(route.id != added["id"] for route in store.configuration()[2].routes)
            request = {"route": [added["id"]], "enabled": True}
            assert action(client, "setVoiceRoute", "enable_voice_route", revision - 1, **request).status_code == 409
            assert action(client, "setVoiceRoute", "enable_voice_route", revision, **request).status_code == 422
            assert action(client, "setVoiceRoute", "disable_voice_route", revision, **request).status_code == 422
            assert action(client, "setVoiceRoute", "enable_voice_route", revision, projection="shaper", **request).status_code == 422

            old = original["routes"][0]["id"]
            disabled = action(client, "setVoiceRoute", "disable_voice_route", revision, route=[old], enabled=False)
            assert disabled.status_code == 200
            assert next(item["label"] for item in route_options() if item["value"] == old).endswith("inactivo")
            applied = action(client, "setVoiceRoute", "enable_voice_route", data(disabled)["revision"], **request)
            assert applied.status_code == 200
            assert next(item["label"] for item in route_options() if item["value"] == added["id"]).endswith("activo")
            current = client.get("/api/state").json()["preset"]
            assert current == {**original, "routes": [
                {**route, "enabled": False} if route["id"] == old else route for route in original["routes"]
            ] + [{**added, "enabled": True}]}
            owned = store.configuration()[2].routes
            assert next(route for route in owned if route.voice == 1 and route.target == "gain").id == added["id"]


def test_voice_route_editor_tracks_native_revisions_without_moving_peer_selection(tmp_path):
    from harmonic_weaver.lab.contracts import Macro, MacroTarget, Preset

    route_id = "zone-1-gain"
    with TestClient(create_app(tmp_path), base_url="http://127.0.0.1") as client:
        main = "/api/a2ui/weaver"
        scoped = f"{main}?voice_route={route_id}"
        first = client.get(scoped).json()[0]["createSurface"]
        revision = first["dataModel"]["revision"]
        assert first["dataModel"]["mix"] == ["sum"]
        assert client.get(main).json()[0]["createSurface"]["dataModel"]["routeSelection"] == []
        assert client.get(f"{main}?voice_route={route_id}.32").status_code == 422

        settings = {"routeId": route_id, "voice": ["1"], "parameter": ["gain"], "mix": ["mean"],
                    "missing": ["zero"], "clamp_min": 0, "clamp_max": 1, "smoothing_s": .1}
        response = action(client, "editVoiceRoute", "apply_voice_route", revision, **settings)
        assert response.status_code == 200, response.text
        revision = data(response)["revision"]
        assert action(client, "editVoiceRoute", "apply_voice_route", revision,
                      **{**settings, "clamp_max": 5}).status_code == 422
        assert action(client, "appendVoiceRouteTerm", "append_voice_route_term", revision,
                      routeId=route_id, source=["unknown"]).status_code == 422
        added = action(client, "appendVoiceRouteTerm", "append_voice_route_term", revision,
                       routeId=route_id, source=["global.speed"])
        assert added.status_code == 200, added.text
        revision = data(added)["revision"]

        with client.websocket_connect(f"ws://127.0.0.1{main}/live?voice_route={route_id}.1") as peer:
            term = peer.receive_json()[0]["createSurface"]["dataModel"]
            assert term["source"] == ["global.speed"]
            change = {"routeId": route_id, "index": 1, "source": ["zone.1.angular_velocity"], "weight": .25,
                      "offset": .2, "exponent": 2, "deadband": .1, "absolute": True}
            assert action(client, "editVoiceRouteTerm", "apply_voice_route_term", revision - 1,
                          **change).status_code == 409
            updated = action(client, "editVoiceRouteTerm", "apply_voice_route_term", revision, **change)
            assert updated.status_code == 200, updated.text
            readback = peer.receive_json()
            update = readback[0]["updateDataModel"]
            assert update["path"] == "/"
            assert update["value"]["weight"] == .25
            assert update["value"]["revision"] == revision + 1
        revision = data(updated)["revision"]
        assert client.get("/api/state").json()["preset"]["routes"][0]["terms"][1] == {
            "source": "zone.1.angular_velocity", "input_unit": "deg/s", "weight": .25,
            "offset": .2, "exponent": 2, "deadband": .1, "absolute": True,
        }
        document = Preset.model_validate(client.get("/api/state").json()["preset"])
        document.macros = [Macro(id="term-weight", label="Weight", targets=[
            MacroTarget(path="routes.0.terms.1.weight", minimum=0, maximum=1),
        ])]
        store = client.app.state.session_store
        store.edit(document, revision)
        protected = action(client, "removeVoiceRouteTerm", "remove_voice_route_term", revision + 1,
                           routeId=route_id, index=0)
        assert protected.status_code == 422
        assert client.get(scoped).json()[0]["createSurface"]["dataModel"]["mix"] == ["mean"]
        assert client.get(main).json()[0]["createSurface"]["dataModel"]["routeSelection"] == []


def test_voice_route_replacement_and_removal_preserve_macro_identity_and_history(tmp_path):
    from harmonic_weaver.lab.contracts import Macro, MacroTarget, Preset

    app = create_app(tmp_path)
    store = app.state.session_store
    with TestClient(app, base_url="http://127.0.0.1") as client:
        created = action(client, "createVoiceRoute", "create_voice_route", 0,
                         voice=["1"], target=["gain"], source=["global.speed"])
        assert created.status_code == 200
        revision = data(created)["revision"]
        original = Preset.model_validate(client.get("/api/state").json()["preset"])
        added = original.routes[-1].id
        first, removable, third = (route.id for route in original.routes[:3])
        original.macros = [
            Macro(id="first", label="First", targets=[
                MacroTarget(path=f"routes.-{len(original.routes)}.terms.0.weight", minimum=0, maximum=2),
            ]),
            Macro(id="third", label="Third", targets=[
                MacroTarget(path="routes.2.terms.0.weight", minimum=0, maximum=2),
            ]),
        ]
        store.edit(original, revision)
        revision += 1
        main = "/api/a2ui/weaver"
        route_url = f"{main}?voice_route={added}"
        components = client.get(route_url).json()[0]["createSurface"]["components"]
        control = next(node for node in components if node["id"] == "replace_active_voice_route")
        assert control["action"]["event"]["context"]["replacedId"] == first

        for rev, previous in ((revision - 1, first), (revision, removable), (revision, added)):
            result = action(client, "replaceActiveVoiceRoute", "replace_active_voice_route", rev,
                            routeId=added, replacedId=previous)
            assert result.status_code == 409, result.text
        switched = action(client, "replaceActiveVoiceRoute", "replace_active_voice_route", revision,
                          routeId=added, replacedId=first)
        assert switched.status_code == 200, switched.text
        assert data(switched)["revision"] == revision + 1
        revision += 1
        prepared = store.configuration()[2]
        assert [route.id for route in prepared.routes if route.voice == 1 and route.target == "gain"] == [added]
        assert action(client, "removeVoiceRoute", "remove_voice_route", revision, routeId=first).status_code == 422
        protected = client.get(f"{main}?voice_route={first}").json()[0]["createSurface"]["components"]
        assert any(node.get("text") == "Un macro usa esta conexión." for node in protected)
        assert all(node["id"] != "remove_voice_route" for node in protected)

        with client.websocket_connect(f"ws://127.0.0.1{main}/live?voice_route={removable}") as peer:
            peer.receive_json()
            removed = action(client, "removeVoiceRoute", "remove_voice_route", revision, routeId=removable)
            assert removed.status_code == 200, removed.text
            update = peer.receive_json()
            components = next(item["updateComponents"]["components"] for item in update if "updateComponents" in item)
            assert any(node.get("text") == "Esta conexión ya no está en el preset activo." for node in components)
        routes = store.configuration()[0].routes
        assert routes[0].id == first
        assert routes[1].id == third
        saved = store.configuration()[0]
        assert [target.path for macro in saved.macros for target in macro.targets] == [
            "routes.0.terms.0.weight", "routes.1.terms.0.weight",
        ]
        revision += 1
        undo = action(client, "undo", "undo", revision)
        assert undo.status_code == 200
        reopened = store.configuration()[0]
        assert [route.id for route in reopened.routes[:3]] == [first, removable, third]
        assert [target.path for macro in reopened.macros for target in macro.targets] == [
            original.macros[0].targets[0].path, original.macros[1].targets[0].path,
        ]
        assert [route.id for route in reopened.routes if route.enabled and route.voice == 1 and route.target == "gain"] == [added]

        redone = action(client, "redo", "redo", data(undo)["revision"])
        assert redone.status_code == 200
        macro = action(client, "applyMacro", "apply_macro_third", data(redone)["revision"], macroId="third", value=.125)
        assert macro.status_code == 200
        result = {route.id: route for route in store.configuration()[0].routes}
        assert result[third].terms[0].weight == .25
        assert result[first].terms[0].weight == 1


def test_spatializer_observes_routing_separately_from_engine_and_hides_port_ids(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    from harmonic_weaver.drivers import spatializer
    from harmonic_weaver.lab.spatializer_app import create_spatializer_app

    status = {"status": "observed", "input": "disconnected", "output": "partial",
              "microphone": "also_engine_input", "private_port": "test-secret-port"}
    calls = []

    def observe(command, **kwargs):
        calls.append(command)
        assert kwargs["timeout"] == 3.5
        return SimpleNamespace(stdout=json.dumps(status))

    monkeypatch.setattr(spatializer.subprocess, "run", observe)
    monkeypatch.setattr(spatializer.BeaconStateReader, "read", lambda _: None)
    reader = spatializer.SpatializerRoutingReader(tmp_path / "route_owner.py", "r24")
    with TestClient(create_spatializer_app(12345, routing=reader), base_url="http://127.0.0.1") as client:
        assert client.get("/health").status_code == 503
        assert calls == []
        doc = client.get("/api/a2ui/spatializer").json()[0]["createSurface"]["dataModel"]
        assert doc["status"] == "Motor sin confirmar"
        assert doc["routing"] == {"input": "Entrada elegida · Sin conexión",
                                  "output": "Salidas elegidas · Conexión parcial",
                                  "microphone": "Micrófono · También entra al motor de filtros"}
        physical = client.get("/api/lab/spatializer/controls").json()["routing"]
        assert physical == {key: value for key, value in status.items() if key != "private_port"}
        assert len(calls) == 1
        assert calls[0][-3:] == ["--output", "r24", "--routing-status"]


def test_spatializer_recording_readback_uses_matching_stream_and_challenge():
    import socket
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from harmonic_weaver.contract_codec import decode_bundle, encode_bundle, encode_message
    from harmonic_weaver.drivers.spatializer import (
        MANAGED_RECORDER_REQUEST, RECORDING_REQUEST, RECORDING_STATUS, SPATIALIZER_CONTRACT_ID,
    )
    from harmonic_weaver.lab.spatializer_app import create_spatializer_app

    finished = Event()
    state = {"stream": "first", "recorder": "pending", "reply": True}
    requests = []

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as osc, ThreadPoolExecutor(1) as worker:
        osc.bind(("127.0.0.1", 0))
        osc.settimeout(.1)

        def serve():
            while not finished.is_set():
                try:
                    packet, peer = osc.recvfrom(1024)
                except TimeoutError:
                    continue
                [(address, args)] = decode_bundle(packet)
                stream = state["stream"]
                contract = SPATIALIZER_CONTRACT_ID
                if address == "/beacon/hello/request":
                    osc.sendto(encode_message("/beacon/hello", ["beacon-spatial", stream, "1.0.0", "test", contract, 1]),
                               peer)
                elif address == "/beacon/state":
                    osc.sendto(encode_bundle([
                        encode_message("/beacon/state/begin", [stream, 1, contract]),
                        encode_message("/beacon/master", [1.0]),
                        encode_message("/beacon/mix", [.5]),
                        encode_message("/beacon/state/end", [stream, 1]),
                    ]), peer)
                elif address == MANAGED_RECORDER_REQUEST:
                    continue
                else:
                    assert address == RECORDING_REQUEST, "a read opened a path that mutates the engine"
                    observed_stream, token = args
                    assert observed_stream == stream and len(token) == 16
                    requests.append(token)
                    # Reject a delayed receipt from another recording observation.
                    osc.sendto(encode_message(RECORDING_STATUS, [stream, "0" * 16, "recording"]), peer)
                    osc.sendto(encode_message(RECORDING_STATUS, ["different", token, "recording"]), peer)
                    if state["reply"]:
                        osc.sendto(encode_message(RECORDING_STATUS, [stream, token, state["recorder"]]), peer)

        server = worker.submit(serve)
        try:
            app = create_spatializer_app(osc.getsockname()[1])
            with TestClient(app, base_url="http://127.0.0.1") as client:
                address = "/api/a2ui/spatializer"
                with client.websocket_connect(f"ws://127.0.0.1{address}/live") as live:
                    first = live.receive_json()[0]["createSurface"]["dataModel"]
                    assert first["recordingStatus"] == "Esperando confirmación de la grabación"
                    state["recorder"] = "recording"
                    assert live.receive_json()[0]["updateDataModel"]["value"] == "Grabando la salida de Spatializer"

                state["reply"] = False
                state["stream"] = "older"
                import time
                time.sleep(1.05)
                unknown = client.get(address).json()[0]["createSurface"]["dataModel"]
                assert unknown["recordingStatus"] == "Grabación sin confirmar"
                assert unknown["status"] == "Estado del motor confirmado"
                assert client.get("/health").status_code == 200
                time.sleep(1.05)
                assert client.get(address).json()[0]["createSurface"]["dataModel"]["recordingStatus"] == "Grabación sin confirmar"
                assert len(set(requests)) == len(requests) == 3
        finally:
            finished.set()
        server.result()


def test_spatializer_recording_guards_writes_and_confirms_the_same_closed_file(tmp_path):
    import socket
    import wave
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from harmonic_weaver.contract_codec import decode_bundle, encode_bundle, encode_message
    from harmonic_weaver.drivers.spatializer import (
        MANAGED_RECORDER_CONTROL, MANAGED_RECORDER_REQUEST, MANAGED_RECORDER_STATUS, SPATIALIZER_CONTRACT_ID,
    )
    from harmonic_weaver.lab.spatializer_app import create_spatializer_app

    finished = Event()
    fail_close = Event()
    takes = tmp_path / "takes"
    effects = []
    state = ["idle", 0, ""]
    contract = SPATIALIZER_CONTRACT_ID

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as osc, ThreadPoolExecutor(1) as worker:
        osc.bind(("127.0.0.1", 0))
        osc.settimeout(.1)

        def serve():
            while not finished.is_set():
                try:
                    packet, peer = osc.recvfrom(1024)
                except TimeoutError:
                    continue
                [(address, args)] = decode_bundle(packet)
                if address == "/beacon/hello/request":
                    reply = encode_message("/beacon/hello", ["beacon-spatial", "stream", "1.0.0", "test", contract, 1])
                elif address == "/beacon/state":
                    reply = encode_bundle([
                        encode_message("/beacon/state/begin", ["stream", 1, contract]),
                        encode_message("/beacon/master", [1.0]), encode_message("/beacon/mix", [.5]),
                        encode_message("/beacon/state/end", ["stream", 1]),
                    ])
                elif address == MANAGED_RECORDER_REQUEST:
                    reply = encode_message(MANAGED_RECORDER_STATUS, [*args, *state])
                else:
                    assert address == MANAGED_RECORDER_CONTROL
                    stream, revision, operation, take = args
                    assert stream == "stream" and revision == state[1]
                    effects.append((operation, take))
                    if operation == "start":
                        assert state[0] == "idle" and takes.is_dir()
                        state[:] = ["recording", revision + 1, take]
                    else:
                        assert operation == "stop" and take == state[2] and state[0] == "recording"
                        if not fail_close.is_set():
                            with wave.open(str(takes / f"{take}.wav"), "wb") as audio:
                                audio.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
                                audio.writeframes(b"\0" * 128)
                        state[:] = ["idle", revision + 1, take]
                    continue
                osc.sendto(reply, peer)

        running = worker.submit(serve)
        try:
            app = create_spatializer_app(osc.getsockname()[1], writable=True, recording_dir=takes)
            with TestClient(app, base_url="http://127.0.0.1") as client:
                base = "/api/a2ui/spatializer"
                recorder = "/api/lab/spatializer/recording"
                page = client.get(base).json()[0]["createSurface"]
                assert not takes.exists() and not effects
                button = next(node for node in page["components"] if node["id"] == "start_spatial_record")
                assert button["action"]["event"]["name"] == "controlSpatializerRecord"
                start = {"operation": "start", "stream": "stream", "revisionNumber": 0, "take": ""}
                assert client.post(recorder, json={**start, "take": "../private.wav"}).status_code == 422
                assert client.post(recorder, json={**start, "revisionNumber": 1}).status_code == 409
                with client.websocket_connect(f"ws://127.0.0.1{base}/live") as peer:
                    peer.receive_json()
                    opened = client.post(recorder, json=start)
                    assert opened.status_code == 200, opened.text
                    observed = opened.json()["managedRecorder"]
                    assert observed["status"] == "recording"
                    assert peer.receive_json()
                    assert client.post(recorder, json=start).status_code == 409
                    stop = {"operation": "stop", "stream": "stream", "revisionNumber": 1, "take": observed["take"]}
                    assert client.post(recorder, json={**stop, "take": "a" * 32}).status_code == 409
                    stopped = client.post(recorder, json=stop)
                    assert stopped.status_code == 200, stopped.text
                    assert stopped.json()["managedRecorder"]["status"] == "idle"
                    assert peer.receive_json()
                assert [effect[0] for effect in effects] == ["start", "stop"]
                assert effects[0][1] == effects[1][1]
                assert str(takes) not in stopped.text
                for n in range(7):
                    (takes / f"prior-take-{n}.wav").touch()
                full = client.post(recorder, json={**start, "revisionNumber": 2, "take": observed["take"]})
                assert full.status_code == 422 and len(effects) == 2

                (takes / "prior-take-0.wav").unlink()
                fail_close.set()
                new_take = client.post(recorder, json={**start, "revisionNumber": 2, "take": observed["take"]})
                assert new_take.status_code == 200, new_take.text
                current = new_take.json()["managedRecorder"]
                unconfirmed = client.post(recorder, json={**stop, "revisionNumber": current["revision"],
                                                           "take": current["take"]})
                assert unconfirmed.status_code == 503 and len(effects) == 4
                assert effects[-2] == ("start", current["take"])
                assert effects[-1] == ("stop", current["take"])
        finally:
            finished.set()
        running.result()


def test_spatializer_catalog_downloads_completed_editions_and_hides_active_take(tmp_path, monkeypatch):
    import wave
    from harmonic_weaver.lab import spatializer_app

    finished, active, damaged, linked = ("a" * 32, "b" * 32, "c" * 32, "d" * 32)
    directory = tmp_path / "private-recordings"
    directory.mkdir()

    def write_wave(item, frames):
        path = directory / f"{item}.wav"
        with wave.open(str(path), "wb") as wav:
            wav.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
            wav.writeframes(b"\0" * (frames * 4))
        return path

    first = write_wave(finished, 48000)
    write_wave(active, 48000)
    corrupted = write_wave(damaged, 3)
    corrupted.write_bytes(corrupted.read_bytes()[:-1])
    (directory / f"{linked}.wav").symlink_to(first)
    state = {"stream_id": "engine", "values": {"/beacon/master": .9, "/beacon/mix": .85},
             "managedRecorder": {"status": "recording", "revision": 3, "take": active}, "recording": "recording"}
    monkeypatch.setattr(spatializer_app.BeaconStateReader, "read", lambda _: state)

    app = spatializer_app.create_spatializer_app(57120, recording_dir=directory)
    root = "/api/a2ui/spatializer"
    with TestClient(app, base_url="http://127.0.0.1") as client:
        initial = client.get(root)
        assert str(directory) not in initial.text
        take = initial.json()[0]["createSurface"]["dataModel"]["takes"][finished]
        assert take["duration"] == 1
        assert set(initial.json()[0]["createSurface"]["dataModel"]["takes"]) == {finished}
        selected = f"{root}/takes/{finished}/{take['edition']}"
        assert client.get(selected, headers={"Origin": "https://other.invalid"}).status_code == 403
        response = client.get(selected)
        assert response.content == first.read_bytes()
        assert response.headers["content-length"] == str(len(response.content))
        assert response.headers["content-type"] == "audio/wav"
        assert client.get(f"{root}/takes/{active}/{take['edition']}").status_code == 404
        write_wave(finished, 96000)
        assert client.get(selected).status_code == 404

    # The catalog is derived from the owner's files and works after an adapter restart.
    state["managedRecorder"] = {"status":"idle", "revision": 4, "take": active}
    restarted = spatializer_app.create_spatializer_app(57120, recording_dir=directory)
    with TestClient(restarted, base_url="http://127.0.0.1") as client:
        takes = client.get(root).json()[0]["createSurface"]["dataModel"]["takes"]
        assert set(takes) == {finished, active}
        assert takes[finished]["duration"] == 2
        assert takes[finished]["edition"] != take["edition"]
        assert str(directory) not in str(takes)
