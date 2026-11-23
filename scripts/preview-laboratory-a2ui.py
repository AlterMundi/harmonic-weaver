"""Serve the real Weaver web app with a disposable session and no device runtime."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from harmonic_weaver.lab.app import create_app
from harmonic_weaver.lab.presets import seed_presets
from harmonic_weaver.lab.routing import PreparedRoutes
from harmonic_weaver.lab.store import SessionStore


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18889)
    parser.add_argument("--spatializer-osc-port", type=int, help="Opt in to querying an already running loopback engine")
    parser.add_argument("--a2ui-spatializer-write", action="store_true")
    args = parser.parse_args()
    if args.a2ui_spatializer_write and args.spatializer_osc_port is None:
        parser.error("--a2ui-spatializer-write requires --spatializer-osc-port")
    ui = root / "laboratory-ui" / "dist"
    if not (ui / "index.html").is_file():
        parser.error("Build laboratory-ui before opening the preview.")

    with TemporaryDirectory(prefix="weaver-a2ui-") as data:
        store = SessionStore(Path(data), prepare=PreparedRoutes)
        try:
            seed_presets(store)
            uvicorn.run(create_app(Path(data), store=store, ui_dir=ui,
                                   spatializer_osc_port=args.spatializer_osc_port,
                                   spatializer_write=args.a2ui_spatializer_write),
                        host="127.0.0.1", port=args.port)
        finally:
            store.close()


if __name__ == "__main__":
    main()
