"""Contract-gated, read-only OSC state from the existing Spatializer."""
from __future__ import annotations

import socket
from threading import Lock
import time
from typing import Any

from harmonic_weaver.contract_codec import decode_bundle, encode_message

SPATIALIZER_CONTRACT_ID = "eaad56d9081d01c4a63646e0055b37b7"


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

    def __init__(self, port: int):
        if not 1 <= port <= 65535:
            raise ValueError("Invalid Spatializer OSC port")
        self._port = port
        self._socket: socket.socket | None = None
        self._lock = Lock()
        self._checked_at = float("-inf")
        self._result: dict[str, Any] | None = None
        self._unanswered_stream: str | None = None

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

    def read(self):
        with self._lock:
            if time.monotonic() - self._checked_at < 1:
                return self._result
            try:
                if self._socket is None:
                    self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    self._socket.bind(("127.0.0.1", 0))
                    self._socket.connect(("127.0.0.1", self._port))
                snapshot = _snapshot(self._socket, "127.0.0.1", self._port,
                                     SPATIALIZER_CONTRACT_ID, .5, self._before_dump,
                                     self._observe_late_dump)
                self._unanswered_stream = None
                self._result = snapshot["dump"]
            except (OSError, RuntimeError, ValueError):
                self._result = None
            self._checked_at = time.monotonic()
            return self._result

    def close(self):
        with self._lock:
            if self._socket is not None:
                self._socket.close()
                self._socket = None
