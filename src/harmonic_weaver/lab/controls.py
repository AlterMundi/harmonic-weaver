"""Weaver operations shared by projections and direct domain clients."""
from typing import Annotated, Literal
import math

from pydantic import Field

from ..drivers.spatializer import SPATIALIZER_CONTROLS
from .contracts import FACE_HOME_HZ, FACE_MAX_HZ, Contract, Number, Preset
from .store import RevisionConflict, SessionStore


class SessionTarget(Contract):
    session_id: str = Field(min_length=1, max_length=128)


class RevisionTarget(SessionTarget):
    revision: int = Field(ge=0)


class SetMaster(RevisionTarget):
    action: Literal["setMaster"] = "setMaster"
    master: Number = Field(ge=0, le=1)


class SetVoiceGain(RevisionTarget):
    action: Literal["setVoiceGain"] = "setVoiceGain"
    voice: int = Field(ge=1, le=32)
    gain: Number = Field(ge=0, le=2)


class History(RevisionTarget):
    action: Literal["undo", "redo"]


class SetVideoPlaying(SessionTarget):
    action: Literal["setVideoPlaying"] = "setVideoPlaying"
    job_id: str = Field(min_length=1, max_length=128)
    generation: str = Field(min_length=1, max_length=128)
    epoch: int = Field(ge=0)
    playing: bool


class SetFaceFundamental(RevisionTarget):
    action: Literal["setFaceFundamental"] = "setFaceFundamental"
    fundamental_hz: Number = Field(ge=FACE_HOME_HZ, le=FACE_MAX_HZ)


Command = Annotated[SetMaster | SetVoiceGain | History | SetVideoPlaying, Field(discriminator="action")]


def video_target(state):
    source = state.get("source") or {}
    job = source.get("job") or {}
    if source.get("kind") != "video" or job.get("status") != "ready" or not job.get("generation"):
        return None
    transport = state["runtime"]
    return {"job_id": job["id"], "generation": job["generation"],
            "epoch": transport["epoch"], "playing": transport["playing"]}


def controls_state(state):
    preset = state["preset"]
    return {
        "session_id": state["session"]["session_id"],
        "revision": state["session"]["desired_revision"],
        "preset_id": preset["id"],
        "preset_name": preset["name"],
        "fundamental_hz": preset["fundamental_hz"],
        "master": preset["master"],
        "voices": [{key: voice[key] for key in ("id", "label", "gain")} for voice in preset["voices"]],
        "can_undo": state["can_undo"],
        "can_redo": state["can_redo"],
        "video": video_target(state),
    }


def apply_control(store: SessionStore, command: Command, runtime=None):
    if command.session_id != store.state.session_id:
        raise RevisionConflict("La sesión de laboratorio cambió.")
    if isinstance(command, SetVideoPlaying):
        if runtime is None:
            raise ValueError("Este control requiere una fuente de video lista.")
        runtime.play_tracked_video(job_id=command.job_id, generation=command.generation,
                                   expected_epoch=command.epoch, playing=command.playing)
        return

    if isinstance(command, History):
        return store.history(command.revision, redo=command.action == "redo")

    preset, current_revision, _ = store.configuration()
    if command.revision != current_revision:
        raise RevisionConflict("La configuración cambió en otra interfaz.")
    document = preset.model_dump()
    if isinstance(command, SetMaster):
        document["master"] = command.master
    else:
        voice = next((voice for voice in document["voices"] if voice["id"] == command.voice), None)
        if voice is None:
            raise ValueError("Esa voz ya no pertenece al preset activo.")
        voice["gain"] = command.gain
    return store.edit(Preset.model_validate(document), command.revision)


class SpatializerChange(Contract):
    control: str = Field(max_length=8)
    stream: str = Field(min_length=1, max_length=128)
    expected: Number
    target: Number


def spatializer_controls(dump, *, writable):
    values = dump["values"] if dump else {}
    observed = {
        control: value for control, (address, _, _) in SPATIALIZER_CONTROLS.items()
        if isinstance(value := values.get(address), (float, int)) and math.isfinite(value)
    }
    confirmed = "master" in observed and "mix" in observed
    return {
        "confirmed": confirmed,
        "writable": confirmed and writable,
        "stream": dump["stream_id"] if confirmed else None,
        "controls": observed if confirmed else {},
    }
