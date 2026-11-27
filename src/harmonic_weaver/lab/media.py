"""Video library and asynchronous extraction. Loop/replay reads never start inference."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from hashlib import sha256
import json
import os
from itertools import islice
from pathlib import Path
import re
import stat
import threading
from uuid import uuid4

from .cache import CacheCancelled, TrackingCache, atomic_json, cache_identity, sha256_file
from .contracts import MotionFrame, PerceptionSettings
from .perception import PerceptionWorker
from .quality import coverage
from .store import RevisionConflict


VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
PREPARING = {"hashing", "probing", "building"}
INBOX_FILE_LIMIT = 512 * 1024**2
BROWSER_INBOX_FILES = 8
PREVIEW_MIME = {".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm"}


def file_revision(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@dataclass
class VideoJob:
    id: str
    path: Path
    settings: PerceptionSettings
    status: str = "hashing"
    file_revision: tuple[int, ...] | None = None
    requested_device: str | None = None
    quality: dict | None = None
    media_id: str | None = None
    cache_key: str | None = None
    cache_location: str | None = None
    generation: str | None = None
    person_ids: list[str] = field(default_factory=list)
    default_person_id: str | None = None
    cache_hit: bool = False
    cached_only: bool = False
    error: str | None = None
    duration_s: float = 0.
    frames: list[MotionFrame] = field(default_factory=list)
    times: list[float] = field(default_factory=list)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    worker: PerceptionWorker | None = None
    thread: threading.Thread | None = None

    def public(self):
        return {"id": self.id, "name": self.path.name, "path": str(self.path), "status": self.status,
                "media_id": self.media_id, "cache_key": self.cache_key, "cache_location": self.cache_location,
                "cache_hit": self.cache_hit, "cached_only": self.cached_only, "error": self.error,
                "generation": self.generation, "person_ids": self.person_ids,
                "default_person_id": self.default_person_id,
                "requested_device": self.requested_device, "effective_device": self.settings.device, "duration_s": self.duration_s,
                "processed_frames": len(self.frames), "prefix_s": self.times[-1] if self.times else 0.,
                "perception": self.settings.model_dump(),
                "width": self.frames[0].width if self.frames else None,
                "height": self.frames[0].height if self.frames else None}


class VideoLibrary:
    def __init__(self, data_dir, *, worker_factory=PerceptionWorker):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.index = self.data_dir / "media.json"
        self.cache = TrackingCache(self.data_dir)
        self.worker_factory = worker_factory
        self._lock = threading.RLock()
        self.jobs: dict[str, VideoJob] = {}
        self._inbox_job: tuple[str, str] | None = None
        try:
            self.assets = json.loads(self.index.read_text())
        except (OSError, ValueError):
            self.assets = {}

    def open(self, path, settings: PerceptionSettings, *, force=False):
        path = Path(path).expanduser().resolve()
        if not path.is_file() or path.suffix.lower() not in VIDEO_EXTENSIONS:
            raise ValueError("choose an existing video file (mp4/mov/m4v/webm/mkv/avi)")
        return self._start_job(path, settings, self._extract, force)

    def browser_inbox(self):
        inbox = self.data_dir / "video-inbox"
        browser = inbox / "browser"
        if (inbox.is_dir() and not inbox.is_symlink() and not browser.is_symlink()
                and (not browser.exists() or browser.is_dir())):
            return browser

    def browser_upload_target(self, name, length):
        browser = self.browser_inbox()
        if browser is None:
            raise ValueError("La entrada de videos del equipo no está habilitada.")
        if (len(name) > 120 or name.startswith(".") or "\\" in name or "/" in name
                or any(ord(character) < 32 or ord(character) == 127 for character in name)
                or Path(name).suffix.lower() not in VIDEO_EXTENSIONS):
            raise ValueError("Elegí un video con un nombre válido.")
        browser.mkdir(mode=0o700, exist_ok=True)
        entries = list(islice(browser.iterdir(), BROWSER_INBOX_FILES + 1))
        if (len(entries) >= BROWSER_INBOX_FILES or any(not stat.S_ISREG(item.lstat().st_mode) for item in entries)
                or length + sum(item.lstat().st_size for item in entries) > INBOX_FILE_LIMIT):
            raise ValueError("La carpeta de videos cargados está llena.")
        destination = browser / name
        if destination.exists() or destination.is_symlink():
            raise ValueError("Ya hay un video cargado con ese nombre.")
        return destination

    def _inbox_entries(self):
        inbox = self.data_dir / "video-inbox"
        if inbox.is_symlink():
            return {}
        entries = {}
        browser = self.browser_inbox()
        for folder, limit in [(browser, BROWSER_INBOX_FILES), (inbox, 64)]:
            if folder is None:
                continue
            try:
                with os.scandir(folder) as files:
                    for entry in islice(files, limit):
                        if len(entries) >= 64:
                            return entries
                        if entry.name.startswith(".") or Path(entry.name).suffix.lower() not in VIDEO_EXTENSIONS:
                            continue
                        try:
                            info = entry.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= INBOX_FILE_LIMIT:
                            continue
                        identity = (entry.name, *file_revision(info))
                        ident = sha256(repr(identity).encode()).hexdigest()
                        entries[ident] = Path(entry.path)
            except OSError:
                continue
        return entries

    def inbox_state(self):
        entries = self._inbox_entries()
        with self._lock:
            media_id, job_id = self._inbox_job or (None, None)
            job = self.jobs.get(job_id)
            choices = [{"id": ident, "name": " ".join(entry.name.split())[:120] or "Video"}
                       for ident, entry in sorted(entries.items(), key=lambda item: item[1].name.casefold())
                       if not (job and job.status == "ready" and ident == media_id)]
            return {"choices": choices, "job_id": job_id, "status": job.status if job else None,
                    "busy": any(j.status in PREPARING for j in self.jobs.values()),
                    "browser_upload_limit": INBOX_FILE_LIMIT if self.browser_inbox() else 0}

    def prepare_inbox(self, media_id, previous_job_id, settings):
        with self._lock:
            current_id, job_id = self._inbox_job or (None, None)
            if previous_job_id != job_id:
                raise RevisionConflict("Cambió la preparación de video.")
            path = self._inbox_entries().get(media_id)
            if path is None:
                raise RevisionConflict("El video cambió en la carpeta de preparación.")
            if current_id == media_id and self.jobs[job_id].status == "ready":
                return
            job = self.open(path, settings)
            self._inbox_job = (media_id, job["id"])

    def cancel_inbox(self, job_id):
        with self._lock:
            if self._inbox_job is None or self._inbox_job[1] != job_id:
                raise RevisionConflict("Cambió la preparación de video.")
        self.cancel(job_id)

    def open_cached(self, media_id):
        with self._lock:
            asset = self.assets.get(media_id)
            if asset is None:
                raise ValueError("Ese video no está en la biblioteca del equipo.")
            filename = Path(asset.get("cache_location") or "").name
            cache = re.fullmatch(r"([a-f0-9]{64})\.manifest\.json", filename)
            if cache is None or not asset.get("generation"):
                raise ValueError("El seguimiento guardado de ese video no está disponible.")
            try:
                path = self.asset_path(media_id)
            except ValueError as exc:
                raise ValueError("El archivo original ya no está disponible en el equipo.") from exc
            settings = PerceptionSettings.model_validate(asset["perception"])
            return self._start_job(path.resolve(), settings, self._load_cached, media_id, cache[1], asset["generation"], cached_only=True)

    def _start_job(self, path, settings, runner, *arguments, cached_only=False):
        with self._lock:
            if any(j.status in PREPARING for j in self.jobs.values()):
                raise ValueError("a video extraction is active; cancel it before starting another")
            job = VideoJob(uuid4().hex, path, settings.model_copy(deep=True),
                           file_revision=file_revision(path.lstat()), cached_only=cached_only)
            job.requested_device = settings.device
            self.jobs[job.id] = job
            self._attempt(job)
            job.thread = threading.Thread(target=runner, args=(job, *arguments), daemon=True,
                                          name=f"lab-tracking-{job.id[:6]}")
            job.thread.start()
            return job.public()

    def _load_cached(self, job, media_id, key, generation):
        try:
            if sha256_file(job.path, cancel=job.cancel_event) != media_id:
                raise ValueError("El archivo original cambió desde que se preparó el seguimiento.")
            with self._lock:
                job.media_id = media_id
                job.status = "building"
            cached = self.cache.read(job.path, key)
            if job.cancel_event.is_set():
                raise CacheCancelled("cancelled")
            if (cached is None or cached.manifest.get("generation") != generation
                    or cached.manifest.get("media_sha256") != media_id):
                raise ValueError("El seguimiento guardado falta, cambió o está incompleto.")
            with self._lock:
                job.cache_key = key
                job.cache_hit = True
                self._finish_job(job, cached)
        except Exception as exc:
            self._failed_job(job, exc)
        finally:
            with self._lock:
                self._attempt(job)

    def _extract(self, job, force):
        try:
            media_hash = sha256_file(job.path, cancel=job.cancel_event)
            if job.cancel_event.is_set():
                raise CacheCancelled("cancelled")
            worker = self.worker_factory()
            with self._lock:
                job.media_id = media_hash
                job.status = "probing"
                job.worker = worker
            if hasattr(worker, "resolve_device"):
                effective = worker.resolve_device(job.settings.device)
                job.settings = job.settings.model_copy(update={"device": effective})
            extractor = worker.probe()
            key, metadata = cache_identity(media_hash, job.settings, extractor)
            if job.cancel_event.is_set():
                raise CacheCancelled("cancelled")
            cached = None if force else self.cache.read(job.path, key)
            with self._lock:
                job.cache_key = key
                job.status = "building"
                job.error = self.cache.last_problem
            if cached is None:
                def progress(frame, count):
                    with self._lock:
                        job.frames.append(frame)
                        job.times.append(frame.source_time_s)
                        job.duration_s = frame.source_time_s
                def observations():
                    for message in worker.messages(job.settings, source_id=media_hash, stream_id=job.id, video=job.path):
                        if message.get("type") == "metadata" and message.get("duration_s"):
                            metadata["media_duration_s"] = float(message["duration_s"])
                        if message.get("type") == "frame":
                            yield MotionFrame.model_validate(message["frame"])
                cached = self.cache.write(job.path, key, metadata, observations(),
                                          cancel=job.cancel_event, progress=progress)
            else:
                job.cache_hit = True
            with self._lock:
                self._finish_job(job, cached)
                self.assets[media_hash] = {"id": media_hash, "name": job.path.name, "path": str(job.path),
                                           "duration_s": job.duration_s, "person_ids": sorted(job.quality["persons"]), "perception": job.settings.model_dump(),
                                           "cache_location": job.cache_location, "generation": job.generation,
                                           "default_person_id": job.default_person_id}
                atomic_json(self.index, self.assets)
        except Exception as exc:
            self._failed_job(job, exc)
        finally:
            try:
                with self._lock:
                    self._attempt(job)
            finally:
                if job.worker is not None:
                    job.worker.stop()

    def _finish_job(self, job, cached):
        if job.file_revision != file_revision(job.path.lstat()):
            raise ValueError("El video cambió mientras se preparaba.")
        job.frames = cached.frames
        job.times = [frame.source_time_s for frame in cached.frames]
        job.duration_s = cached.manifest["duration_s"]
        job.cache_location = str(cached.manifest_path)
        job.quality = coverage(job.frames, end_s=job.duration_s)
        job.generation = cached.manifest["generation"]
        job.person_ids = sorted(job.quality["persons"])
        scores = {pid: sum(q["observed_fraction"] for q in person["joints"].values())/17
                  for pid, person in job.quality["persons"].items()}
        job.default_person_id = max(job.person_ids, key=lambda pid: scores[pid]) if job.person_ids else None
        job.error = self.cache.last_problem
        job.status = "ready"

    def _failed_job(self, job, exc):
        with self._lock:
            job.status = "cancelled" if job.cancel_event.is_set() or isinstance(exc, CacheCancelled) else "error"
            job.error = str(exc)

    def _attempt(self, job):
        # Local lightweight record, including rejected/failed candidates.
        with (self.data_dir / "tracking-attempts.jsonl").open("a") as handle:
            handle.write(json.dumps(job.public(), ensure_ascii=False, allow_nan=False)+"\n")

    def quality_report(self, job_id, start_s=0., end_s=None, person_id=None):
        with self._lock:
            job = self.jobs[job_id]
            if job.status != "ready":
                raise ValueError("Esperá a completar el tracking para comparar cobertura.")
            if end_s is None and start_s == 0 and person_id is None:
                return job.quality
            end_s = job.duration_s if end_s is None else end_s
            if not 0 <= start_s < end_s <= job.duration_s:
                raise ValueError("Segmento fuera de la duración disponible")
            return coverage(job.frames, start_s=start_s, end_s=end_s, person_id=person_id)

    def list_assets(self):
        with self._lock:
            return list(self.assets.values())

    def tracked_choices(self, current_job=None):
        """A bounded presentation of completed jobs, without local paths or observations."""
        with self._lock:
            ready = (job for job in reversed(self.jobs.values())
                     if job.id != current_job and job.status == "ready" and job.generation)
            current = self.jobs.get(current_job)
            first = [current] if current and current.status == "ready" and current.generation else []
            return [{"id": job.id, "name": " ".join(job.path.name.split())[:120] or "Video"}
                    for job in [*first, *islice(ready, 32 - len(first))]]

    def saved_choices(self):
        with self._lock:
            ready = {job.media_id for job in self.jobs.values() if job.status == "ready"}
            entries = ((ident, asset) for ident, asset in reversed(self.assets.items())
                       if ident not in ready and re.fullmatch(r"[a-f0-9]{64}", ident)
                       and isinstance(asset, dict) and isinstance(asset.get("path"), str)
                       and asset.get("cache_location") and asset.get("generation"))
            return [{"id": ident, "name": " ".join(Path(asset["path"]).name.split())[:120] or "Video"}
                    for ident, asset in islice(entries, 16)]

    def tracked_job(self, job_id):
        with self._lock:
            job = self.jobs.get(job_id)
            if not job or job.status != "ready" or not job.generation:
                raise ValueError("Ese video ya no está listo para reproducir.")
            return job.public()

    def asset_path(self, media_id):
        """Resolve a persisted library asset, independently of tracking jobs."""
        with self._lock:
            asset = self.assets[media_id]
            path = Path(asset['path'])
        if not path.is_file() or path.is_symlink():
            raise ValueError('Library video unavailable')
        return path

    def snapshot(self, job_id):
        with self._lock:
            return self.jobs[job_id].public()

    def frame_at(self, job_id, position_s):
        with self._lock:
            job = self.jobs[job_id]
            if not job.times or position_s > job.duration_s or (job.status != "ready" and position_s > job.times[-1]):
                return None
            index = bisect_right(job.times, position_s) - 1
            return job.frames[index] if index >= 0 else None

    def frames_between(self, job_id, start_s, end_s):
        with self._lock:
            job = self.jobs[job_id]
            left, right = bisect_right(job.times, start_s), bisect_right(job.times, end_s)
            return job.frames[left:right]

    def spatial_sources(self):
        with self._lock:
            return [{'job_id':job.id,'media_id':job.media_id,'generation':job.generation,
                'cache_key':job.cache_key,'duration_s':job.duration_s,'person_ids':list(job.person_ids),
                'effective_device':job.settings.device} for job in self.jobs.values()
                if job.status=='ready' and job.generation and job.cache_key]

    def spatial_segment(self, job_id, start_s, end_s):
        """Freeze a completed in-memory tracking generation, inclusive boundaries."""
        import math
        from bisect import bisect_left
        if not all(math.isfinite(t) for t in (start_s, end_s)) or not 0 <= start_s < end_s or end_s-start_s>120:
            raise ValueError('Choose a finite spatial segment of at most 120 seconds')
        with self._lock:
            job=self.jobs[job_id]
            if job.status!='ready' or not job.generation or not job.cache_key:
                raise ValueError('Completed identified tracking generation required')
            if end_s>job.duration_s:raise ValueError('Spatial segment outside source duration')
            left,right=bisect_left(job.times,start_s),bisect_right(job.times,end_s)
            frames=[f.model_copy(deep=True) for f in job.frames[left:right]]
            if not frames:raise ValueError('No tracking frames in spatial segment')
            return frames, {'job_id':job.id,'media_id':job.media_id,'cache_key':job.cache_key,
                'generation':job.generation,'effective_device':job.settings.device,
                'start_s':start_s,'end_s':end_s,'verification':'completed_in_memory_generation'}

    def cancel(self, job_id):
        with self._lock:
            job = self.jobs[job_id]
            if job.status in {"ready", "error", "cancelled"}:
                return job.public()
            job.cancel_event.set()
            worker = job.worker
        if worker:
            worker.stop()
        return self.snapshot(job_id)

    def preview_file(self, job_id, generation):
        """Only a current, tracked original deliberately placed in the host inbox."""
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None or job.status != "ready" or job.generation != generation:
                return None
            inbox = self.data_dir.resolve() / "video-inbox"
            mime = PREVIEW_MIME.get(job.path.suffix.lower())
            if not mime or inbox.is_symlink() or job.path.parent not in (inbox, self.browser_inbox()):
                return None
            try:
                info = job.path.lstat()
            except OSError:
                return None
            if (not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= INBOX_FILE_LIMIT
                    or file_revision(info) != job.file_revision):
                return None
            return job.path, info, mime

    def path(self, job_id):
        with self._lock:
            return self.jobs[job_id].path

    def close(self):
        for job_id in list(self.jobs):
            self.cancel(job_id)
        for job in list(self.jobs.values()):
            if job.thread is not None:
                job.thread.join(timeout=5)
