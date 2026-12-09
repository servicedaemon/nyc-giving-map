"""The Mac-side tools in tools/: the .env writer the secret scripts share, and the spot check's reader."""

import importlib.util
import json
import stat
import subprocess
import sys
from pathlib import Path

import httpx

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def test_the_env_writer_replaces_a_name_keeps_the_rest_and_prints_nothing(tmp_path):
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=sk-test\nPUBLISH_SECRET=local-test\n")
    done = subprocess.run([sys.executable, TOOLS / "env_write.py", env], input="PUBLISH_SECRET=new-one\nMAP_SITE_URL=https://map.example\n",
                          capture_output=True, text=True)
    assert done.returncode == 0 and done.stdout == "" and done.stderr == ""
    assert env.read_text() == "ANTHROPIC_API_KEY=sk-test\nPUBLISH_SECRET=new-one\nMAP_SITE_URL=https://map.example\n"
    assert stat.S_IMODE(env.stat().st_mode) == 0o600


def test_the_env_writer_refuses_a_bad_name_and_changes_nothing(tmp_path):
    env = tmp_path / ".env"
    env.write_text("A=1\n")
    done = subprocess.run([sys.executable, TOOLS / "env_write.py", env], input="lower=2\n", capture_output=True, text=True)
    assert done.returncode != 0 and "2" not in done.stderr and env.read_text() == "A=1\n"


def spot_check():
    spec = importlib.util.spec_from_file_location("spot_check", TOOLS / "spot_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_spot_check_reads_the_live_listings_from_an_address():
    seen = []

    def answer(request):
        seen.append(str(request.url))
        return httpx.Response(200, json={"listings": [{"id": "a", "source": "loitering"}, {"id": "b", "source": "standing"}]})

    with httpx.Client(transport=httpx.MockTransport(answer)) as http:
        listings = spot_check().load_listings("https://map.example/", http)
    assert seen == ["https://map.example/data/listings.json"] and [l["id"] for l in listings] == ["a"]


def test_the_spot_check_reads_site_data_without_an_address(tmp_path, monkeypatch):
    module = spot_check()
    (tmp_path / "site" / "data").mkdir(parents=True)
    (tmp_path / "site" / "data" / "listings.json").write_text(json.dumps({"listings": [{"id": "c", "source": "inbox"}]}))
    monkeypatch.setattr(module, "ROOT", tmp_path)
    assert [l["id"] for l in module.load_listings(None, None)] == ["c"]


def test_the_spot_check_takes_the_file_address_too():
    seen = []

    def answer(request):
        seen.append(str(request.url))
        return httpx.Response(200, json={"listings": []})

    with httpx.Client(transport=httpx.MockTransport(answer)) as http:
        spot_check().load_listings("https://artofservice.nyc/giving-map/data/listings.json", http)
    assert seen == ["https://artofservice.nyc/giving-map/data/listings.json"]


def _repo_with_notes(tmp_path):
    """A small repository shaped like this one: code, private notes in docs/, and the snapshot tool."""
    repo = tmp_path / "repo"
    (repo / "tools").mkdir(parents=True)
    (repo / "docs").mkdir()
    (repo / "src").mkdir()
    (repo / "tools" / "public_snapshot.sh").write_bytes((TOOLS / "public_snapshot.sh").read_bytes())
    (repo / "docs" / "plan.md").write_text("private notes\n")
    (repo / "src" / "app.py").write_text("print('map')\n")
    (repo / "notes.txt").write_text("not committed\n")
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.org"]
    subprocess.run([*git[:3], "init", "-q"], check=True)
    subprocess.run([*git, "add", "tools", "docs", "src"], check=True)
    subprocess.run([*git, "commit", "-qm", "start"], check=True)
    return repo


def test_the_public_snapshot_holds_the_committed_code_but_not_the_notes_or_history(tmp_path):
    repo, dest = _repo_with_notes(tmp_path), tmp_path / "public"
    subprocess.run(["bash", str(repo / "tools" / "public_snapshot.sh"), str(dest)], check=True, capture_output=True)
    files = sorted(str(p.relative_to(dest)) for p in dest.rglob("*") if p.is_file())
    assert files == ["src/app.py", "tools/public_snapshot.sh"]


def test_a_new_snapshot_replaces_the_last_one_in_a_clone_and_keeps_its_git(tmp_path):
    repo, dest = _repo_with_notes(tmp_path), tmp_path / "public"
    (dest / ".git").mkdir(parents=True)
    (dest / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (dest / "gone.py").write_text("deleted since\n")
    subprocess.run(["bash", str(repo / "tools" / "public_snapshot.sh"), str(dest)], check=True, capture_output=True)
    assert not (dest / "gone.py").exists() and (dest / ".git" / "HEAD").exists() and (dest / "src" / "app.py").exists()


def test_the_snapshot_refuses_a_folder_that_is_not_a_clone_or_is_this_repository(tmp_path):
    repo, other = _repo_with_notes(tmp_path), tmp_path / "other"
    other.mkdir()
    (other / "keep.txt").write_text("someone's file\n")
    for dest in (other, repo):
        done = subprocess.run(["bash", str(repo / "tools" / "public_snapshot.sh"), str(dest)], capture_output=True, text=True)
        assert done.returncode != 0
    assert (other / "keep.txt").exists() and (repo / "docs" / "plan.md").exists()
