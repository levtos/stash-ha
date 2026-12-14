"""Check action forms before a YAML loader silently overwrites duplicate keys."""

from pathlib import Path

import yaml


def test_service_fields():
    path = Path(__file__).parents[1] / "custom_components/stash_ha/services.yaml"
    source = path.read_text(encoding="utf-8")
    duplicates = []
    stack = [yaml.compose(source, Loader=yaml.SafeLoader)]
    while stack:
        node = stack.pop()
        if isinstance(node, yaml.MappingNode):
            seen = set()
            for key, value in node.value:
                if key.value in seen:
                    duplicates.append((key.value, key.start_mark.line + 1))
                seen.add(key.value)
                stack.append(value)
        elif isinstance(node, yaml.SequenceNode):
            stack.extend(node.value)
    assert not duplicates

    actions = yaml.safe_load(source)
    assert set(actions) == {
        "metadata_scan",
        "metadata_clean",
        "metadata_generate",
        "metadata_auto_tag",
        "metadata_identify",
        "generate_screenshot",
        "save_activity",
    }
    for action, description in actions.items():
        fields = description["fields"]
        expected = {"config_entry_id"}
        server = fields["config_entry_id"]
        assert server["selector"] == {"config_entry": {"integration": "stash_ha"}}
        assert server.get("required", False) is False
        if action in ("generate_screenshot", "save_activity"):
            expected.add("scene_id")
            assert fields["scene_id"]["required"] is True
            assert fields["scene_id"]["selector"] == {"text": None}
        if action == "save_activity":
            expected.add("position")
            assert fields["position"]["required"] is True
            assert fields["position"]["selector"] == {
                "number": {"min": 0, "mode": "box"}
            }
        assert set(fields) == expected
