"""Read and write a user-supplied access entry configuration."""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

try:
    import jsonschema  # type: ignore
except ImportError:
    jsonschema = None  # type: ignore

from validators import validate_https_url


CONFIG_DIR = Path(os.environ.get("LIT_DL_CONFIG_DIR", Path.home() / ".config" / "lit-dl"))
CONFIG_FILE = CONFIG_DIR / "access.json"
SCHEMA_FILE = Path(__file__).resolve().parent.parent / "data" / "access.schema.json"


def load_schema() -> dict[str, Any]:
    return json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))


def config_exists() -> bool:
    return CONFIG_FILE.exists()


def validate(config: dict[str, Any]) -> list[str]:
    if not isinstance(config, dict):
        return ["configuration must be a JSON object"]

    errors: list[str] = []
    if config.get("version") != 1:
        errors.append("version must be 1")

    entry = config.get("access", {}).get("resource_entry_url", "")
    ok, message = validate_https_url(entry, "resource entry URL")
    if not ok:
        errors.append(message)

    for key in ("web_of_science_url", "cnki_url"):
        value = config.get("discovery", {}).get(key)
        if value:
            ok, message = validate_https_url(value, key)
            if not ok:
                errors.append(message)

    if jsonschema is not None and not errors:
        try:
            jsonschema.validate(instance=config, schema=load_schema())
        except jsonschema.ValidationError as exc:  # type: ignore
            errors.append(f"schema validation failed: {exc.message}")
    return errors


def load_config() -> Optional[dict[str, Any]]:
    if not CONFIG_FILE.exists():
        return None
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        backup = CONFIG_FILE.with_suffix(".json.broken")
        shutil.copy2(CONFIG_FILE, backup)
        CONFIG_FILE.unlink(missing_ok=True)
        print(f"Invalid access configuration backed up to {backup}: {exc}")
        return None


def save_config(config: dict[str, Any]) -> Path:
    config.setdefault("access", {})
    config["access"].setdefault("configured_at", datetime.now(timezone.utc).isoformat())
    errors = validate(config)
    if errors:
        raise ValueError("invalid access configuration: " + "; ".join(errors))

    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(CONFIG_FILE, 0o600)
    return CONFIG_FILE


def backup_config() -> Optional[Path]:
    if not CONFIG_FILE.exists():
        return None
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = CONFIG_FILE.with_suffix(f".json.{timestamp}.bak")
    shutil.copy2(CONFIG_FILE, backup)
    return backup


def delete_config() -> bool:
    if not CONFIG_FILE.exists():
        return False
    backup_config()
    CONFIG_FILE.unlink()
    return True


def get_resource_entry() -> Optional[str]:
    config = load_config()
    if config is None:
        return None
    return config.get("access", {}).get("resource_entry_url")


if __name__ == "__main__":
    config = load_config()
    if config is None:
        print(f"Access entry is not configured: {CONFIG_FILE}")
    else:
        errors = validate(config)
        print("Access configuration is valid" if not errors else "; ".join(errors))
