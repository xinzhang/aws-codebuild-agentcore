"""CLI for the coding-agent eval. Prints the report; no other I/O policy."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import boto3
from botocore.config import Config

from coding_eval.invoker import LambdaInvoker
from coding_eval.judge import assess
from coding_eval.models import Task, Verdict
from coding_eval.reporting import publish_cloudwatch, to_markdown, write_json
from coding_eval.runner import load_config, load_tasks, run_evaluation

EVAL_DIR = Path(__file__).resolve().parents[1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Run the coding-agent fixtures against the deployed agent. "
            "Exit code is 1 when a gate is missed. A failed judge call is "
            "left out of mean_judge_score."
        ),
    )
    parser.add_argument("--config", type=Path, default=EVAL_DIR / "config.yaml")
    parser.add_argument("--function-name", help="Override the invoker Lambda name")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "ap-southeast-2"))
    parser.add_argument("--output", type=Path, default=EVAL_DIR / "results" / "report.json")
    parser.add_argument("--publish-cloudwatch", action="store_true")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    if args.function_name:
        config.function_name = args.function_name
    tasks = load_tasks(config.tasks_dir)

    lambda_client = boto3.client(
        "lambda",
        region_name=args.region,
        config=Config(
            connect_timeout=5,
            read_timeout=910,
            retries={"mode": "standard", "total_max_attempts": 1},
        ),
    )
    bedrock = boto3.client(
        "bedrock-runtime",
        region_name=config.judge_region,
        config=Config(retries={"mode": "adaptive", "max_attempts": 8}),
    )

    def judge_task(task: Task, diff: str) -> Verdict:
        return assess(
            bedrock,
            model_id=config.judge_model_id,
            task_prompt=task.prompt,
            diff=diff,
        )

    print(
        f"Evaluating {config.agent_name} via {config.function_name}: "
        f"{len(tasks)} tasks"
    )
    report = run_evaluation(
        config,
        tasks,
        LambdaInvoker(config.function_name, lambda_client),
        judge_task,
    )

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
        print(
            f"Published {count} datapoints to CloudWatch "
            f"namespace {config.cloudwatch_namespace}"
        )

    return 0 if report.passed else 1
