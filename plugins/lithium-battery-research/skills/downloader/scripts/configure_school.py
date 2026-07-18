#!/usr/bin/env python3
"""Configure a user-supplied authorized resource entry.

The historical filename is retained for command compatibility. This helper has
no bundled institution presets and never discovers or probes authentication
endpoints.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from config import CONFIG_FILE, load_config, save_config, validate  # noqa: E402
from health_check import health_check  # noqa: E402
from validators import normalize_https_url  # noqa: E402
from wizard import Wizard, infer_access_from_url  # noqa: E402


def cmd_url(args: argparse.Namespace) -> int:
    data = Wizard().configure_from_url(args.url)
    print(json.dumps({"ok": True, **data}, ensure_ascii=False))
    return 0


def cmd_infer(args: argparse.Namespace) -> int:
    print(json.dumps(infer_access_from_url(args.url), ensure_ascii=False, indent=2))
    return 0


def cmd_show(_: argparse.Namespace) -> int:
    config = load_config()
    if config is None:
        print(f"Access entry is not configured: {CONFIG_FILE}")
        return 2
    errors = validate(config)
    print(json.dumps({"ok": not errors, "path": str(CONFIG_FILE), "errors": errors, "config": config}, indent=2))
    return 0 if not errors else 1


def cmd_discovery_url(args: argparse.Namespace) -> int:
    config = load_config()
    if config is None:
        print(f"Access entry is not configured: {CONFIG_FILE}")
        return 2
    config.setdefault("discovery", {})[args.kind] = normalize_https_url(args.url)
    path = save_config(config)
    print(json.dumps({"ok": True, "path": str(path), args.kind: args.url}))
    return 0


def cmd_health(args: argparse.Namespace) -> int:
    result = health_check(force=args.force)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Configure a user-supplied authorized resource entry.")
    sub = parser.add_subparsers(dest="command", required=True)

    url = sub.add_parser("url", help="Save an HTTPS resource or database entry URL supplied by the user.")
    url.add_argument("url")
    url.set_defaults(func=cmd_url)

    infer = sub.add_parser("infer", help="Validate and normalize an entry URL without saving it or making a request.")
    infer.add_argument("url")
    infer.set_defaults(func=cmd_infer)

    show = sub.add_parser("show", help="Show the local access configuration.")
    show.set_defaults(func=cmd_show)

    for command, key in (("wos-url", "web_of_science_url"), ("cnki-url", "cnki_url")):
        discovery = sub.add_parser(command, help=f"Save a user-supplied {key}.")
        discovery.add_argument("url")
        discovery.set_defaults(func=cmd_discovery_url, kind=key)

    health = sub.add_parser("health", help="Validate local configuration without contacting the endpoint.")
    health.add_argument("--force", action="store_true")
    health.set_defaults(func=cmd_health)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
