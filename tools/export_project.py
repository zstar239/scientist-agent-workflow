"""Create a local source archive with a transaction-consistent demonstration ledger."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_STUDIES = ("integration-study", "wine-demo")
ROOT_FILES = ("README.md", "AGENTS.md", "LICENSE", "THIRD_PARTY.md", ".gitignore", ".gitattributes")
TREES = {
    ".codex/agents": {".toml"},
    ".agents/agents": {".md"},
    "roles": {".md"},
    "workflow": {".py", ".json"},
    "docs": {".md", ".json"},
    "examples/wine": {".py", ".json", ".data", ".md", ".gitattributes"},
    "tests": {".py", ".json"},
    "tools": {".py"},
}


def safe_file(path: Path) -> bool:
    try:
        path.resolve().relative_to(ROOT)
    except ValueError:
        return False
    return path.is_file() and not path.is_symlink()


def project_files():
    for name in ROOT_FILES:
        path = ROOT / name
        if not safe_file(path):
            raise ValueError(f"Missing release file: {name}")
        yield name, path
    for folder, endings in TREES.items():
        base = ROOT / folder
        if not base.is_dir():
            raise ValueError(f"Missing release directory: {folder}")
        for directory, children, files in os.walk(base):
            directory = Path(directory)
            children[:] = sorted(name for name in children if not name.startswith(".")
                                 and name != "__pycache__" and not (directory / name).is_symlink()
                                 and not getattr((directory / name), "is_junction", lambda: False)())
            for name in sorted(files):
                path = directory / name
                if (path.suffix in endings or name in endings) and safe_file(path):
                    yield path.relative_to(ROOT).as_posix(), path


def snapshot_files(run_id: str, scratch: Path):
    from workflow import Ledger

    if not isinstance(run_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", run_id):
        raise ValueError("Expected a run ID within runs/")
    folder = f"runs/{run_id}"
    path = ROOT / folder / "ledger.sqlite3"
    if not safe_file(path):
        raise ValueError(f"Missing ledger for {run_id}")
    destination = scratch / "runs" / run_id
    destination.mkdir(parents=True)
    # Recreate every JSON view from the same database snapshot.
    source = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    dest = sqlite3.connect(destination / path.name)
    try:
        source.backup(dest)
    finally:
        dest.close()
        source.close()
    ledger = Ledger(destination)
    ledger.export()
    # Freeze evidence alongside the SQLite snapshot so its checked bytes are the bytes packaged.
    names = set()
    expected = {}
    if safe_file(path.parent / "REPORT.md"):
        names.add("REPORT.md")
    for task in ledger.snapshot()["tasks"].values():
        result = task.get("result") or {}
        names.update(result.get("artifacts", []))
        registered = dict(result.get("artifact_sha256", {}))
        if result.get("raw_artifact"):
            registered[result["raw_artifact"]] = result["raw_sha256"]
        registered.update(task["inputs"].get("study_protocol", {}).get("frozen_files", {}))
        for name, digest in registered.items():
            if name in expected and expected[name] != digest:
                raise ValueError(f"Conflicting evidence fingerprints: {name}")
            expected[name] = digest
            names.add(name)
    for name in sorted(names):
        rel = Path(name)
        if rel.is_absolute() or ".." in rel.parts:
            raise ValueError(f"Invalid registered artifact: {name}")
        member = path.parent / rel
        if not safe_file(member) or not member.resolve().is_relative_to(path.parent.resolve()):
            raise ValueError(f"Missing or external registered artifact: {name}")
        data = member.read_bytes()
        if name in expected and hashlib.sha256(data).hexdigest() != expected[name]:
            raise ValueError(f"Registered artifact changed since collection: {name}")
        target = destination / rel
        if target.exists():
            if target.read_bytes() != data:
                raise ValueError(f"Conflicting archive member: {name}")
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    for member in sorted(destination.rglob("*")):
        if member.is_file():
            yield f"{folder}/{member.relative_to(destination).as_posix()}", member


def build(*, include_runs=(), example_files=()) -> Path:
    """Optionally include explicit run IDs and project-relative extra experiment files."""
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    destination = dist / "scientist-agent-workflow.zip"
    with TemporaryDirectory(dir=dist) as temporary:
        scratch = Path(temporary)
        archive = scratch / "release.zip"
        manifest = []
        entries = dict(project_files())
        for run_id in dict.fromkeys((*PUBLIC_STUDIES, *include_runs)):
            for name, member in snapshot_files(run_id, scratch):
                if name in entries and entries[name] != member:
                    raise ValueError(f"Conflicting archive member: {name}")
                entries[name] = member
        for filename in example_files:
            rel = Path(filename)
            if rel.is_absolute() or not rel.parts or rel.parts[0] != "examples" or ".." in rel.parts:
                raise ValueError("Extra experiment files must be explicitly named under examples/")
            member = ROOT / rel
            if not safe_file(member):
                raise ValueError(f"Missing or external experiment file: {filename}")
            entries[rel.as_posix()] = member
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
            for name, path in sorted(entries.items()):
                data = path.read_bytes()
                bundle.writestr(name, data)
                manifest.append(f"{hashlib.sha256(data).hexdigest()}  {name}\n")
            bundle.writestr("MANIFEST.sha256", "".join(manifest))
        with ZipFile(archive) as bundle:
            if bundle.testzip() is not None:
                raise ValueError("Archive integrity check failed")
        os.replace(archive, destination)
    return destination


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    print(build().name)
