"""Local HA layout/manifest/translation checks (not hassfest or HACS validation)."""

import json
import re
from hashlib import sha256
from pathlib import Path
from struct import unpack

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "custom_components" / "eleconomy"


def object_without_duplicates(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=object_without_duplicates)


def keys(tree, prefix=()):
    return ({leaf for key, value in tree.items() for leaf in keys(value, (*prefix, key))}
            if isinstance(tree, dict) else {prefix})


def main():
    manifest = read_json(PACKAGE / "manifest.json")
    assert manifest["domain"] == PACKAGE.name and manifest["name"] == "Eleconomy"
    assert manifest["config_flow"] is True and (PACKAGE / "config_flow.py").is_file()
    assert manifest["iot_class"] == "local_push" and "websocket_api" in manifest["dependencies"]
    assert manifest["issue_tracker"] == manifest["documentation"] + "/issues"
    assert not manifest.get("requirements")
    ui = PACKAGE / "ui"
    assert {"frontend", "panel_custom"} <= set(manifest["dependencies"])
    assert read_json(ui / "version.json")["version"] == sha256((ui / "eleconomy.js").read_bytes()).hexdigest()[:16]
    assert (ui / "THIRD-PARTY-NOTICES.txt").is_file()
    icon = (PACKAGE / "brand" / "icon.png").read_bytes()
    assert icon[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR" and unpack(">II", icon[16:24]) == (256, 256)
    assert re.fullmatch(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
                        r"(?:-(?:alpha|beta|rc)\.(?:0|[1-9]\d*))?", manifest["version"])
    distribution = read_json(ROOT / "hacs.json")
    assert distribution["name"] == manifest["name"]
    assert distribution["homeassistant"] == "2026.11.1"
    en, fr = (read_json(PACKAGE / "translations" / f"{lang}.json") for lang in ("en", "fr"))
    assert keys(en) == keys(fr), "EN/FR translation keys differ"
    for locale in (en, fr):
        for category in ("config", "options"):
            steps = locale[category]["step"]
            for step in steps.values():
                assert step.get("data_description", {}).keys() <= step.get("data", {}).keys()
            for step_name in ("user", "reconfigure") if category == "config" else ("init",):
                assert steps[step_name]["data"]["mode"]
            for regime in ("base", "hphc", "tempo"):
                assert steps[f"finance_{regime}"]["data"]["confirm_graph"]
    print("HA manifest, local layout and EN/FR translations: OK")


if __name__ == "__main__":
    main()
