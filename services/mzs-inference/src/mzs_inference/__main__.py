"""Command-line entry point: ``mzs-inference [serve|check|version]``."""

from __future__ import annotations

import argparse
import json
import logging
import sys

from . import __version__
from .config import Config, ConfigError
from .http import create_app
from .models import ModelLoadError

EXIT_CONFIG = 78  # sysexits EX_CONFIG
EXIT_SOFTWARE = 70


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mzs-inference", description="MZS standalone ONNX Runtime reference inference service")
    parser.add_argument("--version", action="version", version=f"mzs-inference {__version__}")
    sub = parser.add_subparsers(dest="command")
    serve = sub.add_parser("serve", help="run the HTTP service (default)")
    serve.add_argument("--host", help="override MZS_INFERENCE_HOST")
    serve.add_argument("--port", type=int, help="override MZS_INFERENCE_PORT")
    sub.add_parser("check", help="validate configuration and models, print the redacted /v1/version payload, exit")
    sub.add_parser("version", help="print the /v1/version payload and exit")
    return parser


def _load(config: Config):
    app = create_app(config)
    app.ensure_started()
    return app


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    command = args.command or "serve"
    try:
        config = Config.from_env()
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_CONFIG
    logging.basicConfig(
        level=getattr(logging, config.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    if command in ("check", "version"):
        try:
            app = _load(config)
        except ModelLoadError as exc:
            print(f"model load failed: {exc}", file=sys.stderr)
            return EXIT_SOFTWARE
        payload = app._version_payload()  # noqa: SLF001 - CLI is part of the package
        if command == "check":
            payload = {"config": config.redacted(), **payload}
        json.dump(payload, sys.stdout, indent=2, ensure_ascii=False)
        sys.stdout.write("\n")
        return 0

    import uvicorn

    app = create_app(config)
    host = args.host or config.host
    port = args.port or config.port
    uvicorn.run(
        app,
        host=host,
        port=port,
        log_level="warning",
        access_log=False,
        lifespan="on",
        timeout_keep_alive=5,
        timeout_graceful_shutdown=10,
        server_header=False,
        date_header=False,
        ssl_certfile=str(config.tls_cert_file) if config.tls_cert_file else None,
        ssl_keyfile=str(config.tls_key_file) if config.tls_key_file else None,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
