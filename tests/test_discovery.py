from pathlib import Path

from doneproof_mcp.discovery import VerifierDiscovery


def test_discovers_manifest_verifiers(project: Path) -> None:
    profile = VerifierDiscovery().discover("task-1", project)
    argv = {tuple(item.argv) for item in profile.candidates}
    assert ("make", "verify") in argv
    assert ("make", "fail") in argv
    assert ("uv", "run", "pytest") in argv
    assert all(item.source for item in profile.candidates)


def test_discovers_nested_working_directory(project: Path) -> None:
    nested = project / "packages" / "api"
    nested.mkdir(parents=True)
    (nested / "package.json").write_text('{"scripts":{"test":"echo ok"}}')
    profile = VerifierDiscovery().discover("task-1", project)
    candidate = next(item for item in profile.candidates if item.source.endswith("package.json"))
    assert candidate.relative_cwd == "packages/api"
    assert candidate.argv == ["npm", "run", "test"]


def test_invalid_manifest_becomes_warning(project: Path) -> None:
    (project / "package.json").write_text("not-json")
    profile = VerifierDiscovery().discover("task-1", project)
    assert "Could not parse" in profile.warnings[0]
