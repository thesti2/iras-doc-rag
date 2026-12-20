"""Build the Azure Function's package and upload it. Run `terraform apply` in infra/azure/ first.

uv run python scripts/deploy_azure_function.py
uv run python scripts/deploy_azure_function.py --build-only
"""

import argparse
import json
import shutil
import subprocess

from cloud_package import ROOT, build, megabytes

TERRAFORM = ROOT / "infra" / "azure"
BUILD = TERRAFORM / "build" / "function"
PACKAGES = [
    "azure-cosmos",
    "azure-functions",
    "azure-identity",
    "azure-monitor-opentelemetry",
    "azure-search-documents",
    "azure-storage-blob",
    "cachetools",
    "httpx",
    "openai",
    "pydantic",
    "pydantic-settings",
    "pyyaml",
]


def build_package() -> str:
    """The path of the zip file."""
    # Azure Functions looks for packages in exactly this folder.
    libraries = ".python_packages/lib/site-packages"
    build(BUILD, "azure", PACKAGES, "configs/azure_agentic.yaml", libraries)
    shutil.copytree(TERRAFORM / "function", BUILD, dirs_exist_ok=True)
    print(f"Built {BUILD}: {megabytes(BUILD):.0f} MB")
    return shutil.make_archive(str(BUILD), "zip", BUILD)


def upload(package: str) -> None:
    command = ["terraform", f"-chdir={TERRAFORM}", "output", "-json"]
    outputs = json.loads(subprocess.run(command, check=True, capture_output=True).stdout)
    az = shutil.which("az")  # on Windows this is az.cmd, which needs its full path
    if az is None:
        raise SystemExit("The Azure CLI (az) is not installed.")
    subprocess.run(
        [az, "functionapp", "deployment", "source", "config-zip", "--src", package]
        + ["--resource-group", outputs["resource_group"]["value"]]
        + ["--name", outputs["function_name"]["value"], "--output", "none"],
        check=True,
    )
    print("Uploaded.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-only", action="store_true")
    args = parser.parse_args()
    package = build_package()
    if not args.build_only:
        upload(package)


if __name__ == "__main__":
    main()
