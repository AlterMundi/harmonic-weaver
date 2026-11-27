"""Optional cross-repository qualification with a shipped HarMoCAP replay fixture."""
from dataclasses import asdict
import json
import os
from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np
import pytest

from harmonic_weaver.lab.app import create_app
from harmonic_weaver.lab.contracts import MotionFrame, Preset
from harmonic_weaver.lab.kinematics import observed_xy, torso_scale
from harmonic_weaver.lab.models import MotionModel
from harmonic_weaver.lab.routing import PreparedRoutes

from test_lab_a2ui import action


def calibration_replay(path):
    """Convert the fixture's isotropic keypoints and observation states to Lab frames."""
    states = ("observed", "held", "missing")
    first_stamp = None
    with path.open(encoding="utf-8") as file:
        for row in file:
            frame = json.loads(row)
            stamp = frame["captured_at_us"]
            if first_stamp is None:
                first_stamp = stamp
            now = (stamp - first_stamp) / 1_000_000
            persons = []
            for person in frame["persons"]:
                if not person["present"]:
                    continue
                joints = []
                for index, (keypoint, state) in enumerate(zip(person["keypoints"], person["kp_state"], strict=True)):
                    x, y, confidence = keypoint
                    observation = states[state[0]]
                    joints.append({"index": index, "confidence": confidence, "state": observation,
                                   "position": [x, y] if observation != "missing" else None})
                persons.append({"person_id": str(person["slot_id"]), "joints": joints})
            yield MotionFrame.model_validate({
                "source_id": "harmocap-calibration-replay", "stream_id": frame["stream_id"],
                "sequence": frame["captured_frame_id"], "source_time_s": now, "available_monotonic_s": now,
                "timestamp_origin": "synthetic", "width": frame["frame_w"], "height": frame["frame_h"],
                "persons": persons,
            })


def test_a2ui_voice_mix_reaches_shaper_offline_pcm(tmp_path):
    pytest.importorskip("harmonic_shaper", reason="install the selected Shaper checkout to run offline qualification")
    from harmonic_shaper.api import create_app as shaper_app
    from harmonic_shaper.audio_engine import AudioEngine
    from harmonic_shaper.state import VoiceParameterStore

    repository = os.environ.get("HARMOCAP_DIR")
    if not repository:
        pytest.skip("set HARMOCAP_DIR to the selected HarMoCAP checkout")
    replay = Path(repository) / "examples/fixtures/calibration.jsonl"
    frames = list(calibration_replay(replay))
    first = frames[0].persons[0]
    scale = torso_scale(observed_xy(first))
    assert scale is not None and scale > 0

    with TestClient(create_app(tmp_path / "weaver"), base_url="http://127.0.0.1") as client:
        state = client.get("/api/state").json()
        initial = Preset(algorithm={"id": "local"}, response={"pluck_enabled": False})
        assert client.put("/api/configuration", json={
            "expected_revision": state["session"]["desired_revision"], "preset": initial.model_dump(),
        }).status_code == 200
        revision = client.get("/api/state").json()["session"]["desired_revision"]
        tuned = action(client, "setVoiceSwitch", "muted_1", revision, voice=1, control="muted", enabled=True)
        assert tuned.status_code == 200
        changed = Preset.model_validate(client.get("/api/state").json()["preset"])
        assert action(client,"setVoiceSwitch","solo_2",revision+1,voice=2,control="solo",enabled=True).status_code == 200
        solo = Preset.model_validate(client.get("/api/state").json()["preset"])
        assert action(client,"setOutputGain","apply_output",revision+2,gain=0.5).status_code == 200
        output = Preset.model_validate(client.get("/api/state").json()["preset"])
        assert action(client, "setPerformanceControl", "apply_fundamental_hz", revision+3,
                      control="fundamental_hz", value=44.4).status_code == 200
        tuned = Preset.model_validate(client.get("/api/state").json()["preset"])
        assert action(client, "setVoiceTimbre", "apply_voice_timbre_2", revision+4,
                      voice=2, ratio="2.25", detune=0, phase_deg=15, pan=.35, shape=.4).status_code == 200
        timbre = Preset.model_validate(client.get("/api/state").json()["preset"])
    assert changed.model_dump()["voices"][1:] == initial.model_dump()["voices"][1:]

    def render(preset, data):
        store = VoiceParameterStore()
        audio = AudioEngine(store, sample_rate=48000, block_size=256)
        motion = MotionModel(preset, scale=scale)
        routes = PreparedRoutes(preset)
        pcm = []
        routed = []
        heard = []
        audible_first = False
        with TestClient(shaper_app(store, audio, capture_root=data)) as shaper:
            for frame in frames:
                now = frame.source_time_s
                features = motion.observe(frame, first.person_id, now)
                targets, _ = routes.evaluate(features, now)
                routed.append([target.gain for target in targets])
                document = {"schema_version": 1, "owner": "a2ui_qualification", "sequence": frame.sequence,
                            "lease_ms": 500, "voices": [asdict(target) for target in targets]}
                response = shaper.post("/api/laboratory/frame", json=document)
                assert response.json() == {"owner": document["owner"], "applied_sequence": frame.sequence}
                # Lease time follows API receipt. Render starts just after that receipt.
                pcm.append(audio.render_block(now=store.laboratory_input.applied_monotonic_s))
                telemetry = audio.voice_frame()
                assert telemetry["control_sequence"] == frame.sequence
                heard.extend(voice["frequency_hz"] for voice in telemetry["voices"]
                             if voice["harmonic_n"] == 2 and voice["gain_end"] > 0)
                audible_first |= any(voice["harmonic_n"] == 1 and voice["gain_end"] > 0
                                     for voice in telemetry["voices"])
        return np.concatenate(pcm), np.array(routed), audible_first, np.array(heard)

    original, original_targets, original_first, _ = render(initial, tmp_path / "original")
    adjusted, adjusted_targets, adjusted_first, _ = render(changed, tmp_path / "adjusted")
    _, solo_targets, _, _ = render(solo, tmp_path / "solo")
    output_audio, output_targets, _, output_hz = render(output, tmp_path / "output")
    tuned_audio, tuned_targets, _, tuned_hz = render(tuned, tmp_path / "tuned")
    timbre_audio, timbre_targets, _, timbre_hz = render(timbre, tmp_path / "timbre")
    assert original_first and not adjusted_first
    assert np.max(original_targets[:, 0]) > 0
    assert not np.any(adjusted_targets[:, 0])
    np.testing.assert_array_equal(original_targets[:, 1:], adjusted_targets[:, 1:])
    assert original.shape == adjusted.shape == (len(frames) * 256, 2)
    assert np.isfinite(adjusted).all()
    assert np.max(np.abs(adjusted)) > 1e-5
    assert np.max(np.abs(original - adjusted)) > 1e-5
    np.testing.assert_array_equal(solo_targets[:, 1], adjusted_targets[:, 1])
    assert not np.any(solo_targets[:, [0, *range(2, solo_targets.shape[1])]])
    np.testing.assert_allclose(output_targets, solo_targets * 0.5)
    np.testing.assert_allclose(tuned_targets, output_targets)
    assert len(output_hz) and len(output_hz) == len(tuned_hz)
    np.testing.assert_allclose(tuned_hz, output_hz * (44.4 / 40.4), rtol=1e-6)
    assert np.max(np.abs(output_audio - tuned_audio)) > 1e-5
    np.testing.assert_allclose(timbre_targets, tuned_targets)
    np.testing.assert_allclose(timbre_hz, tuned_hz + 44.4 * .25, rtol=1e-6)
    assert np.max(np.abs(timbre_audio - tuned_audio)) > 1e-5
