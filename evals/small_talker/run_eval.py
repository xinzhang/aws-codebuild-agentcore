#!/usr/bin/env python3
"""Run the evaluation dataset against the deployed agent.

Examples:
  python run_eval.py                               # uses config.yaml
  python run_eval.py --publish-cloudwatch          # also send scores to CloudWatch
  AWS_PROFILE=dev python run_eval.py --region ap-southeast-2

Exit code is 1 if any metric misses its threshold.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import boto3
from botocore.config import Config

from agent_eval.invoker import LambdaInvoker
from agent_eval.reporting import publish_cloudwatch, to_markdown, write_json
from agent_eval.runner import load_config, load_dataset, run_evaluation, select_cases

EVAL_DIR = Path(__file__).resolve().parent


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=EVAL_DIR / "config.yaml")
    parser.add_argument("--dataset", type=Path, help="Override the dataset in config")
    parser.add_argument("--function-name", help="Override the invoker Lambda name in config")
    parser.add_argument(
        "--category",
        help="Score only this category (error cases are still included). 'all' scores the dataset.",
    )
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "ap-southeast-2"))
    parser.add_argument("--output", type=Path, default=EVAL_DIR / "results" / "report.json")
    parser.add_argument("--publish-cloudwatch", action="store_true")
    args = parser.parse_args()

    config = load_config(args.config)
    if args.dataset:
        config.dataset = args.dataset
    if args.function_name:
        config.function_name = args.function_name

    cases = select_cases(load_dataset(config.dataset), args.category)

    lambda_client = boto3.client(
        "lambda",
        region_name=args.region,
        config=Config(read_timeout=150, retries={"mode": "standard", "total_max_attempts": 2}),
    )

    print(f"Evaluating {config.agent_name} via {config.function_name}: "
          f"{len(cases)} cases, {len(config.metrics)} metrics")

    report = run_evaluation(config, cases, LambdaInvoker(config.function_name, lambda_client))

    write_json(report, args.output)
    markdown = to_markdown(report)
    print(markdown)
    print(f"Report written to {args.output}")

    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as summary:
            summary.write(markdown)

    if args.publish_cloudwatch:
        count = publish_cloudwatch(
            report,
            config.cloudwatch_namespace,
            boto3.client("cloudwatch", region_name=args.region),
        )
        print(f"Published {count} datapoints to CloudWatch namespace {config.cloudwatch_namespace}")

    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
