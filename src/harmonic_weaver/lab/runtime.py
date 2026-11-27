"""Single analysis owner, source-clock replay and bounded latest audio output."""
from datetime import datetime, timezone
from dataclasses import replace
import threading
import time

from .audio import ShaperOutput
from .capture import capture_availability
from .store import RevisionConflict
from .contracts import BodyVolumeSettings, Calibration, PerceptionSettings
from .kinematics import observed_xy, torso_scale
from .media import VideoLibrary
from .models import MotionModel
from .perception import LiveCamera
from .transport import Transport
from .quality import current_quality
from .body_volume import BodyVolume, observed_aperture


class LaboratoryRuntime:
    def __init__(self, store, *, library=None, camera=None, audio=None, clock=time.monotonic):
        self.store = store
        self.library = library or VideoLibrary(store.data_dir)
        self.camera = camera or LiveCamera()
        self.audio = audio or ShaperOutput()
        self.clock = clock
        self.transport = Transport(clock=clock)
        self._lock = threading.RLock()
        self._source_lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self.kind = None
        self.job_id = None
        self.source_revision = 0
        self.person_id = None
        self.calibration = None
        self.calibration_notice = None
        self.selection_status = "automatic"
        self._selection_checked = None
        self._selection_explicit = False
        self._autoplay_pending = False
        self.frame = None
        self.features = None
        self.model = None
        self.routes = None
        self.revision = -1
        self.epoch = -1
        self.config_epoch = -1
        self.last_source_time = -1.
        self.last_sequence = None
        self.error = None
        self.restore_error = None
        self.routing = {}
        self.tick_ms = 0.
        self.last_targets = []
        self.diagnostic = {"code": "no_source", "message": "Elegí una fuente."}
        self.body_volume = BodyVolume()

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self.restore_video()
        self._stop.clear()
        self.audio.start()
        self._thread = threading.Thread(target=self._run, daemon=True, name="lab-analysis")
        self._thread.start()

    def restore_video(self):
        video = self.store.last_video()
        if video and self.kind is None:
            try:
                if video.get("library_id"):
                    self.open_saved_video(media_id=video["library_id"], source_revision=self.source_revision)
                else:
                    self.open_video(video["path"], PerceptionSettings.model_validate(video["perception"]))
            except (ValueError, OSError, KeyError) as exc:
                self.restore_error = f"No se pudo recuperar el último video: {exc}"

    def _reset(self):
        self.body_volume.reset()
        if self.model:
            self.model.reset()
        if self.routes:
            self.routes.reset()
        self.features = None
        self.last_sequence = None
        silence = self.model is not None and self.model.preset.pause_behavior == "silence"
        targets = [replace(target, gain=0., release_s=0.) for target in self.last_targets] if silence else []
        self.audio.submit(targets, max(0, self.revision))

    def open_video(self, path, settings, force=False):
        with self._source_lock:
            job = self.library.open(path, settings, force=force)
            return self._activate_video(job, settings)

    def select_tracked_source(self, *, job_id, source_revision):
        with self._source_lock:
            self._expect_source(source_revision)
            if self.kind == "camera":
                raise ValueError("Cerrá la cámara en el laboratorio corporal antes de cambiar a video.")
            job = self.library.tracked_job(job_id)
            if self.kind != "video" or self.job_id != job_id:
                settings = PerceptionSettings.model_validate(job["perception"])
                self._activate_video(job, settings, autoplay=False, library_id=job["media_id"] if job.get("cached_only") else None)

    def publish_browser_video(self, temporary, destination, *, source_revision):
        with self._source_lock:
            self._expect_source(source_revision)
            if self.kind == "camera":
                raise ValueError("Apagá la cámara antes de cargar un video.")
            try:
                destination.hardlink_to(temporary)
            except FileExistsError as exc:
                raise ValueError("Ya hay un video cargado con ese nombre.") from exc

    def prepare_inbox_video(self, *, media_id, previous_job_id, source_revision, settings):
        with self._source_lock:
            self._expect_source(source_revision)
            if self.kind == "camera":
                raise ValueError("Apagá la cámara antes de preparar seguimiento de video.")
            self.library.prepare_inbox(media_id, previous_job_id, settings)

    def open_saved_video(self, *, media_id, source_revision):
        with self._source_lock:
            self._expect_source(source_revision)
            if self.kind == "camera":
                raise ValueError("Apagá la cámara antes de elegir un video.")
            if self.kind == "video":
                current = self.library.snapshot(self.job_id)
                if current.get("media_id") == media_id and current["status"] == "ready":
                    return current
            job = self.library.open_cached(media_id)
            settings = PerceptionSettings.model_validate(job["perception"])
            return self._activate_video(job, settings, autoplay=False, library_id=media_id)

    def _activate_video(self, job, settings, *, autoplay=None, library_id=None):
        self.camera.close()
        with self._lock:
            self.kind, self.job_id = "video", job["id"]
            self.source_revision += 1
            self.person_id, self.calibration, self.frame = None, None, None
            self.calibration_notice = None
            self.selection_status = "automatic"
            self._selection_checked = None
            self._selection_explicit = False
            self.model = None
            self.transport.reset()
            self._autoplay_pending = self.store.source_preferences()["autoplay_video"] if autoplay is None else autoplay
            self._reset()
            self.store.record_event("source", {"kind":"video", "job":job, "perception":settings.model_dump()})
        remembered = {"path": job["path"], "perception": settings.model_dump()}
        if library_id is not None:
            remembered["library_id"] = library_id
        self.store.remember_video(remembered)
        self.restore_error = None
        return job

    def open_camera(self, index, settings, *, device_path=None, device_id=None, expected_revision=None):
        with self._source_lock:
            self._expect_source(expected_revision)
            if expected_revision is not None and self.kind == "camera":
                current = self.camera.snapshot()
                if current.get("device_id") == device_id and (device_id is not None or current.get("index") == index):
                    if (current.get("status") in {"warming", "ready"}
                            and current.get("rotation_degrees") == settings.camera_rotation_degrees
                            and (current.get("sample_age_ms") or 0) <= 2000):
                        return current
                    if current.get("perception"):
                        settings = PerceptionSettings.model_validate(current["perception"]).model_copy(
                            update={"camera_rotation_degrees": settings.camera_rotation_degrees})
            return self._activate_camera(index, settings, device_path=device_path, device_id=device_id)

    def _activate_camera(self, index, settings, *, device_path, device_id):
        if device_path is None:
            self.camera.start(index,settings)
        else:
            self.camera.start(index,settings,device_path=device_path,device_id=device_id)
        with self._lock:
            self.kind, self.job_id = "camera", None
            self.source_revision += 1
            self.person_id, self.calibration, self.frame = None, None, None
            self.calibration_notice = None
            self.selection_status = "automatic"
            self._selection_checked = None
            self._selection_explicit = False
            self.model = None
            self._autoplay_pending = False
            self.transport.reset(playing=True)
            self._reset()
            self.store.record_event("source", {"kind":"camera", "index":index, "perception":settings.model_dump()})
        self.store.remember_video(None)
        return self.camera.snapshot()

    def close_source(self, *, expected_revision=None, camera_only=False):
        with self._source_lock:
            self._expect_source(expected_revision)
            if camera_only and self.kind != "camera":
                raise RevisionConflict("La fuente actual ya no es una cámara.")
            self._close_source()

    def _expect_source(self, revision):
        if revision is not None and revision != self.source_revision:
            raise RevisionConflict("La fuente de movimiento cambió.")

    def _close_source(self):
        self.store.remember_video(None)
        self.camera.close()
        if self.job_id:
            self.library.cancel(self.job_id)
        with self._lock:
            self.kind, self.job_id = None, None
            self.source_revision += 1
            self._autoplay_pending = False
            self.frame, self.person_id, self.calibration = None, None, None
            self.calibration_notice = None
            self.transport.reset()
            self._reset()
            self.model = None
            self.store.record_event("source", {"kind":None})

    def control(self, *, playing=None, position_s=None, loop=None, tracked_prefix=None):
        with self._lock:
            if tracked_prefix is not None:
                if self.kind != "video":
                    raise ValueError("only file sources support tracked-prefix loops")
                metadata = self.library.snapshot(self.job_id)
                prefix = metadata.get("prefix_s", 0.)
                if tracked_prefix and (metadata["status"] not in {"building", "ready"} or not prefix or prefix <= 0):
                    raise ValueError("wait for a non-empty tracked prefix")
                self.transport.loop_end_s = prefix if tracked_prefix else None
                if tracked_prefix:
                    self.transport.loop = True
                self.transport.seek(self.transport.position())
            if playing is not None or position_s is not None or tracked_prefix is not None:
                self._autoplay_pending = False
            if position_s is not None:
                if self.kind != "video":
                    raise ValueError("only file sources support seek")
                self.transport.seek(position_s)
            if loop is not None:
                self.transport.loop = loop
                if not loop:
                    self.transport.loop_end_s = None
            if playing is not None:
                self.transport.play(playing)
            self._reset()
            self.store.record_event("transport", {"playing":self.transport.playing,
                "position_s":self.transport.position(), "loop":self.transport.loop,
                "loop_end_s":self.transport.loop_end_s, "epoch":self.transport.epoch})
        return self.snapshot()

    def play_tracked_video(self, *, job_id, generation, expected_epoch, playing):
        """Apply a projection's play/pause to the video generation it observed."""
        with self._lock:
            self._tracked_video(job_id, generation, expected_epoch)
            if self.transport.playing != playing:
                self.control(playing=playing)

    def _tracked_video(self, job_id, generation, expected_epoch):
        if self.kind != "video" or self.job_id != job_id:
            raise RevisionConflict("La fuente de video cambió.")
        job = self.library.snapshot(self.job_id)
        self.transport.position()
        if (job["status"] != "ready" or job.get("generation") != generation or
                self.transport.epoch != expected_epoch):
            raise RevisionConflict("La reproducción de video cambió.")
        return job

    def preview_file(self, job_id, generation):
        with self._lock:
            if self.kind != "video" or self.job_id != job_id:
                return None
            return self.library.preview_file(job_id, generation)

    def video_preview(self, job_id, generation):
        with self._lock:
            if self.preview_file(job_id, generation) is None:
                return None
            position = self.transport.position()
            return {"jobId": job_id, "generation": generation, "epoch": self.transport.epoch,
                    "playing": self.transport.playing,
                    "position": int(position * 4) / 4 if self.transport.playing else position}

    def seek_tracked_video(self, *, job_id, generation, expected_epoch, position_s):
        with self._lock:
            job = self._tracked_video(job_id, generation, expected_epoch)
            duration = min(job["duration_s"], self.transport.boundary() or job["duration_s"])
            if not 0 <= position_s <= duration:
                raise ValueError("La posición está fuera del video disponible.")
            self.control(position_s=position_s)

    def select_tracked_person(self, *, job_id, generation, expected_epoch, person_id, previous_person_id):
        with self._lock:
            job = self._tracked_video(job_id, generation, expected_epoch)
            if self.person_id != previous_person_id:
                raise RevisionConflict("La persona seleccionada cambió.")
            if person_id not in job.get("person_ids", []):
                raise ValueError("Elegí una persona detectada en este video.")
            if self.person_id != person_id or not self._selection_explicit:
                self.select_person(person_id)

    def calibrate_tracked_video(self, *, job_id, generation, expected_epoch, person_id, previous_calibration_id):
        with self._lock:
            self._tracked_video(job_id, generation, expected_epoch)
            calibration_id = self.calibration.id if self.calibration else None
            if self.person_id != person_id or calibration_id != previous_calibration_id:
                raise RevisionConflict("Cambió la persona o la calibración del video.")
            if self.frame is None or self.epoch != expected_epoch:
                raise RevisionConflict("Esperá el seguimiento del fotograma actual.")
            return self.calibrate()

    def _live_frame(self, camera):
        frame = self.frame
        if (self.kind != "camera" or frame is None or self.epoch != self.transport.epoch
                or camera.get("status") != "ready" or frame.stream_id != camera.get("stream_id")):
            return None
        captured = frame.captured_monotonic_s or frame.available_monotonic_s
        return frame if 0 <= self.clock() - captured < 1.0 else None

    def _camera_tracking(self, camera):
        if self.kind != "camera" or not camera.get("stream_id"):
            return None
        frame = self._live_frame(camera)
        people = sorted(frame.persons, key=lambda person: person.person_id)[:32] if frame else []
        selected = next((person for person in people if person.person_id == self.person_id), None)
        return {"stream_id": camera["stream_id"], "person_id": self.person_id,
                "person_ids": [person.person_id for person in people],
                "calibration_id": self.calibration.id if self.calibration else None,
                "calibrated": selected is not None and self.calibration is not None
                    and self.calibration.stream_id == frame.stream_id and self._calibration_matches(self.calibration),
                "can_calibrate": selected is not None and torso_scale(observed_xy(selected)) is not None}

    def _expect_camera_frame(self, source_revision, stream_id):
        self._expect_source(source_revision)
        frame = self._live_frame(self.camera.snapshot())
        if frame is None or frame.stream_id != stream_id:
            raise RevisionConflict("Esperá el seguimiento actual de la cámara.")
        return frame

    def select_camera_person(self, *, source_revision, stream_id, person_id, previous_person_id):
        with self._source_lock, self._lock:
            frame = self._expect_camera_frame(source_revision, stream_id)
            if self.person_id != previous_person_id or not any(person.person_id == person_id for person in frame.persons):
                raise RevisionConflict("Cambió la persona detectada en la cámara.")
            if self.person_id != person_id or not self._selection_explicit:
                self.select_person(person_id)

    def calibrate_camera_person(self, *, source_revision, stream_id, person_id, previous_calibration_id):
        with self._source_lock, self._lock:
            frame = self._expect_camera_frame(source_revision, stream_id)
            calibration_id = self.calibration.id if self.calibration else None
            selected = next((person for person in frame.persons if person.person_id == person_id), None)
            if self.person_id != person_id or calibration_id != previous_calibration_id:
                raise RevisionConflict("Cambió la persona o la calibración de la cámara.")
            if selected is None or torso_scale(observed_xy(selected)) is None:
                raise RevisionConflict("Esperá a que se vean los hombros y las caderas de la persona.")
            return self.calibrate()

    def select_person(self, person_id):
        with self._lock:
            known = {p.person_id for p in self.frame.persons} if self.frame else set()
            metadata = self.library.snapshot(self.job_id) if self.kind == "video" else None
            if metadata:
                known.update(metadata.get("person_ids", []))
            if person_id not in known:
                raise ValueError("Elegí una persona detectada en esta fuente.")
            generation_changed = (metadata and metadata["status"] == "ready" and
                (metadata.get("cache_key"), metadata.get("generation")) != self._selection_checked)
            same_person = person_id == self.person_id and not generation_changed
            self.person_id = person_id
            self.selection_status = "explicit"
            self._selection_explicit = True
            self._remember_selection(metadata)
            self.calibration_notice = None
            if not same_person:
                self.calibration = None
                self.model = None
                self._reset()
            self.store.record_event("person", {"person_id":person_id})

    def _remember_selection(self, metadata):
        if metadata and metadata["status"] == "ready" and metadata.get("generation"):
            self.store.remember_source_selection(metadata["media_id"], metadata["cache_key"],
                                                  metadata["generation"], self.person_id)
            self._selection_checked = (metadata["cache_key"], metadata["generation"])

    def _resolve_selection(self, metadata, current):
        if metadata and metadata["status"] == "ready" and metadata.get("generation"):
            key = (metadata["cache_key"], metadata["generation"])
            if self._selection_checked != key:
                if self._selection_explicit:
                    self._remember_selection(metadata)
                else:
                    saved = self.store.source_selection(metadata["media_id"])
                    self._selection_checked = key
                    if saved and ((saved["cache_key"], saved["generation"]) == key and
                                  saved["person_id"] in metadata.get("person_ids", [])):
                        self.person_id = saved["person_id"]
                        self.selection_status = "restored"
                    else:
                        mode = self.store.source_preferences()["default_person"]
                        ids = metadata.get("person_ids", [])
                        self.person_id = (metadata.get("default_person_id") or (ids[0] if ids else None)) if mode == "best_coverage" else (ids[0] if ids else None)
                        self.selection_status = "automatic_changed" if saved else "automatic"
        if (self.kind == "camera" and not self._selection_explicit and current and current.persons
                and self.person_id is not None
                and all(person.person_id != self.person_id for person in current.persons)):
            # Live tracking can renew a slot generation after loss/reacquisition.
            # Keep explicit selections pinned; automatic selection follows a
            # currently observed body, with scale/history reset by tick().
            self.person_id = None
            self.selection_status = "automatic_changed"
        if self.person_id is None and current and current.persons:
            people = sorted(current.persons, key=lambda p: p.person_id)
            if self.store.source_preferences()["default_person"] == "best_coverage":
                selected = max(people, key=lambda p: sum(j.state == "observed" and j.position is not None for j in p.joints))
            else:
                selected = people[0]
            self.person_id = selected.person_id

    def calibrate(self, calibration_id=None):
        with self._lock:
            if self.frame is None or self.person_id is None:
                raise ValueError("wait for a tracked person before calibrating")
            if calibration_id:
                previous = next((c for c in self.store.calibrations() if c["id"] == calibration_id), None)
                if previous is None:
                    raise KeyError(calibration_id)
                scale = previous["torso_scale"]
                provenance, policy = f"explicit reuse of {calibration_id}", "reuse_explicit"
            else:
                person = next((p for p in self.frame.persons if p.person_id == self.person_id), None)
                scale = torso_scale(observed_xy(person))
                if scale is None:
                    raise ValueError("both shoulders and hips must be observed to measure torso scale")
                provenance, policy = f"observed torso at source time {self.frame.source_time_s:.6f}", "new_source"
            self.calibration = Calibration(source_id=self.frame.source_id, person_id=self.person_id,
                stream_id=self.frame.stream_id, torso_scale=scale,
                measured_at=datetime.now(timezone.utc).isoformat(), provenance=provenance, policy=policy)
            self.store.save_calibration(self.calibration)
            self.calibration_notice = None
            self.model = None
            self._reset()
            return self.calibration.model_dump()

    def calibration_snapshot(self):
        """Attach a capture binding to old calibrations without remeasuring scale."""
        with self._lock:
            if self.calibration is None:
                return None
            saved = self.calibration.model_copy(deep=True)
            if self._calibration_matches(saved):
                saved.stream_id = self.frame.stream_id
            return saved

    def _calibration_matches(self, calibration):
        return bool(self.frame is not None and self.person_id is not None
            and calibration.source_id == self.frame.source_id
            and calibration.person_id == self.person_id
            and (calibration.stream_id is None or calibration.stream_id == self.frame.stream_id))

    def save_preset(self, preset, *, overwrite=False):
        with self._lock:
            # An explicitly imported snapshot stays intact. Saving the current
            # instrument captures its active scale, including a deliberate None.
            if "calibration" not in preset.model_fields_set:
                preset = preset.model_copy(deep=True)
                preset.calibration = self.calibration_snapshot()
            return self.store.save(preset, overwrite=overwrite)

    def _expect_preset_body(self, source_revision, person_id, calibration_id):
        if source_revision != self.source_revision:
            raise RevisionConflict("La fuente de movimiento cambió.")
        if (person_id != self.person_id
                or calibration_id != (self.calibration.id if self.calibration else None)):
            raise RevisionConflict("La persona o su calibración cambió.")

    def save_preset_copy(self, name, expected_revision, *, source_revision, person_id, calibration_id):
        with self._source_lock, self._lock:
            self._expect_preset_body(source_revision, person_id, calibration_id)
            return self.store.save_preset_copy(name, expected_revision, calibration=self.calibration_snapshot())

    def replace_saved_preset(self, preset_id, version, expected_revision, *, source_revision, person_id, calibration_id):
        with self._source_lock, self._lock:
            self._expect_preset_body(source_revision, person_id, calibration_id)
            return self.store.replace_saved_preset(preset_id, version, expected_revision,
                                                   calibration=self.calibration_snapshot())

    def apply_saved_preset(self, preset, expected_revision, calibration_policy, *, source_revision, person_id, calibration_id):
        with self._source_lock, self._lock:
            self._expect_preset_body(source_revision, person_id, calibration_id)
            return self.apply_preset(preset, expected_revision, calibration_policy)

    def apply_preset(self, preset, expected_revision, calibration_policy="auto"):
        with self._lock:
            saved = preset.calibration
            if calibration_policy == "auto" and saved and self.frame is not None and not self._calibration_matches(saved):
                raise ValueError("El preset trae una calibración de otra fuente/persona o generación de tracking. Elegí traerla o conservar la actual.")
            if calibration_policy == "saved" and (saved is None or self.frame is None or self.person_id is None):
                raise ValueError("Para traer la calibración guardada, abrí una fuente y elegí una persona.")
            chosen = self.calibration_snapshot()
            applied = preset.model_copy(deep=True)
            if saved and calibration_policy != "current":
                if self._calibration_matches(saved):
                    chosen = saved.model_copy(deep=True)
                    chosen.stream_id = self.frame.stream_id
                elif calibration_policy == "saved":
                    chosen = Calibration(source_id=self.frame.source_id, person_id=self.person_id,
                        stream_id=self.frame.stream_id, torso_scale=saved.torso_scale,
                        measured_at=datetime.now(timezone.utc).isoformat(),
                        provenance=f"explicit reuse of preset {preset.id} calibration {saved.id}", policy="reuse_explicit")
                else:
                    # Applying before opening a source keeps the snapshot pending.
                    chosen = None
            applied.calibration = chosen or (saved if calibration_policy == "auto" and self.frame is None else None)
            # Validate/compile and check revision before changing active scale.
            self.store.edit(applied, expected_revision, reason="preset_apply")
            if chosen is not None and chosen != self.calibration:
                self.store.save_calibration(chosen)
            self.calibration = chosen
            self.store.set_runtime(calibration_id=chosen.id if chosen else None)
            self.calibration_notice = None
            self._reset()
            self.model = None
            return {**self.store.snapshot(), **self.snapshot()}

    def tick(self):
        started = self.clock()
        with self._lock:
            preset, revision, prepared = self.store.configuration()
            config_epoch = self.store.analysis_epoch()
            if config_epoch != self.config_epoch:
                self._reset()
                self.config_epoch = config_epoch
            if self.model is None or self.model.preset.algorithm != preset.algorithm:
                self.model = MotionModel(preset, self.calibration.torso_scale if self.calibration else None)
                self._reset()
            elif self.model.preset.response != preset.response:
                # Response changes preserve causal motion history. The frozen
                # controller owns its envelope settings; reset it explicitly.
                self.model.preset = preset.model_copy(deep=True)
                if self.model.baseline:
                    self.model.baseline.preset = preset.model_copy(deep=True)
                    self.model.baseline.reset()
            self.model.preset = preset.model_copy(deep=True)
            if revision != self.revision:
                if prepared is not None:
                    prepared.inherit_state(self.routes)
                self.routes, self.revision = prepared, revision
                if self.routes is None:
                    raise ValueError("runtime requires SessionStore(prepare=PreparedRoutes)")
            metadata = self.library.snapshot(self.job_id) if self.kind == "video" else None
            if metadata:
                self.transport.duration_s = metadata["duration_s"] if metadata["status"] == "ready" else 0.
                if self._autoplay_pending and metadata["status"] == "ready":
                    self.transport.play(True)
                    self._autoplay_pending = False
            position = self.transport.position()
            if self.transport.epoch != self.epoch:
                self._reset()
                self.epoch = self.transport.epoch
                self.last_source_time = position-1e-8
            frames = []
            if self.kind == "video":
                current = self.library.frame_at(self.job_id, position)
                if self.transport.playing:
                    frames = self.library.frames_between(self.job_id, self.last_source_time, position)
                    if len(frames) > 120:
                        self._reset()
                        frames = frames[-1:]
                self.last_source_time = position
            elif self.kind == "camera":
                current = self.camera.latest()
                if current and (started-(current.captured_monotonic_s or current.available_monotonic_s) > preset.algorithm.max_gap_s):
                    current = None
                if current and current.sequence != self.last_sequence and self.transport.playing:
                    frames = [current]
                    self.last_sequence = current.sequence
                position = current.source_time_s if current else 0.
            else:
                current = None
            self.frame = current
            previous_person = self.person_id
            self._resolve_selection(metadata, current)
            if previous_person != self.person_id:
                if self.calibration is not None:
                    self.calibration_notice = "La elección automática cambió de cuerpo: se descartó la escala activa. Calibrá este cuerpo si tu modelo requiere escala."
                self.calibration = None
                self._reset()
                # reset() preserves scale; a different body needs a fresh model.
                if self.model.scale is not None:
                    self.model = MotionModel(preset, None)
            if self.calibration is None and preset.calibration is not None and self._calibration_matches(preset.calibration):
                self.calibration = preset.calibration.model_copy(deep=True)
                self.calibration_notice = None
                self.store.save_calibration(self.calibration)
                self.model = MotionModel(preset, self.calibration.torso_scale)
                self._reset()
            valid = current is not None and any(p.person_id == self.person_id for p in current.persons)
            if self.kind == "video" and current:
                valid &= position-current.source_time_s <= preset.algorithm.max_gap_s
            if self.transport.playing and valid:
                for frame in frames:
                    self.features = self.model.observe(frame, self.person_id, started)
                self.features = self.model.tick(started)
                body = self.body_volume.update(current, self.person_id, preset.body_volume, started)
                targets, self.routing = self.routes.evaluate(self.features, started,
                    body_level=body["level"] if body["state"] == "observed" else None)
                self.last_targets = targets
                self.audio.submit(targets, revision)
            else:
                self._reset()
            audio = self.audio.snapshot()["shaper"]
            state = dict(source_id=current.source_id if current else None, person_id=self.person_id,
                         calibration_id=self.calibration.id if self.calibration else None,
                         position_s=position, playing=self.transport.playing, loop=self.transport.loop,
                         loop_end_s=self.transport.loop_end_s,
                         status="playing" if self.transport.playing and valid else "waiting" if self.transport.playing else "paused",
                         error=None)
            if audio["applied_revision"] is not None and audio["applied_revision"] >= 0:
                state["applied_revision"] = audio["applied_revision"]
            self._diagnose(preset, valid, audio, metadata)
            self.store.set_runtime(**state)
            self.error = None
            self.tick_ms = (self.clock()-started)*1000

    def _diagnose(self, preset, valid, audio, metadata):
        signals = self.features.signals if self.features else {}
        missing = {k: v.reason or "Sin observación o historia suficiente"
                   for k, v in signals.items() if v.state != "observed"}
        observed = sum(v.state == "observed" for v in signals.values())
        routed = {term.source for route in self.routes.routes for term in route.terms} if self.routes else set()
        routed_missing = {name: missing.get(name, "La señal no está disponible en este modelo")
                          for name in sorted(routed) if name not in signals or signals[name].state != "observed" or signals[name].value is None}
        routed_observed = len(routed)-len(routed_missing)
        code, message = "active", "Modelo activo: señales disponibles."
        if self.kind is None:
            code, message = "no_source", "Elegí un video o cámara."
        elif metadata and metadata["status"] in {"error", "cancelled"}:
            code, message = "source_error", "Tracking detenido; revisá la fuente o recuperá con CPU."
        elif not valid:
            code, message = "tracking_missing", "Esperando tracking de la persona seleccionada."
        elif preset.algorithm.id != "baseline" and self.calibration is None:
            code, message = "calibration_required", "Calibrá la escala con hombros y caderas visibles."
        elif not self.transport.playing:
            code, message = "paused", "Fuente pausada."
        elif not observed:
            code, message = "warming_or_missing", "Acumulando historia o faltan articulaciones para este modelo."
        elif self.routing.get("invalid_voices"):
            code, message = "partial", "Algunas voces no tienen todas sus señales válidas; revisá los ruteos."
        elif not any(t.gain > 1e-6 for t in self.last_targets):
            code, message = "silent_mapping", "Hay señales; el movimiento, mute/solo o mapeo produce silencio."
        self.diagnostic = {"code": code, "message": message, "observed_signals": observed,
                           "missing_signals": missing, "routed_missing_signals":routed_missing,
                           "routed_observed_signals":routed_observed, "routed_signal_count":len(routed),
                           "pose": current_quality(self.frame, self.person_id),
                           "audio_error": audio.get("error"),
                           "audio_status": "disabled" if audio.get("audio_disabled") else
                                           "unavailable" if audio.get("error") else "connected"}

    def retry_cpu(self, job_id):
        with self._source_lock:
            if self.kind != "video" or self.job_id != job_id:
                raise ValueError("La fuente cambió; seleccioná el video que querés recuperar.")
            job = self.library.snapshot(job_id)
            if job["status"] not in {"error", "cancelled", "ready"}:
                raise ValueError("Cancelá la extracción activa antes de recuperar.")
            settings = PerceptionSettings.model_validate(job["perception"])
            settings.device = "cpu"
            return self.open_video(job["path"], settings)

    def _run(self):
        while not self._stop.is_set():
            start = self.clock()
            try:
                self.tick()
            except Exception as exc:
                with self._lock:
                    self.error = f"{type(exc).__name__}: {exc}"
                    self.audio.submit([], max(0, self.revision))
                    self.store.set_runtime(status="error", error=self.error)
            self._stop.wait(max(0., 1/60-(self.clock()-start)))

    def capture_preview(self):
        with self._lock:
            return self.camera.capture_preview() if self.kind=='camera' else None

    def mark(self, text, *, category="note", observation=None):
        # Match the stored observation epoch, not an unprocessed seek/loop.
        with self._lock, self.store._lock:
            from .capture import CaptureSession
            identity=CaptureSession.source_identity(self.snapshot()["source"])
            self.store.mark(text, category=category,
                            observed_epoch=self.epoch if self.epoch>=0 else None,
                            transport_epoch=self.transport.epoch,
                            frame_time_s=self.frame.source_time_s if self.frame else None,
                            source_identity=identity, observation=observation)

    def _observation_frame(self):
        if self.kind == "camera":
            return self._live_frame(self.camera.snapshot())
        if self.kind == "video" and self.epoch == self.transport.epoch:
            return self.frame
        return None

    def _observation_identity(self, frame):
        if frame is None or not any(person.person_id == self.person_id for person in frame.persons):
            return None
        return {"source_revision": self.source_revision, "epoch": self.transport.epoch,
                "stream_id": frame.stream_id, "person_id": self.person_id}

    def experience_mark_target(self):
        with self._lock:
            return self._observation_identity(self._observation_frame())

    def _body_pose_frame(self, preset):
        frame = self._observation_frame()
        if frame is not None and self.kind == "video":
            if self.transport.position() - frame.source_time_s > preset.algorithm.max_gap_s:
                return None
        return frame

    def body_pose_target(self):
        with self._lock:
            preset, _, _ = self.store.configuration()
            frame = self._body_pose_frame(preset)
            ratio, _ = observed_aperture(frame, self.person_id)
            return self._observation_identity(frame) if ratio is not None else None

    def capture_body_pose(self, posture, revision, target):
        with self._source_lock, self._lock:
            preset, current_revision, _ = self.store.configuration()
            frame = self._body_pose_frame(preset)
            if revision != current_revision:
                raise RevisionConflict("La configuración cambió en otra interfaz.")
            if target != self._observation_identity(frame):
                raise RevisionConflict("Cambió la persona o la fuente que estabas observando.")
            ratio, reason = observed_aperture(frame, self.person_id)
            if ratio is None:
                raise RevisionConflict(reason)
            settings = preset.body_volume.model_dump()
            settings[posture + "_ratio"] = ratio
            updated = preset.model_copy(update={"body_volume": BodyVolumeSettings.model_validate(settings)})
            return self.store.edit(updated, revision, reason="body_pose")

    def mark_experience(self, **target):
        with self._source_lock, self._lock:
            if target != self.experience_mark_target():
                raise RevisionConflict("Cambió la persona o el seguimiento que ibas a marcar.")
            self.mark("Se siente bien", category="experience", observation={
                "source_id":self.frame.source_id, "person_id":self.person_id,
                "calibration_id":self.calibration.id if self.calibration else None,
            })

    def capture_boundary(self, *, recording_revision=None, record_camera=False):
        # Same lock order as tick: runtime before store. No disk writer here.
        with self._lock, self.store._lock:
            self._expect_source(recording_revision)
            state = self.snapshot()
            if recording_revision is not None:
                availability = capture_availability(state)
                if availability == "audio_disabled":
                    raise ValueError("Activá el audio del laboratorio antes de grabar.")
                if availability not in {"camera", "video"} or (record_camera and availability != "camera"):
                    raise RevisionConflict("La fuente de grabación ya no está lista.")
            boundary = self.store.event_boundary()
            boundary["state"].update(state)
            return boundary

    def snapshot(self):
        with self._lock:
            camera = self.camera.snapshot() if self.kind == "camera" else None
            calibratable = False
            if self.kind == "video" and self.frame is not None and self.epoch == self.transport.epoch:
                person = next((item for item in self.frame.persons if item.person_id == self.person_id), None)
                calibratable = person is not None and torso_scale(observed_xy(person)) is not None
            return {"source": {"kind":self.kind, "revision":self.source_revision,
                               "job":self.library.snapshot(self.job_id) if self.job_id else None,
                               "camera":camera},
                    "motion_frame":self.frame.model_dump() if self.frame else None,
                    "conditioned_motion_frame":self.model.conditioned_frame.model_dump() if self.model and self.model.conditioned_frame else None,
                    "features":self.features.model_dump() if self.features else None,
                    "calibration":self.calibration.model_dump() if self.calibration else None,
                    "calibration_notice":self.calibration_notice,
                    "runtime":{"tick_ms":self.tick_ms, "error":self.restore_error or self.error, "routing":self.routing,
                               "body_volume":self.body_volume.diagnostic,
                               "epoch":self.transport.epoch, "playing":self.transport.playing, "observed_epoch":self.epoch if self.epoch>=0 else None, "diagnostic":self.diagnostic,
                               "video_anchor_s":self.transport.anchor_position if self.kind=="video" else None,
                               "video_boundary_s":self.transport.boundary() if self.kind=="video" else None,
                               "person_id":self.person_id,
                               "camera_tracking":self._camera_tracking(camera) if camera is not None else None,
                               "selection_status":self.selection_status, "can_confirm_person":True,
                               "can_calibrate_video":calibratable}, **self.audio.snapshot()}

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        self.audio.close()
        self.camera.close()
        self.library.close()
