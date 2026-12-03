"""Command line promotion, rollback, and status for the local serving registry."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from mekong_mlops.registry import RegistryError, promote_model, registry_status, rollback_model


def _default_registry_dir() -> Path:
    return Path(os.environ.get("MEKONG_REGISTRY_DIR", "artifacts/registry"))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Promote or roll back the local Mekong serving model")
    parser.add_argument("--registry-dir", type=Path, default=_default_registry_dir())
    commands = parser.add_subparsers(dest="command", required=True)

    promote = commands.add_parser("promote", help="Validate and promote a trained model artifact")
    promote.add_argument("--model", required=True, type=Path)
    promote.add_argument("--smoke-data", required=True, type=Path)

    rollback = commands.add_parser("rollback", help="Validate and activate a registered model version")
    rollback.add_argument("--to", required=True, dest="model_version")
    rollback.add_argument("--smoke-data", required=True, type=Path)

    commands.add_parser("status", help="Show the active and registered local versions")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "promote":
            result = promote_model(args.model, args.smoke_data, args.registry_dir)
        elif args.command == "rollback":
            result = rollback_model(args.model_version, args.smoke_data, args.registry_dir)
        else:
            result = registry_status(args.registry_dir)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    except (RegistryError, OSError, ValueError) as exc:
        print(json.dumps({"status": "REJECTED", "error_type": type(exc).__name__, "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
