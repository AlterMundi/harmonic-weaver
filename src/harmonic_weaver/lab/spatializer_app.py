"""Loopback A2UI adapter for a running Spatializer engine."""
import argparse
from contextlib import asynccontextmanager
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from ..drivers.spatializer import BeaconStateReader, NatureSamples, SpatializerRoutingReader
from .a2ui import local_request, spatializer_router
from .controls import spatializer_controls
from .spatializer_presets import SpatializerPresets


def create_spatializer_app(osc_port: int, *, writable: bool = False, sample_root: Path | None = None,
                           preset_dir: Path | None = None, routing: SpatializerRoutingReader | None = None,
                           recording_dir: Path | None = None) -> FastAPI:
    reader = BeaconStateReader(osc_port, observe_recorder=True)

    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            reader.close()

    app = FastAPI(title="Harmonic Lab Spatializer projection", lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def require_local_origin(request: Request, call_next):
        if not local_request(request.headers):
            return JSONResponse({"error": "local_origin_required"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(ValueError)
    async def invalid(_request, exc):
        return JSONResponse({"error": "invalid_spatializer_control", "message": str(exc)}, status_code=422)

    @app.get("/health")
    def health():
        ready = spatializer_controls(reader.read(), writable=writable)["confirmed"]
        return JSONResponse({"surface": "spatializer", "ready": ready}, status_code=200 if ready else 503)

    samples = NatureSamples(sample_root) if sample_root is not None else None
    presets = SpatializerPresets(preset_dir) if preset_dir is not None else None
    app.include_router(spatializer_router(reader, local_request, writable, nature_samples=samples, presets=presets, routing=routing, recording_dir=recording_dir))
    return app


def main():
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5051)
    parser.add_argument("--osc-port", type=int, default=os.environ.get("BEACON_OSC_PORT", "57120"))
    parser.add_argument("--write", action="store_true", help="Enable confirmed Spatializer controls")
    parser.add_argument("--samples", type=Path, help="Use the Spatializer workstation sample library")
    parser.add_argument("--presets", type=Path, help="Use the Spatializer workstation preset library")
    parser.add_argument("--jack-routes", type=Path, help="Read audio links through the Spatializer JACK route owner")
    args = parser.parse_args()
    routing = (SpatializerRoutingReader(args.jack_routes, os.environ.get("BEACON_OUTPUT_TARGET", "r24"))
               if args.jack_routes else None)
    uvicorn.run(create_spatializer_app(args.osc_port, writable=args.write, sample_root=args.samples,
                                     preset_dir=args.presets, routing=routing,
                                     recording_dir=Path.home() / ".local/share/harmonic-lab/spatializer-takes"),
                host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
