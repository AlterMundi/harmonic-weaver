import time

from harmonic_weaver.lab.contracts import PerceptionSettings
from harmonic_weaver.lab.media import VideoLibrary


class FakeWorker:
    calls = 0

    def probe(self):
        return {"version": "fake-1"}

    def messages(self, settings, *, source_id, stream_id, video):
        type(self).calls += 1
        for i, t in enumerate((0., .04, .11)):
            yield {"type": "frame", "frame": dict(source_id=source_id, stream_id=stream_id,
                sequence=i, source_time_s=t, available_monotonic_s=1.+i,
                timestamp_origin="pts", width=360, height=640, persons=[])}
        yield {"type": "complete", "frames": 3}

    def stop(self):
        pass


def wait(library, job):
    library.jobs[job["id"]].thread.join(timeout=3)
    state = library.snapshot(job["id"])
    assert state["status"] == "ready", state
    return state


def test_video_loops_and_reopening_never_reinfer(tmp_path):
    FakeWorker.calls = 0
    media, model = tmp_path / "vfr.mp4", tmp_path / "model.pt"
    media.write_bytes(b"video")
    model.write_bytes(b"model")
    config = PerceptionSettings(checkpoint=str(model))
    library = VideoLibrary(tmp_path / "data", worker_factory=FakeWorker)
    job = library.open(media, config)
    first = wait(library, job)
    for _ in range(20):
        assert library.frame_at(job["id"], .045).sequence == 1
        assert library.frame_at(job["id"], .12).sequence == 2
        assert library.frame_at(job["id"], .0).sequence == 0
    assert FakeWorker.calls == 1
    library.close()
    reopened = VideoLibrary(tmp_path / "data", worker_factory=FakeWorker)
    second = wait(reopened, reopened.open(media, config))
    assert second["cache_hit"] and FakeWorker.calls == 1
    assert second["media_id"] == first["media_id"]
    assert second["generation"] == first["generation"]
    assert reopened.list_assets()[0]["path"] == str(media)
    forced = wait(reopened, reopened.open(media, config, force=True))
    assert not forced["cache_hit"] and FakeWorker.calls == 2
    assert forced["generation"] != first["generation"]
    reopened.close()


def test_failed_gpu_generation_keeps_cache_and_cpu_uses_separate_key(tmp_path):
    class Worker(FakeWorker):
        fail = False
        def resolve_device(self, requested):
            return "cuda:0" if requested=="auto" else requested
        def messages(self, settings, **kwargs):
            yield from super().messages(settings, **kwargs)
            if self.fail and settings.device=="cuda:0":
                raise RuntimeError("CUDA illegal instruction")

    video, model=tmp_path/"clip.mp4", tmp_path/"m.pt"
    video.write_bytes(b"video");model.write_bytes(b"weights")
    config=PerceptionSettings(checkpoint=str(model),device="auto")
    library=VideoLibrary(tmp_path/"data",worker_factory=Worker)
    original=wait(library,library.open(video,config))
    Worker.fail=True
    failed=library.open(video,config,force=True)
    library.jobs[failed["id"]].thread.join(3)
    assert library.snapshot(failed["id"])["status"]=="error"
    reopened=wait(library,library.open(video,config))
    assert reopened["cache_hit"] and reopened["cache_key"]==original["cache_key"]
    cpu=wait(library,library.open(video,config.model_copy(update={"device":"cpu"})))
    assert cpu["cache_key"] != original["cache_key"]
    assert cpu["effective_device"]=="cpu"
    assert (tmp_path/"data/tracking-attempts.jsonl").is_file()
    library.close()


def test_saved_video_uses_verified_tracking_after_restart(tmp_path):
    from contextlib import closing
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from harmonic_weaver.lab.app import create_app
    from harmonic_weaver.lab.routing import PreparedRoutes
    from harmonic_weaver.lab.runtime import LaboratoryRuntime
    from harmonic_weaver.lab.store import SessionStore

    clip = tmp_path / "local" / "ensayo.mp4"
    clip.parent.mkdir()
    clip.write_bytes(b"test clip")
    checkpoint = tmp_path / "fixture.pt"
    checkpoint.write_bytes(b"test model")
    data = tmp_path / "lab"
    first = VideoLibrary(data, worker_factory=FakeWorker)
    original = wait(first, first.open(clip, PerceptionSettings(checkpoint=str(checkpoint))))
    first.close()
    checkpoint.unlink()
    media_id = original["media_id"]

    def reject_inference():
        raise AssertionError("Saved-video selection must not instantiate a worker")

    saved = VideoLibrary(data, worker_factory=reject_inference)
    silent = SimpleNamespace(start=lambda: None, close=lambda: None, submit=lambda *args: None,
                             snapshot=lambda: {"shaper": {"applied_revision": -1, "audio_disabled": True}})
    with closing(SessionStore(data, prepare=PreparedRoutes)) as store:
        runtime = LaboratoryRuntime(store, library=saved, camera=SimpleNamespace(close=lambda: None), audio=silent)
        with TestClient(create_app(data, store=store, runtime=runtime), base_url="http://127.0.0.1") as client:
            route = "/api/a2ui/harmocap"
            response = client.get(route)
            assert str(clip.parent) not in response.text
            initial = response.json()[0]["createSurface"]
            picker = next(entry for entry in initial["components"] if entry["id"] == "saved_video")
            assert picker["options"] == [{"value": media_id, "label": "ensayo.mp4"}]
            context = {"sessionId": store.state.session_id, "sourceRevision": initial["dataModel"]["sourceRevision"],
                       "media": [media_id]}
            command = {"version": "1.0", "action": {"name": "openSavedVideo", "surfaceId": "harmocap",
                "sourceComponentId": "open_saved_video", "timestamp": "2026-11-27T00:00:00Z", "context": context}}
            assert client.post(route + "/actions", json=command).status_code == 200
            current = wait(saved, {"id": runtime.job_id})
            assert current["cached_only"] and current["cache_hit"] and current["generation"] == original["generation"]
            assert client.post(route + "/actions", json=command).status_code == 409
            weaver = client.get("/api/a2ui/weaver").json()[0]["createSurface"]["dataModel"]
            assert weaver["video"]["jobId"] == current["id"] and not weaver["video"]["playing"]
            assert store.last_video()["library_id"] == media_id

    reloaded = VideoLibrary(data, worker_factory=reject_inference)
    with closing(SessionStore(data, prepare=PreparedRoutes)) as store:
        runtime = LaboratoryRuntime(store, library=reloaded, camera=SimpleNamespace(close=lambda: None), audio=silent)
        runtime.restore_video()
        restored = wait(reloaded, {"id": runtime.job_id})
        assert restored["cached_only"] and restored["generation"] == original["generation"]
        assert not runtime.transport.playing
        runtime.close()

    reloaded = VideoLibrary(data, worker_factory=reject_inference)
    clip.write_bytes(b"changed contents with the same filename")
    bad = reloaded.open_cached(media_id)
    reloaded.jobs[bad["id"]].thread.join(timeout=3)
    state = reloaded.snapshot(bad["id"])
    assert state["status"] == "error" and "cambió" in state["error"]
    assert reloaded.list_assets()[0]["generation"] == original["generation"]
    reloaded.close()
