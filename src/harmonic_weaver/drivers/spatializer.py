"""Contract-gated OSC state and bounded controls for the existing Spatializer."""
from __future__ import annotations

from hashlib import sha256
from itertools import islice
import json
import math
import os
import re
import shutil
from pathlib import Path
from secrets import token_hex
import socket
import stat
import subprocess
import sys
from threading import Lock
import time
from typing import Any

from harmonic_weaver.contract_codec import decode_bundle, encode_bundle, encode_message

SPATIALIZER_CONTRACT_ID = "eaad56d9081d01c4a63646e0055b37b7"
NATURE_PATH = "/beacon/nature/load"
RECORDING_REQUEST = "/beacon/recording/v1/request"
RECORDING_STATUS = "/beacon/recording/v1/status"
MANAGED_RECORDER_REQUEST = "/beacon/recording/v2/request"
MANAGED_RECORDER_STATUS = "/beacon/recording/v2/status"
MANAGED_RECORDER_CONTROL = "/beacon/recording/v2/control"
MANAGED_TAKE_LIMIT = 8
MANAGED_TAKE_RESERVE = 192 * 1024**2
RECORDER_STATES = ("unavailable", "idle", "pending", "recording", "paused")
SPATIALIZER_CONTROLS = {
    "nature": ("/beacon/nature/gain", 0., 1.),
    "master": ("/beacon/master", 0., 2.),
    "mix": ("/beacon/mix", 0., 1.),
    **{f"{name}{band}": (f"/beacon/{name}/{band}", lower, upper)
        for name, lower, upper, count in (
            ("gain", 0., 3., 13), ("az", -180., 180., 13), ("dist", 0., 10., 13),
            ("q", .01, 2., 12), ("solo", 0., 1., 13)
        ) for band in range(1, count + 1)},
}


SPATIALIZER_MIX_CONTROLS = {key: bounds for key, bounds in SPATIALIZER_CONTROLS.items() if key != "nature"}


# The receiving beacon.scd reset handler restores these mix controls. Nature
# is an independent layer and is outside this reset.
SPATIALIZER_DEFAULT_MIX = {
    "master": .9, "mix": .85,
    **{f"{name}{band}": value for name, defaults in (
        ("gain", (1.2, 1, 1, 1, 1, 1.3, 1, 1, 1, 1, 1, 1, 1)),
        ("az", (180, 135, -90, -45, 45, 0, 0, 0, 0, 0, 0, 0, 0)),
        ("dist", (2, 2.5, 3, 2.5, 2, 1.5, 2, 2, 2, 2, 2, 2, 2)),
        ("q", (1, .5, 1/3, .25, .2, 1/6, .5, 1/3, .25, .2, 1/6, 1/7)),
        ("solo", (0,) * 13),
    ) for band, value in enumerate(defaults, 1)},
}


def mix_revision(values: dict[str, Any]) -> str:
    # Snapshot sequence advances even for reads in the Beacon OSC contract.
    # Bind a preset operation to the observed mix, independently of queries.
    mix = [values.get(address) for address, _, _ in SPATIALIZER_MIX_CONTROLS.values()]
    return sha256(json.dumps(mix, separators=(",", ":")).encode()).hexdigest()


def nature_revision(path: str) -> str:
    return sha256(path.encode()).hexdigest()


class NatureSamples:
    """Expose only WAVs staged in the configured instrument sample library."""

    def __init__(self, root: Path):
        self.root = root

    def entries(self) -> dict[str, Path]:
        if self.root.is_symlink():
            return {}
        samples = {}
        try:
            with os.scandir(self.root) as files:
                for item in islice(files, 64):
                    if item.name.startswith(".") or Path(item.name).suffix.lower() != ".wav":
                        continue
                    try:
                        info = item.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 96 * 1024**2:
                        continue
                    identity = (item.name, info.st_ino, info.st_dev, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                    samples[sha256(repr(identity).encode()).hexdigest()] = Path(item.path).resolve()
        except OSError:
            return {}
        return samples


class SpatializerRoutingReader:
    """Read the owning launcher's graph status, at most once per two seconds."""

    def __init__(self, reader: Path, output: str):
        self._reader = reader
        self._output = output
        self._checked_at = float("-inf")
        self._result = {"status": "checking"}
        self._lock = Lock()

    def read(self):
        # Reuse the last observation while another viewer refreshes the graph.
        if not self._lock.acquire(blocking=False):
            return self.current()
        try:
            if time.monotonic() - self._checked_at >= 2:
                self._result = self._observe()
                self._checked_at = time.monotonic()
            return self._result
        finally:
            self._lock.release()

    def current(self):
        return self._result

    def _observe(self):
        try:
            reply = subprocess.run([sys.executable, str(self._reader), "--output", self._output, "--routing-status"],
                                   capture_output=True, text=True, check=True, timeout=3.5)
            state = json.loads(reply.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            return {"status": "unavailable"}
        if not isinstance(state, dict):
            return {"status": "unavailable"}
        if state.get("status") == "profile":
            return {"status": "profile"}
        if state.get("status") != "observed":
            return {"status": "unavailable"}
        permitted = ("connected", "partial", "disconnected")
        if (state.get("input") not in permitted or state.get("output") not in permitted
                or state.get("microphone") not in (*permitted, "not_selected", "also_engine_input")):
            return {"status": "unavailable"}
        return {key: state[key] for key in ("status", "input", "output", "microphone")}


class BeaconStateChanged(ValueError):
    """The engine or the requested field changed since the projection observed it."""


def _receive_matching(
    sock: socket.socket,
    predicate: Any,
    deadline: float,
    observe=None,
) -> list[tuple[str, list[Any]]]:
    while time.monotonic() < deadline:
        sock.settimeout(max(0.05, min(0.5, deadline - time.monotonic())))
        try:
            packet, _peer = sock.recvfrom(65535)
        except socket.timeout:
            continue
        messages = decode_bundle(packet)
        if predicate(messages):
            return messages
        if observe is not None:
            observe(messages)
    raise TimeoutError("timed out waiting for matching OSC response")


def beacon_snapshot(
    *,
    host: str,
    port: int,
    expected_contract_id: str,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """Perform the real Beacon hello gate and one contract-gated state dump."""

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return _snapshot(sock, host, port, expected_contract_id, timeout)


def _snapshot(sock, host, port, expected_contract_id, timeout, before_dump=None, observe=None):
    deadline = time.monotonic() + timeout
    hello: list[Any] | None = None
    while hello is None and time.monotonic() < deadline:
        sock.sendto(encode_message("/beacon/hello/request", []), (host, port))
        try:
            messages = _receive_matching(
                sock,
                lambda items: any(address == "/beacon/hello" for address, _ in items),
                min(deadline, time.monotonic() + 1.0),
                observe,
            )
        except TimeoutError:
            continue
        hello = next(args for address, args in messages if address == "/beacon/hello")
    if hello is None:
        raise TimeoutError("Beacon did not answer /beacon/hello/request")
    if len(hello) != 6:
        raise RuntimeError(f"Beacon hello has {len(hello)} args, expected 6")
    instrument_id, stream_id, schema_version, producer_version, contract_id, state_seq = hello
    if instrument_id != "beacon-spatial":
        raise RuntimeError(f"unexpected Beacon instrument_id {instrument_id!r}")
    if contract_id != expected_contract_id:
        raise RuntimeError(
            f"Beacon contract mismatch: runtime={contract_id}, expected={expected_contract_id}"
        )
    if before_dump is not None:
        before_dump(stream_id)
    sock.sendto(
        encode_message("/beacon/state", [expected_contract_id]),
        (host, port),
    )

    def complete_dump(items: list[tuple[str, list[Any]]]) -> bool:
        addresses = [address for address, _args in items]
        return "/beacon/state/begin" in addresses and "/beacon/state/end" in addresses

    messages = _receive_matching(sock, complete_dump, deadline)
    begin = next(args for address, args in messages if address == "/beacon/state/begin")
    end = next(args for address, args in messages if address == "/beacon/state/end")
    if len(begin) != 3 or len(end) != 2:
        raise RuntimeError("Beacon state dump boundary has an invalid shape")
    if begin[0] != stream_id or end[0] != stream_id or begin[1] != end[1]:
        raise RuntimeError("Beacon state dump is not stream/sequence atomic")
    if begin[2] != expected_contract_id:
        raise RuntimeError("Beacon state dump contract_id mismatch")
    values: dict[str, Any] = {}
    for address, args in messages:
        if address.startswith("/beacon/state/"):
            continue
        if len(args) == 1:
            values[address] = args[0]
    return {
        "captured_at_us": time.time_ns() // 1000,
        "hello": {
            "instrument_id": instrument_id,
            "stream_id": stream_id,
            "schema_version": schema_version,
            "producer_version": producer_version,
            "contract_id": contract_id,
            "state_seq": state_seq,
        },
        "dump": {
            "stream_id": begin[0],
            "state_seq": begin[1],
            "contract_id": begin[2],
            "value_count": len(values),
            "values": values,
        },
    }


class BeaconStateReader:
    """Use one sender port per Lab process and limit traffic to one refresh per second."""

    def __init__(self, port: int, *, observe_recorder=False):
        if not 1 <= port <= 65535:
            raise ValueError("Invalid Spatializer OSC port")
        self._port = port
        self._socket: socket.socket | None = None
        self._lock = Lock()
        self._checked_at = float("-inf")
        self._result: dict[str, Any] | None = None
        self._unanswered_stream: str | None = None
        self.observe_recorder = observe_recorder
        self._recording_retry: tuple[str, float] | None = None
        self._managed_retry: tuple[str, float] | None = None

    def _managed_recording_state(self, stream, *, force=False):
        retry = self._managed_retry
        if not force and retry is not None and retry[0] == stream and time.monotonic() < retry[1]:
            return None
        challenge = token_hex(8)

        def matches(address, args):
            return (address == MANAGED_RECORDER_STATUS and len(args) == 5 and args[:2] == [stream, challenge]
                    and args[2] in RECORDER_STATES and type(args[3]) is int and args[3] >= 0
                    and isinstance(args[4], str) and (not args[4] or re.fullmatch(r"[0-9a-f]{32}", args[4])))

        try:
            self._socket.send(encode_message(MANAGED_RECORDER_REQUEST, [stream, challenge]))
            reply = _receive_matching(self._socket, lambda items: any(matches(*entry) for entry in items),
                                      time.monotonic() + .2)
        except (OSError, ValueError):
            self._managed_retry = (stream, time.monotonic() + 5)
            return None
        self._managed_retry = None
        status, revision, take = next(args[2:] for address, args in reply if matches(address, args))
        return {"status": status, "revision": revision, "take": take}

    def control_recording(self, *, stream, revision, operation, take, directory):
        """Send the guarded command once and check the same take for an effect."""
        with self._lock:
            before = self._refresh()
            if before is None:
                raise TimeoutError("Spatializer is unavailable")
            current = before.get("managedRecorder")
            if (before["stream_id"] != stream or current is None
                    or (current["revision"], current["take"]) != (revision, take)):
                raise BeaconStateChanged
            if operation == "start":
                if current["status"] != "idle":
                    raise BeaconStateChanged
                directory.mkdir(mode=0o700, parents=True, exist_ok=True)
                if (directory.is_symlink() or len(list(islice(directory.iterdir(), MANAGED_TAKE_LIMIT))) >= MANAGED_TAKE_LIMIT
                        or shutil.disk_usage(directory).free < MANAGED_TAKE_RESERVE):
                    raise ValueError("El espacio de tomas está lleno. Revisalo antes de grabar.")
                take = token_hex(16)
            elif current["status"] not in ("recording", "paused") or not take:
                raise BeaconStateChanged
            self._socket.send(encode_message(MANAGED_RECORDER_CONTROL, [stream, revision, operation, take]))
            deadline = time.monotonic() + 3.5
            while time.monotonic() < deadline:
                observed = self._managed_recording_state(stream, force=True)
                if observed is not None:
                    state = observed["status"]
                    if observed["take"] == take and observed["revision"] > revision:
                        confirmed = ("recording", "paused") if operation == "start" else ("idle",)
                        if state in confirmed:
                            if operation == "start" or self._closed_recording(directory / f"{take}.wav"):
                                self._result = {**before, "recording": state, "managedRecorder": observed}
                                self._checked_at = time.monotonic()
                                return self._result
                    elif observed["revision"] > revision:
                        raise BeaconStateChanged
                time.sleep(.12)
            raise TimeoutError("Spatializer did not confirm the recorder command")

    @staticmethod
    def _closed_recording(file):
        import soundfile

        try:
            if file.is_file() and not file.is_symlink():
                info = soundfile.info(file)
                return info.frames > 0 and info.channels == 2 and info.format in {"WAV", "WAVEX"}
        except (OSError, RuntimeError):
            pass
        return False

    def _recording_state(self, stream):
        retry = self._recording_retry
        if retry is not None and retry[0] == stream and time.monotonic() < retry[1]:
            return "unknown"
        challenge = token_hex(8)

        def matching(items):
            return any(address == RECORDING_STATUS and len(args) == 3 and args[:2] == [stream, challenge]
                       and args[2] in RECORDER_STATES for address, args in items)

        try:
            self._socket.send(encode_message(RECORDING_REQUEST, [stream, challenge]))
            reply = _receive_matching(self._socket, matching, time.monotonic() + .2)
        except (OSError, ValueError):
            # Keep mix controls usable on an older engine, or during packet loss.
            self._recording_retry = (stream, time.monotonic() + 5)
            return "unknown"
        self._recording_retry = None
        return next(args[2] for address, args in reply if matching([(address, args)]))

    def _before_dump(self, stream: str):
        if stream == self._unanswered_stream:
            # Only one outstanding dump per engine stream. If scsynth cannot
            # answer its existing query, a new request grows its pending queue.
            raise TimeoutError("Spatializer state query is still unanswered")
        self._unanswered_stream = stream

    def _observe_late_dump(self, messages):
        if self._unanswered_stream is None:
            return
        begin = next((args for address, args in messages if address == "/beacon/state/begin"), [])
        end = next((args for address, args in messages if address == "/beacon/state/end"), [])
        if (len(begin) == 3 and begin[2] == SPATIALIZER_CONTRACT_ID and
                end == begin[:2] and begin[0] == self._unanswered_stream):
            self._unanswered_stream = None

    def _refresh(self):
        try:
            if self._socket is None:
                connection = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    connection.connect(("127.0.0.1", self._port))
                except OSError:
                    connection.close()
                    raise
                self._socket = connection
            snapshot = _snapshot(self._socket, "127.0.0.1", self._port,
                                 SPATIALIZER_CONTRACT_ID, .5, self._before_dump,
                                 self._observe_late_dump)
            self._unanswered_stream = None
            self._result = snapshot["dump"]
            if self.observe_recorder:
                stream = self._result["stream_id"]
                managed = self._managed_recording_state(stream)
                if managed is not None:
                    self._result["managedRecorder"] = managed
                    self._result["recording"] = managed["status"]
                else:
                    self._result["recording"] = self._recording_state(stream)
        except (OSError, RuntimeError, ValueError):
            self._result = None
        self._checked_at = time.monotonic()
        return self._result

    def read(self):
        with self._lock:
            if time.monotonic() - self._checked_at < 1:
                return self._result
            return self._refresh()

    def change(self, control: str, *, stream: str, expected: float, target: float):
        address, lower, upper = SPATIALIZER_CONTROLS[control]
        if not math.isfinite(target) or not lower <= target <= upper:
            raise ValueError("Spatializer control is outside its supported range")

        if control.startswith("solo") and (expected not in (0, 1) or target not in (0, 1)):
            raise ValueError("El solo de una banda debe estar activo o inactivo.")

        with self._lock:
            before = self._refresh()
            if before is None:
                raise TimeoutError("Spatializer is unavailable")
            current = before["values"].get(address)
            if (before["stream_id"] != stream or not isinstance(current, (float, int)) or
                    not math.isclose(current, expected, rel_tol=0, abs_tol=1e-6)):
                raise BeaconStateChanged

            self._socket.send(encode_message(address, [target]))
            after = self._refresh()
            observed = after["values"].get(address) if after and after["stream_id"] == stream else None
            if not isinstance(observed, (float, int)) or not math.isclose(observed, target, rel_tol=0, abs_tol=1e-6):
                raise TimeoutError("Spatializer did not confirm the requested value")
            return after

    def reset_mix(self, stream, revision):
        return self._confirmed_mix(stream, revision, SPATIALIZER_DEFAULT_MIX, reset=True)

    def confirmed_mix(self, stream, revision, targets=None):
        return self._confirmed_mix(stream, revision, targets)

    def _confirmed_mix(self, stream, revision, targets, *, reset=False):
        """Read (or apply) the mix observed by the requesting projection."""
        with self._lock:
            before = self._refresh()
            if before is None:
                raise TimeoutError("Spatializer is unavailable")
            if before["stream_id"] != stream or mix_revision(before["values"]) != revision:
                raise BeaconStateChanged
            if targets is None:
                return before
            addresses = {SPATIALIZER_CONTROLS[key][0]: value for key, value in targets.items()}
            if not addresses.keys() <= before["values"].keys():
                raise ValueError("El motor no confirma todos los controles de este preset.")
            command = (encode_message("/beacon/reset", []) if reset else
                       encode_bundle([encode_message(address, [value]) for address, value in addresses.items()]))
            self._socket.send(command)
            after = self._refresh()
            if after is None or after["stream_id"] != stream:
                raise TimeoutError("Spatializer did not confirm the mix")
            if any(not isinstance(after["values"].get(address), (float, int))
                   or not math.isclose(after["values"][address], value, rel_tol=0, abs_tol=1e-5)
                   for address, value in addresses.items()):
                raise TimeoutError("Spatializer only partly confirmed the mix")
            return after

    def select_nature(self, *, stream: str, expected: str, sample: Path | None):
        target = str(sample) if sample is not None else ""
        with self._lock:
            before = self._refresh()
            if before is None:
                raise TimeoutError("Spatializer is unavailable")
            current = before["values"].get(NATURE_PATH)
            if before["stream_id"] != stream or not isinstance(current, str) or nature_revision(current) != expected:
                raise BeaconStateChanged
            if current == target:
                return before
            address, args = (NATURE_PATH, [target]) if target else ("/beacon/nature/stop", [])
            self._socket.send(encode_message(address, args))
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                after = self._refresh()
                if after is not None:
                    if after["stream_id"] != stream:
                        raise BeaconStateChanged
                    observed = after["values"].get(NATURE_PATH)
                    if observed == target:
                        return after
                    if observed != current:
                        raise BeaconStateChanged
                time.sleep(.15)
            raise TimeoutError("Spatializer did not confirm the layer")

    def close(self):
        with self._lock:
            if self._socket is not None:
                self._socket.close()
                self._socket = None
