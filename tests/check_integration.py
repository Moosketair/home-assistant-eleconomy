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
    for name, size in (("icon.png", 256), ("dark_icon.png", 256), ("dark_icon@2x.png", 512)):
        icon = (PACKAGE / "brand" / name).read_bytes()
        assert icon[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR"
        assert unpack(">II", icon[16:24]) == (size, size)
    assert re.fullmatch(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
                         r"(?:-(?:(?:alpha|rc)\.(?:0|[1-9]\d*)|beta\.(?:0|[1-9]\d*)"
                         r"(?:-exp\.[1-9]\d*)?))?", manifest["version"])
    distribution = read_json(ROOT / "hacs.json")
    assert distribution["name"] == manifest["name"]
    assert distribution["homeassistant"] == "2026.11.1"
    en, fr = (read_json(PACKAGE / "translations" / f"{lang}.json") for lang in ("en", "fr"))
    assert keys(en) == keys(fr), "EN/FR translation keys differ"
    for path in sorted(keys(en)):
        left, right = en, fr
        for key in path:
            left, right = left[key], right[key]
        placeholders = r"\{([a-zA-Z_][\w]*)\}"
        assert set(re.findall(placeholders, left)) == set(re.findall(placeholders, right)), path
    for locale in (en, fr):
        for category in ("config", "options"):
            steps = locale[category]["step"]
            for step in steps.values():
                assert step.get("data_description", {}).keys() <= step.get("data", {}).keys()
            for step_name in ("user", "reconfigure") if category == "config" else ("sources",):
                assert steps[step_name]["data"]["mode"]
            assert "period_map" not in steps["tariffs"]["data"]
            assert steps["period_states"]["data"]["state_hp"]
            for regime in ("base", "hphc", "tempo"):
                assert steps[f"finance_{regime}"]["data"]["confirm_graph"]
        assert locale["config"]["step"]["general"]["data"]["scope"]
        assert "advanced_only" in locale["options"]["step"]["init"]["menu_options"]
    print("HA manifest, local layout and EN/FR translations: OK")


if __name__ == "__main__":
    main()
