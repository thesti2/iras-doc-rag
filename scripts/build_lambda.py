"""Collect the files for the AWS Lambda function in infra/aws/build/lambda/.

    uv run python scripts/build_lambda.py      then: terraform -chdir=infra/aws apply

Only what the AWS pipeline needs goes in: no LangChain, Docling or FastAPI. The packages are the
Linux versions, because that is what Lambda runs, whatever this machine uses.
"""

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "infra" / "aws" / "build" / "lambda"
PACKAGES = ["boto3", "cachetools", "pydantic", "pydantic-settings", "pyyaml"]


def locked_versions() -> Path:
    """The versions from uv.lock, so Lambda runs what the tests ran."""
    out = BUILD.parent / "constraints.txt"
    export = ["uv", "export", "--group", "aws", "--no-hashes", "--no-emit-project", "--quiet"]
    subprocess.run([*export, "--output-file", str(out)], cwd=ROOT, check=True)
    return out


def main() -> None:
    shutil.rmtree(BUILD, ignore_errors=True)
    BUILD.mkdir(parents=True)
    subprocess.run(
        ["uv", "pip", "install", *PACKAGES, "--constraint", str(locked_versions())]
        + ["--target", str(BUILD), "--python-version", "3.14"]
        + ["--python-platform", "x86_64-manylinux_2_28", "--only-binary", ":all:", "--quiet"],
        check=True,
    )
    # Same layout as the repository, so paths in settings.py and the config keep working.
    skip = shutil.ignore_patterns("__pycache__", "results")
    shutil.copytree(ROOT / "src", BUILD / "src", ignore=skip)
    for name in ("configs/aws_agentic.yaml", "data/sources.yaml"):
        (BUILD / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, BUILD / name)
    size = sum(f.stat().st_size for f in BUILD.rglob("*") if f.is_file())
    print(f"{BUILD}: {size / 1e6:.0f} MB (Lambda's limit is 250 MB)")


if __name__ == "__main__":
    main()
