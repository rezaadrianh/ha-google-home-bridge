"""Prepare narrowly scoped updates to the native Google Home YAML."""

from copy import deepcopy
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat
import tempfile

import yaml
from yaml.nodes import MappingNode, ScalarNode

DOMAIN = "google_assistant"
KEY_FILE = "ghb_google_home_service_account.json"
ENTITY_ID = re.compile(r"switch\.[a-z0-9_]+\Z")
PROJECT_ID = re.compile(r"[a-z][a-z0-9-]{4,28}[a-z0-9]\Z")


class ManualConfigError(ValueError):
    """The wizard cannot safely prepare or apply this change."""


@dataclass(frozen=True)
class Edit:
    """A single file edit and its expected native configuration."""

    path: Path
    original: str
    updated: str
    config: dict
    expected_file: dict
    credential: str | None = None


def _read(path):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 2_000_000:
            raise ManualConfigError("This YAML file is not a supported regular configuration file.")
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeError) as err:
        raise ManualConfigError("The wizard could not read this YAML file.") from err


def _mapping(node):
    if not isinstance(node, MappingNode) or node.tag != "tag:yaml.org,2002:map":
        raise ManualConfigError("This YAML section uses a layout the wizard cannot edit safely.")
    result = {}
    for key, value in node.value:
        if not isinstance(key, ScalarNode) or key.tag != "tag:yaml.org,2002:str" or key.value in result:
            raise ManualConfigError("Resolve duplicate or merged YAML keys before applying this change.")
        result[key.value] = (key, value)
    return result


def _compose(text):
    try:
        return yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.YAMLError as err:
        raise ManualConfigError("Home Assistant YAML contains a syntax error.") from err


def _insert(text, node, lines, parent_key=None):
    indent = parent_key.start_mark.column + 2 if parent_key else 0
    if node.value:
        first = node.value[0][0].start_mark
        if node.flow_style or first.index < node.start_mark.index:
            raise ManualConfigError("The wizard cannot safely insert into this inline or aliased YAML section.")
        at = first.index - first.column
        indent = first.column
        block = "".join(" " * indent + line + "\n" for line in lines)
        return text[:at] + block + text[at:]
    block = "".join(" " * indent + line + "\n" for line in lines)
    if parent_key and node.start_mark.line != parent_key.start_mark.line:
        raise ManualConfigError("This YAML section uses an unsupported empty mapping.")
    return text[:node.start_mark.index] + ("\n" if parent_key else "") + block + text[node.end_mark.index:]


def _include(config_dir, container, node):
    ref = Path(node.value)
    if ref.is_absolute() or ".." in ref.parts or ref.suffix not in {".yaml", ".yml"}:
        raise ManualConfigError("The !include must point to a YAML file inside the HA configuration directory.")
    path = container.parent / ref
    if not path.resolve().is_relative_to(config_dir):
        raise ManualConfigError("The wizard cannot edit an include outside the HA configuration directory.")
    text = _read(path)
    return path, text, _compose(text)


def _set_exposure(text, mapping, parent, entity_id):
    entries = _mapping(mapping)
    if entity_id not in entries:
        return _insert(text, mapping, [f"{entity_id}:", "  expose: true"], parent)
    key, node = entries[entity_id]
    entry = _mapping(node)
    if "expose" not in entry:
        return _insert(text, node, ["expose: true"], key)
    exposed = entry["expose"][1]
    if (
        not isinstance(exposed, ScalarNode) or exposed.tag != "tag:yaml.org,2002:bool"
        or exposed.start_mark.index < entry["expose"][0].end_mark.index
    ):
        raise ManualConfigError("The existing expose value is controlled by a secret, alias, or unsupported YAML.")
    return text[:exposed.start_mark.index] + "true" + text[exposed.end_mark.index:]


def _clean_key(project, key):
    if not isinstance(project, str) or not PROJECT_ID.fullmatch(project):
        raise ManualConfigError("Enter the Project ID shown in Google Developer Console.")
    if (
        not isinstance(key, dict) or key.get("type") != "service_account"
        or key.get("project_id") != project or not isinstance(key.get("client_email"), str)
        or not key["client_email"].endswith(f"@{project}.iam.gserviceaccount.com")
        or not isinstance(key.get("private_key"), str)
        or not key["private_key"].startswith("-----BEGIN PRIVATE KEY-----")
        or not key["private_key"].strip().endswith("-----END PRIVATE KEY-----")
    ):
        raise ManualConfigError("Choose the service account JSON key downloaded for this exact project.")
    return json.dumps({"client_email": key["client_email"], "private_key": key["private_key"]}) + "\n"


def prepare(config_dir, load, entity_id, *, project=None, key=None):
    """Prepare an edit, preserving every unrelated YAML value and text."""
    if not ENTITY_ID.fullmatch(entity_id or ""):
        raise ManualConfigError("Select the tested proxy switch first.")
    config_dir = config_dir.resolve()
    path = config_dir / "configuration.yaml"
    original = _read(path)
    root_node = _compose(original)
    root = _mapping(root_node) if root_node is not None else {}
    config = load(path)
    ha_config = config.get("homeassistant") or {}
    packages = ha_config.get("packages") or {} if isinstance(ha_config, dict) else {}
    if not isinstance(packages, dict):
        raise ManualConfigError("The Home Assistant package configuration is not a mapping.")
    if any(isinstance(package, dict) and DOMAIN in package for package in packages.values()):
        raise ManualConfigError("Google Home is configured through HA packages. The wizard left those files untouched.")
    expected = deepcopy(config)
    if DOMAIN not in root:
        if DOMAIN in config:
            raise ManualConfigError("Google Home is configured by an include the wizard cannot identify.")
        credential = _clean_key(project, key)
        key_path = config_dir / KEY_FILE
        if key_path.exists() or key_path.is_symlink():
            raise ManualConfigError(f"{KEY_FILE} already exists. The wizard will not replace it.")
        google = {
            "project_id": project, "service_account": json.loads(credential),
            "report_state": True, "expose_by_default": False,
            "entity_config": {entity_id: {"expose": True}},
        }
        lines = [
            "google_assistant:", f"  project_id: {project}", f"  service_account: !include {KEY_FILE}",
            "  report_state: true", "  expose_by_default: false", "  entity_config:",
            f"    {entity_id}:", "      expose: true",
        ]
        updated = original.rstrip("\r\n") + "\n\n" + "\n".join(lines) + "\n"
        expected[DOMAIN] = google
        return Edit(path, original, updated, expected, expected, credential)

    if key is not None:
        raise ManualConfigError("Google Home already has YAML configuration. Use its existing project and credentials.")
    google = expected.get(DOMAIN)
    if not isinstance(google, dict) or not google.get("project_id"):
        raise ManualConfigError("Home Assistant already has an incomplete Google Home YAML configuration.")
    current_entities = google.setdefault("entity_config", {})
    if not isinstance(current_entities, dict) or not isinstance(current_entities.get(entity_id, {}), dict):
        raise ManualConfigError("The existing entity_config is not a supported mapping.")
    current_entities.setdefault(entity_id, {})["expose"] = True
    parent, node = root[DOMAIN]
    expected_file = expected
    if node.tag == "!include" and isinstance(node, ScalarNode):
        path, original, node = _include(config_dir, path, node)
        parent, expected_file = None, google
    properties = _mapping(node)
    if "entity_config" not in properties:
        updated = _insert(original, node, ["entity_config:", f"  {entity_id}:", "    expose: true"], parent)
    else:
        parent, entities = properties["entity_config"]
        if entities.tag == "!include" and isinstance(entities, ScalarNode):
            path, original, entities = _include(config_dir, path, entities)
            parent, expected_file = None, current_entities
        updated = _set_exposure(original, entities, parent, entity_id)
    return Edit(path, original, updated, expected, expected_file)


def _write_temp(directory, text, mode=0o600):
    fd, filename = tempfile.mkstemp(prefix=".ghb-", suffix=".tmp", dir=directory)
    path = Path(filename)
    try:
        with os.fdopen(fd, "wb") as file:
            os.chmod(path, mode)
            file.write(text.encode("utf-8"))
            file.flush()
            os.fsync(file.fileno())
    except OSError:
        path.unlink(missing_ok=True)
        raise
    return path


def apply(config_dir, edit, load, validate):
    """Validate the staged YAML, then publish one backed-up edit atomically."""
    key_path = config_dir / KEY_FILE
    key_created = False
    staged = None
    try:
        validate(edit.config)
        if edit.credential:
            fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            key_created = True
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write(edit.credential)
                file.flush()
                os.fsync(file.fileno())
        mode = stat.S_IMODE(edit.path.stat().st_mode)
        staged = _write_temp(edit.path.parent, edit.updated, mode)
        if load(staged) != edit.expected_file:
            raise ManualConfigError("The YAML preview changed more than the selected Google Home configuration.")
        if _read(edit.path) != edit.original:
            raise ManualConfigError("The YAML file changed during setup. Refresh and try again.")
        backup_dir = config_dir / ".storage" / "ghb_manual_backups"
        if not backup_dir.resolve().is_relative_to(config_dir.resolve()):
            raise ManualConfigError("The backup directory must be inside Home Assistant configuration.")
        backup_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        backup = _write_temp(backup_dir, edit.original)
        os.replace(staged, edit.path)
        return str(backup.relative_to(config_dir))
    except Exception:
        if key_created:
            key_path.unlink(missing_ok=True)
        raise
    finally:
        if staged:
            staged.unlink(missing_ok=True)
