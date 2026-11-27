"""Loopback A2UI adapter for a running Spatializer engine."""
import argparse
from contextlib import asynccontextmanager
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from ..drivers.spatializer import BeaconStateReader
from .a2ui import local_request, spatializer_router
from .controls import spatializer_controls


def create_spatializer_app(osc_port: int, *, writable: bool = False) -> FastAPI:
    reader = BeaconStateReader(osc_port)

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

    app.include_router(spatializer_router(reader, local_request, writable))
    return app


def main():
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5051)
    parser.add_argument("--osc-port", type=int, default=os.environ.get("BEACON_OSC_PORT", "57120"))
    parser.add_argument("--write", action="store_true", help="Enable confirmed Spatializer controls")
    args = parser.parse_args()
    uvicorn.run(create_spatializer_app(args.osc_port, writable=args.write),
                host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
