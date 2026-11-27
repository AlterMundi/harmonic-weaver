"""Transactional presets and light session journal; never stores live observations."""
from __future__ import annotations

import json
import math
from hashlib import sha256
from pathlib import Path
import sqlite3
import threading
import time
from typing import Callable
from uuid import uuid4

from .contracts import FACE_HOME_HZ, Calibration, Preset, SessionEvent, SessionState

_CONFIGURATION_CALIBRATION = object()


class RevisionConflict(ValueError):
    pass


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _macro_field(data, path):
    """Walk numeric configuration fields, not Python expressions or object attributes."""
    parts = path.split(".")
    if parts[0] not in {"fundamental_hz", "master", "expression", "expression_window_s", "transient_mix", "transient_decay_s", "release_ms", "algorithm", "response", "voices", "routes", "visual"}:
        raise ValueError(f"macro path is not a configurable field: {path}")
    owner = data
    try:
        for part in parts[:-1]:
            owner = owner[int(part)] if isinstance(owner, list) else owner[part]
        key = int(parts[-1]) if isinstance(owner, list) else parts[-1]
        value = owner[key]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ValueError(f"invalid macro path: {path}") from exc
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"macro target must be numeric: {path}")
    # IDs and schema versions are numeric but not continuously adjustable.
    if str(key) in {"id", "version", "schema_version", "voice"}:
        raise ValueError(f"macro target is an identifier: {path}")
    return owner, key


def validate_macros(preset: Preset):
    data = preset.model_dump()
    for macro in preset.macros:
        for target in macro.targets:
            owner, key = _macro_field(data, target.path)
            original = owner[key]
            for bound in (target.minimum, target.maximum):
                owner[key] = int(bound) if isinstance(original, int) and bound.is_integer() else bound
                Preset.model_validate(data)
            owner[key] = original


class SessionStore:
    def __init__(self, data_dir: Path, *, prepare: Callable | None = None):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.data_dir / "laboratory.sqlite3", check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS presets (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS settings (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS calibrations (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events (sequence INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT NOT NULL);
        """)
        self.prepare = prepare or (lambda preset: None)
        row = self._db.execute("SELECT payload FROM settings WHERE id='configuration'").fetchone()
        stored = json.loads(row[0]) if row else None
        self.preset = Preset.model_validate(stored["preset"]) if stored else Preset()
        self.prepared = self._prepare(self.preset)
        revision = stored["revision"] if stored else 0
        self.state = SessionState(desired_revision=revision)
        self._undo: list[Preset] = []
        self._redo: list[Preset] = []
        self._preset_choices = None
        self._experience_marks = 0

    def _prepare(self, preset):
        validate_macros(preset)
        return self.prepare(preset.model_copy(deep=True))

    def close(self):
        with self._lock:
            self._db.close()

    def _event(self, kind, payload, revision=None, *, source_time_s=None):
        event = SessionEvent(session_id=self.state.session_id,
                             monotonic_s=time.monotonic(),
                             source_time_s=self.state.position_s if source_time_s is None else source_time_s,
                             kind=kind, revision=self.state.desired_revision if revision is None else revision,
                             payload={"source_id": self.state.source_id, "person_id": self.state.person_id,
                                      "calibration_id": self.state.calibration_id, **payload})
        self._db.execute("INSERT INTO events(payload) VALUES (?)", (event.model_dump_json(),))

    def record_event(self, kind, payload):
        with self._lock, self._db:
            self._event(kind, payload)

    def event_boundary(self):
        with self._lock:
            cursor = self._db.execute("SELECT COALESCE(MAX(sequence),0) FROM events").fetchone()[0]
            return {"cursor": cursor, "state": self.snapshot(), "calibrations": self.calibrations()}

    def events_since(self, cursor, limit=256):
        with self._lock:
            rows = self._db.execute("SELECT sequence,payload FROM events WHERE sequence>? ORDER BY sequence LIMIT ?",
                                    (cursor,min(max(limit,1),1000))).fetchall()
            return [{"sequence":seq,"event":json.loads(payload)} for seq,payload in rows]

    def snapshot(self):
        with self._lock:
            return {"preset": self.preset.model_dump(), "session": self.state.model_dump(),
                    "can_undo": bool(self._undo), "can_redo": bool(self._redo)}

    def configuration(self):
        with self._lock:
            return self.preset.model_copy(deep=True), self.state.desired_revision, self.prepared

    def face_tuning(self):
        with self._lock:
            row = self._db.execute("SELECT payload FROM settings WHERE id='face_tuning'").fetchone()
            tuning = json.loads(row[0]) if row else {"fundamental_hz": FACE_HOME_HZ, "revision": 0}
            return {"session_id": self.state.session_id, **tuning}

    def set_face_tuning(self, command):
        with self._lock:
            current = self.face_tuning()
            if command.session_id != current["session_id"] or command.revision != current["revision"]:
                raise RevisionConflict("Cambió la afinación del espejo.")
            frequency = round(command.fundamental_hz, 1)
            if frequency == current["fundamental_hz"]:
                return current
            tuning = {"fundamental_hz": frequency, "revision": command.revision + 1}
            with self._db:
                self._db.execute("INSERT OR REPLACE INTO settings(id,payload) VALUES ('face_tuning',?)",
                                 (_json(tuning),))
            return {**current, **tuning}

    def analysis_epoch(self):
        with self._lock:
            return self.state.analysis_epoch

    def edit(self, preset: Preset, expected_revision: int, *, reason="edit", history=True):
        prepared = self._prepare(preset)  # potentially costly compile outside producer lock
        with self._lock:
            if expected_revision != self.state.desired_revision:
                raise RevisionConflict(f"expected revision {expected_revision}, current {self.state.desired_revision}")
            revision = expected_revision + 1
            with self._db:
                self._db.execute("INSERT OR REPLACE INTO settings(id,payload) VALUES ('configuration',?)",
                                 (_json({"preset": preset.model_dump(), "revision": revision}),))
                self._event("configuration", {"reason": reason, "preset": preset.model_dump()}, revision)
            if history:
                self._undo.append(self.preset.model_copy(deep=True))
                self._undo = self._undo[-100:]
                self._redo.clear()
            self.preset = preset.model_copy(deep=True)
            self.prepared = prepared
            self.state.desired_revision = revision
            if reason == "preset_apply":
                self.state.analysis_epoch += 1
            return self.snapshot()

    def history(self, expected_revision: int, *, redo=False):
        with self._lock:
            if expected_revision != self.state.desired_revision:
                raise RevisionConflict("configuration changed in another client")
            source, target = (self._redo, self._undo) if redo else (self._undo, self._redo)
            if not source:
                raise ValueError("history is empty")
            current = self.preset.model_copy(deep=True)
            result = self.edit(source[-1], expected_revision, reason="redo" if redo else "undo", history=False)
            source.pop()
            target.append(current)
            return self.snapshot()

    def apply_macro(self, macro_id, value, expected_revision):
        with self._lock:
            if expected_revision != self.state.desired_revision:
                raise RevisionConflict("configuration changed in another client")
            data = self.preset.model_dump()
        macro = next((m for m in data["macros"] if m["id"] == macro_id), None)
        if macro is None:
            raise ValueError("unknown macro")
        if isinstance(value, bool) or not isinstance(value, (float, int)) or not 0 <= value <= 1:
            raise ValueError("macro value must be 0..1")
        macro["value"] = value
        for target in macro["targets"]:
            owner, key = _macro_field(data, target["path"])
            result = target["minimum"] + value * (target["maximum"] - target["minimum"])
            owner[key] = round(result) if isinstance(owner[key], int) else result
        return self.edit(Preset.model_validate(data), expected_revision, reason=f"macro:{macro_id}")

    def set_runtime(self, **fields):
        with self._lock:
            # Revalidate updates: Pydantic model_copy(update=...) itself does not validate.
            self.state = SessionState.model_validate({**self.state.model_dump(), **fields})

    def remember_video(self, video):
        """Session-local source preference, deliberately outside portable presets."""
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO settings(id,payload) VALUES ('last_video',?)",
                             (_json(video),))

    def last_video(self):
        with self._lock:
            row = self._db.execute("SELECT payload FROM settings WHERE id='last_video'").fetchone()
            return json.loads(row[0]) if row else None

    def source_preferences(self):
        with self._lock:
            row = self._db.execute("SELECT payload FROM settings WHERE id='source_preferences'").fetchone()
            defaults = {"default_person": "best_coverage", "autoplay_video": True}
            return {**defaults, **json.loads(row[0])} if row else defaults

    def set_source_preferences(self, preferences):
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO settings(id,payload) VALUES ('source_preferences',?)",
                             (_json(preferences),))
        return preferences

    def source_selection(self, media_id):
        """A local explicit choice, scoped to one immutable tracking generation."""
        with self._lock:
            row = self._db.execute("SELECT payload FROM settings WHERE id=?",
                                   (f"source_selection:{media_id}",)).fetchone()
            return json.loads(row[0]) if row else None

    def remember_source_selection(self, media_id, cache_key, generation, person_id):
        if not all((media_id, cache_key, generation, person_id)):
            raise ValueError("A completed tracking generation and person are required")
        selection = dict(media_id=media_id, cache_key=cache_key, generation=generation,
                         person_id=person_id)
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO settings(id,payload) VALUES (?,?)",
                             (f"source_selection:{media_id}", _json(selection)))
            self._event("mark", {"text": "Selección explícita de cuerpo",
                                 "source_selection": selection})
        return selection

    def list_presets(self):
        with self._lock:
            presets = [Preset.model_validate_json(row[0]).model_dump()
                       for row in self._db.execute("SELECT payload FROM presets ORDER BY id")]
            return sorted(presets, key=lambda p: (not p["favorite"], p["name"].casefold()))

    def preset_choices(self):
        with self._lock:
            if self._preset_choices is None:
                choices = []
                for ident, payload in self._db.execute("SELECT id,payload FROM presets ORDER BY id"):
                    preset = json.loads(payload)
                    choices.append({"id": ident, "version": sha256(payload.encode()).hexdigest(),
                                    "name": preset["name"], "favorite": preset.get("favorite", False)})
                self._preset_choices = sorted(choices, key=lambda p: (not p["favorite"], p["name"].casefold()))
            return [choice.copy() for choice in self._preset_choices[:64]]

    def save(self, preset: Preset, *, overwrite=False, expected_revision=None, replace_version=None):
        self._prepare(preset)
        with self._lock, self._db:
            if expected_revision is not None and expected_revision != self.state.desired_revision:
                raise RevisionConflict("La configuración cambió antes de guardar el preset.")
            if replace_version is not None:
                self.load(preset.id, expected_version=replace_version)
            name = preset.name.strip().casefold()
            matching = []
            for ident,payload in self._db.execute("SELECT id,payload FROM presets"):
                saved = json.loads(payload)
                if saved["name"].strip().casefold() == name:
                    matching.append((ident,saved))
            other = [ident for ident,_ in matching if ident != preset.id]
            if other and not overwrite and replace_version is None:
                raise ValueError("Ya existe un preset con ese nombre. Confirmá sobrescribirlo o elegí otro nombre.")
            if matching and overwrite:
                if preset.id not in {ident for ident,_ in matching}:
                    # Keep the latest saved ID, including pre-existing duplicates.
                    order = {json.loads(payload)["payload"].get("preset_id"):sequence
                             for sequence,payload in self._db.execute("SELECT sequence,payload FROM events WHERE json_extract(payload,'$.kind')='preset_save'")}
                    preset = preset.model_copy(deep=True)
                    preset.id = max((ident for ident,_ in matching),key=lambda ident:order.get(ident,0))
                for ident,_ in matching:
                    if ident != preset.id:
                        self._db.execute("DELETE FROM presets WHERE id=?", (ident,))
            self._db.execute("INSERT OR REPLACE INTO presets(id,payload) VALUES (?,?)",
                             (preset.id, preset.model_dump_json()))
            self._event("preset_save", {"preset_id": preset.id, "name": preset.name,
                "calibration": preset.calibration.model_dump() if preset.calibration else None})
            self._preset_choices = None
        return preset.model_dump()

    def save_preset_copy(self, name, expected_revision, *, calibration=_CONFIGURATION_CALIBRATION):
        name = name.strip()
        if not name:
            raise ValueError("Escribí un nombre para el preset.")
        preset, revision, _ = self.configuration()
        if revision != expected_revision:
            raise RevisionConflict("La configuración cambió antes de guardar el preset.")
        copy = preset.model_copy(update={"id": uuid4().hex, "name": name, "favorite": False})
        if calibration is not _CONFIGURATION_CALIBRATION:
            copy.calibration = calibration
        return self.save(copy, expected_revision=expected_revision)

    def replace_saved_preset(self, preset_id, version, expected_revision, *, calibration=_CONFIGURATION_CALIBRATION):
        saved = self.load(preset_id, expected_version=version)
        current, revision, _ = self.configuration()
        if revision != expected_revision:
            raise RevisionConflict("La configuración cambió antes de guardar el preset.")
        replacement = current.model_copy(update={"id": saved.id, "name": saved.name, "favorite": saved.favorite})
        if calibration is not _CONFIGURATION_CALIBRATION:
            replacement.calibration = calibration
        return self.save(replacement, expected_revision=expected_revision, replace_version=version)

    def import_preset_copy(self, preset: Preset):
        name = preset.name.strip()
        if not name:
            raise ValueError("El archivo debe tener un nombre de preset.")
        return self.save(preset.model_copy(update={"id": uuid4().hex, "name": name}))

    def load(self, preset_id, *, expected_version=None):
        with self._lock:
            row = self._db.execute("SELECT payload FROM presets WHERE id=?", (preset_id,)).fetchone()
        if expected_version is not None and (row is None or sha256(row[0].encode()).hexdigest() != expected_version):
            raise RevisionConflict("El preset guardado cambió en otra interfaz.")
        if row is None:
            raise KeyError(preset_id)
        return Preset.model_validate_json(row[0])

    def list_capture_profiles(self):
        from .capture_profiles import CaptureProfile
        with self._lock:
            rows=self._db.execute("SELECT payload FROM settings WHERE id LIKE 'capture_profile:%'").fetchall()
        return sorted([CaptureProfile.model_validate_json(row[0]).model_dump() for row in rows],
                      key=lambda p:(p['name'].casefold(),p['id']))

    def capture_profile_choices(self):
        with self._lock:
            rows = self._db.execute(
                """SELECT id, json_extract(payload, '$.name') AS name, payload,
                          json_extract(payload, '$.capture.max_seconds') AS duration
                   FROM settings WHERE id LIKE 'capture_profile:%'
                   ORDER BY name COLLATE NOCASE, id LIMIT 64"""
            ).fetchall()
        return [{"label": name, "value": f"{key.removeprefix('capture_profile:')}:{sha256(payload.encode()).hexdigest()}",
                 "duration": duration if duration is not None else 120}
                for key, name, payload, duration in rows]

    def save_capture_profile(self, profile, *, create_only=False):
        from .capture_profiles import CaptureProfile
        profile=CaptureProfile.model_validate(profile)
        with self._lock, self._db:
            if create_only:
                name = profile.name.strip().casefold()
                names = self._db.execute(
                    "SELECT json_extract(payload, '$.name') FROM settings WHERE id LIKE 'capture_profile:%'"
                )
                if any(saved.strip().casefold() == name for saved, in names):
                    raise RevisionConflict("Ya existe un perfil de captura con ese nombre.")
            insert = "INSERT" if create_only else "INSERT OR REPLACE"
            self._db.execute(f"{insert} INTO settings(id,payload) VALUES (?,?)",
                             ('capture_profile:'+profile.id,profile.model_dump_json()))
        return profile.model_dump()

    def load_capture_profile(self, ident, *, expected_version=None):
        from .capture_profiles import CaptureProfile
        with self._lock:
            row=self._db.execute("SELECT payload FROM settings WHERE id=?",('capture_profile:'+ident,)).fetchone()
        if expected_version is not None and (row is None or sha256(row[0].encode()).hexdigest() != expected_version):
            raise RevisionConflict("El perfil de captura cambió en otra interfaz.")
        if row is None:raise KeyError(ident)
        return CaptureProfile.model_validate_json(row[0])

    def save_calibration(self, calibration: Calibration):
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO calibrations(id,payload) VALUES (?,?)",
                             (calibration.id, calibration.model_dump_json()))
            self._event("calibration", {"calibration_id": calibration.id, "source_id": calibration.source_id,
                                       "calibration": calibration.model_dump()})

    def list_evaluation_profiles(self):
        from .evaluation.profiles import EvaluationProfile
        with self._lock:
            rows=self._db.execute("SELECT payload FROM settings WHERE id LIKE 'evaluation_profile:%'").fetchall()
        return sorted([EvaluationProfile.model_validate_json(row[0]).model_dump() for row in rows],
                      key=lambda p:(p['name'].casefold(),p['id']))

    def save_evaluation_profile(self,profile):
        from .evaluation.profiles import EvaluationProfile
        profile=EvaluationProfile.model_validate(profile)
        with self._lock,self._db:
            self._db.execute('INSERT OR REPLACE INTO settings(id,payload) VALUES (?,?)',
                             ('evaluation_profile:'+profile.id,profile.model_dump_json()))
        return profile.model_dump()

    def load_evaluation_profile(self,ident):
        from .evaluation.profiles import EvaluationProfile
        with self._lock:
            row=self._db.execute('SELECT payload FROM settings WHERE id=?',('evaluation_profile:'+ident,)).fetchone()
        if row is None:raise KeyError(ident)
        return EvaluationProfile.model_validate_json(row[0])

    def calibrations(self):
        with self._lock:
            return [Calibration.model_validate_json(r[0]).model_dump()
                    for r in self._db.execute("SELECT payload FROM calibrations ORDER BY id")]

    def mark(self, text, *, category="note", observed_epoch=None, transport_epoch=None, frame_time_s=None,
             source_identity=None, observation=None):
        if category not in ("note","preparation","deployment","release","experience"):
            raise ValueError("Unknown mark category")
        if not isinstance(text, str) or not 1 <= len(text) <= 500:
            raise ValueError("mark must have 1..500 characters")
        with self._lock:
            with self._db:
                self._event("mark", {"text": text, "preset_id": self.preset.id,
                                     "annotation_category": category, "annotation_origin": "human_button",
                                     "timing_basis": "latest_observed_source_time",
                                     "reaction_latency_corrected": False,
                                     "observed_epoch": observed_epoch, "transport_epoch": transport_epoch,
                                     "frame_time_s": frame_time_s, "source_identity":source_identity,
                                     **(observation or {})},
                            source_time_s=frame_time_s if observation is not None else None)
            if category == "experience":
                self._experience_marks += 1

    def experience_mark_count(self):
        with self._lock:
            return self._experience_marks

    def marks_snapshot(self, *, source_id=None, person_id=None, start_s=None, end_s=None, category=None, session_id=None, observed_epoch=None, through_sequence=None):
        if through_sequence is not None and (type(through_sequence) is not int or through_sequence<0):
            raise ValueError("Mark cursor requires a nonnegative integer")
        if observed_epoch is not None and (type(observed_epoch) is not int or observed_epoch<0 or not session_id):
            raise ValueError("Observed epoch requires an explicit session and nonnegative integer")
        for value in (start_s,end_s):
            if value is not None and (type(value) not in (int,float) or not math.isfinite(value) or value<0):
                raise ValueError("Mark interval requires finite nonnegative times")
        if start_s is not None and end_s is not None and start_s>=end_s:
            raise ValueError("Mark interval end must follow start")
        if category is not None and category not in ("note","preparation","deployment","release","experience"):
            raise ValueError("Unknown mark category")
        with self._lock:
            cursor=self._db.execute("SELECT COALESCE(MAX(sequence),0) FROM events").fetchone()[0]
            if through_sequence is not None:
                if through_sequence>cursor:raise ValueError("Mark cursor is beyond the recorded journal")
                cursor=through_sequence
            rows=self._db.execute("SELECT sequence,payload FROM events WHERE sequence<=? AND json_extract(payload,'$.kind')='mark' ORDER BY sequence",(cursor,)).fetchall()
            result={"schema_version":1,"through_sequence":cursor,
                    "selection":{"source_id":source_id,"person_id":person_id,"start_s":start_s,"end_s":end_s,"category":category,"interval":"[start_s,end_s)","session_id":session_id,"observed_epoch":observed_epoch},
                    "marks":[{"sequence":seq,"event":event} for seq,payload in rows
                             if (event:=json.loads(payload)) is not None
                             and (source_id is None or event['payload'].get('source_id')==source_id)
                             and (person_id is None or event['payload'].get('person_id')==person_id)
                             and (session_id is None or event['session_id']==session_id)
                             and (observed_epoch is None or event['payload'].get('observed_epoch')==observed_epoch)
                             and (category is None or event['payload'].get('annotation_category')==category)
                             and (start_s is None or event.get('source_time_s') is not None and event['source_time_s']>=start_s)
                             and (end_s is None or event.get('source_time_s') is not None and event['source_time_s']<end_s)],
                    "limits":["Button timestamps are not reaction-corrected movement onsets",
                              "Includes historical and system marks; annotation_origin distinguishes typed human marks",
                              "Local export may contain private text and source/person context"]}
            canonical=json.dumps(result,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
            return {**result,"content_sha256":sha256(canonical).hexdigest()}

    def events(self, limit=100):
        with self._lock:
            return [json.loads(r[0]) for r in self._db.execute(
                "SELECT payload FROM events ORDER BY sequence DESC LIMIT ?", (min(max(limit, 1), 1000),))]
