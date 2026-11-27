"""Bounded, origin-checked A2UI event transports for Weaver surfaces."""
import asyncio
import json
from urllib.parse import urlsplit

from fastapi import WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse

CATALOG = "https://a2ui.org/specification/v1_0/catalogs/basic/catalog.json"


def local_request(headers):
    host = headers.get("host", "")
    if urlsplit(f"http://{host}").hostname not in {"localhost", "127.0.0.1", "::1"}:
        return False
    origin = headers.get("origin")
    return origin is None or origin in {f"http://{host}", f"https://{host}"}


def path(name):
    return {"@path": f"/{name}"}


def initial_message(surface_id, data, components):
    return {"version": "1.0", "createSurface": {
        "surfaceId": surface_id, "catalogId": CATALOG, "dataModel": data, "components": components,
    }}


def live_changes(surface_id, before, after, *, model_key=None):
    previous_data, previous_components = before
    data, components = after
    if model_key is not None:
        entries = [(f"/{model_key}", data[model_key])] if data[model_key] != previous_data[model_key] else []
    elif (data.get("revision") != previous_data.get("revision") or data.keys() != previous_data.keys()
            or data.get("stream") != previous_data.get("stream")):
        entries = [("/", data)]
    else:
        entries = []
        for key, value in data.items():
            if previous_data[key] == value:
                continue
            if surface_id == "spatializer" and key == "controls" and value.keys() == previous_data[key].keys():
                entries.extend((f"/controls/{control}", setting) for control, setting in value.items()
                               if previous_data[key][control] != setting)
            else:
                entries.append((f"/{key}", value))
    messages = [
        {"version": "1.0", "updateDataModel": {"surfaceId": surface_id, "path": pointer, "value": value}}
        for pointer, value in entries
    ]
    if components != previous_components:
        messages.append({"version": "1.0", "updateComponents": {
            "surfaceId": surface_id, "components": components,
        }})
    return messages


async def project(websocket: WebSocket, local_request, surface_id, read, interval, *, model_key=None):
    if not local_request(websocket.headers):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    reader = asyncio.create_task(websocket.receive())
    try:
        previous = None
        while not reader.done():
            current = await asyncio.to_thread(read)
            messages = ([initial_message(surface_id, *current)] if previous is None
                        else live_changes(surface_id, previous, current, model_key=model_key))
            if messages:
                await asyncio.wait_for(websocket.send_json(messages), timeout=2)
            previous = current
            await asyncio.wait({reader}, timeout=interval)
    except (WebSocketDisconnect, OSError, RuntimeError, TimeoutError):
        pass
    finally:
        reader.cancel()


def event_stream(surface_id, read, interval, *, model_key=None):
    def event(messages):
        return "data: " + json.dumps(messages, ensure_ascii=False, separators=(",", ":")) + "\n\n"

    async def events():
        previous = await asyncio.to_thread(read)
        heartbeat = asyncio.get_running_loop().time() + 5
        yield event([initial_message(surface_id, *previous)])
        while True:
            await asyncio.sleep(interval)
            current = await asyncio.to_thread(read)
            messages = live_changes(surface_id, previous, current, model_key=model_key)
            previous = current
            now = asyncio.get_running_loop().time()
            if messages:
                yield event(messages)
            elif now >= heartbeat:
                yield ": keepalive\n\n"
            else:
                continue
            heartbeat = now + 5

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store"})
