import json
import subprocess
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "tools" / "migrate_state.py"


def test_the_migration_turns_both_old_shapes_into_the_new_ones(tmp_path):
    (tmp_path / "links.json").write_text(json.dumps({"https://a.org/x": {"ok": True, "checked": "2026-12-08"},
                                                     "https://a.org/y": {"ok": False, "checked": "2026-12-08"}}))
    (tmp_path / "group-checks.json").write_text(json.dumps({"checked": "2026-12-08", "groups": [
        {"id": "g1", "link_ok": True, "registered": True, "revoked": False, "name_on_record": "G"},
        {"id": "g2", "link_ok": False, "registered": None, "revoked": None, "name_on_record": None}]}))
    subprocess.run([sys.executable, str(TOOL), str(tmp_path)], check=True)
    links = json.loads((tmp_path / "links.json").read_text())
    assert links["https://a.org/x"] == {"state": "ok", "checked": "2026-12-08", "last_ok": "2026-12-08"}
    assert links["https://a.org/y"] == {"state": "unconfirmed", "checked": "2026-12-08", "last_ok": None}
    groups = json.loads((tmp_path / "group-checks.json").read_text())["groups"]
    assert [(g["id"], g["link_state"], "link_ok" in g) for g in groups] == [("g1", "ok", False), ("g2", "unconfirmed", False)]
    subprocess.run([sys.executable, str(TOOL), str(tmp_path)], check=True)  # a second run changes nothing
    assert json.loads((tmp_path / "links.json").read_text()) == links
