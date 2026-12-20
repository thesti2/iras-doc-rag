"""Copy the Azure endpoints and names from Terraform to .env.

    uv run python scripts/azure_env.py

Run it after every `terraform apply` in infra/azure/: the names change each time the resources
are created. Only the AZURE_ lines listed below change, and no values are printed.
"""

import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = ROOT / ".env"
OUTPUTS = (  # names in infra/azure/outputs.tf; in .env they are AZURE_<NAME>
    "storage_url",
    "storage_account_id",
    "search_endpoint",
    "foundry_endpoint",
    "chat_deployment",
    "embedding_deployment",
)


def with_values(env: str, values: dict[str, str]) -> str:
    """The text of .env with these variables set. Other lines stay as they are."""
    for name, value in values.items():
        line = f"{name}={value}"
        env, found = re.subn(rf"^{name}=.*$", lambda _, line=line: line, env, flags=re.MULTILINE)
        if not found:
            env = env.rstrip("\n") + f"\n{line}\n"
    return env


def main() -> None:
    command = ["terraform", f"-chdir={ROOT / 'infra' / 'azure'}", "output", "-json"]
    outputs = json.loads(subprocess.run(command, check=True, capture_output=True).stdout)
    if missing := [name for name in OUTPUTS if name not in outputs]:
        raise SystemExit(f"No Terraform output for: {', '.join(missing)}. Run `terraform apply`.")
    values = {f"AZURE_{name.upper()}": outputs[name]["value"] for name in OUTPUTS}
    ENV_FILE.write_text(with_values(ENV_FILE.read_text(encoding="utf-8"), values), encoding="utf-8")
    print(f"Updated in .env: {', '.join(values)}")


if __name__ == "__main__":
    main()
