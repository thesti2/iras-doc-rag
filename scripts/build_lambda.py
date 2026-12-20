"""Collect the files for the AWS Lambda function in infra/aws/build/lambda/.

uv run python scripts/build_lambda.py      then: terraform -chdir=infra/aws apply
"""

from cloud_package import ROOT, build, megabytes

BUILD = ROOT / "infra" / "aws" / "build" / "lambda"
PACKAGES = ["boto3", "cachetools", "pydantic", "pydantic-settings", "pyyaml"]


def main() -> None:
    build(BUILD, "aws", PACKAGES, "configs/aws_agentic.yaml")
    print(f"{BUILD}: {megabytes(BUILD):.0f} MB (Lambda's limit is 250 MB)")


if __name__ == "__main__":
    main()
