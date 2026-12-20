"""What the packages for AWS Lambda and the Azure Function have in common.

Only what the cloud pipeline needs goes in: no LangChain, Docling or FastAPI. The packages are the
Linux versions, because that is what both clouds run, whatever this machine uses.
"""

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build(folder: Path, group: str, packages: list[str], config: str, libraries: str = ".") -> None:
    """Fill `folder` with our code, its config and the packages (in the subfolder `libraries`)."""
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    subprocess.run(
        ["uv", "pip", "install", *packages, "--constraint", str(_locked_versions(folder, group))]
        + ["--target", str(folder / libraries), "--python-version", "3.14"]
        + ["--python-platform", "x86_64-manylinux_2_28", "--only-binary", ":all:", "--quiet"],
        check=True,
    )
    # Same layout as the repository, so paths in settings.py and the config keep working.
    skip = shutil.ignore_patterns("__pycache__", "results")
    shutil.copytree(ROOT / "src", folder / "src", ignore=skip)
    for name in (config, "data/sources.yaml"):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, folder / name)


def megabytes(folder: Path) -> float:
    return sum(f.stat().st_size for f in folder.rglob("*") if f.is_file()) / 1e6


def _locked_versions(folder: Path, group: str) -> Path:
    """The versions from uv.lock, so the cloud runs what the tests ran."""
    out = folder.parent / "constraints.txt"
    export = ["uv", "export", "--group", group, "--no-hashes", "--no-emit-project", "--quiet"]
    subprocess.run([*export, "--output-file", str(out)], cwd=ROOT, check=True)
    return out
