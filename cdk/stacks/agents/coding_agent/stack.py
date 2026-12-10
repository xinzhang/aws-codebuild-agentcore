"""Coding agent: ECR repository, AgentCore runtime, and invoker Lambda.

ApplicationStack is the small-talker stack. This construct id is
CodingAgentStack. Do not rename that one.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from aws_cdk import (
    BundlingOptions,
    BundlingOutput,
    CfnOutput,
    Duration,
    IgnoreMode,
    RemovalPolicy,
    Stack,
    Tags,
    aws_bedrockagentcore as agentcore,
    aws_ecr as ecr,
    aws_ecr_assets as ecr_assets,
    aws_iam as iam,
    aws_lambda as lambda_,
    aws_logs as logs,
)
from constructs import Construct

from invoker_config import invoker_function_name

# Runtime names cannot contain hyphens. The OpenTelemetry service name can.
RUNTIME_NAME = "coding_agent"
SERVICE_NAME = "coding-agent"
REPOSITORY_NAME = "agentcore-coding-agent"
FUNCTION_NAME = invoker_function_name("coding_agent")

# Australia geo cross-region profile for Claude Sonnet 4.6.
# Source ap-southeast-2 routes to Sydney and Melbourne. There is no
# in-region foundation-model endpoint for this model.
# https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-4-6.html
DEFAULT_MODEL_ID = "au.anthropic.claude-sonnet-4-6"
AU_DESTINATION_REGIONS = ("ap-southeast-2", "ap-southeast-4")
GEO_PREFIXES = ("au.", "apac.", "us.", "eu.", "jp.", "global.")

# Must match RunnerStack's role_name. This stack attaches extra permissions
# to that role. It does not modify RunnerStack.
RUNNER_ROLE_NAME = "agentcore-github-runner-role"

RUNTIME_LOG_PREFIX = "/aws/bedrock-agentcore/runtimes/"

# Docker ignore syntax. Hidden tests must not be in the image context.
IMAGE_EXCLUDES = [
    ".git",
    ".git/**",
    ".github",
    ".github/**",
    "**/__pycache__",
    "**/__pycache__/**",
    "**/.pytest_cache",
    "**/.pytest_cache/**",
    "**/.mypy_cache",
    "**/.mypy_cache/**",
    "**/.ruff_cache",
    "**/.ruff_cache/**",
    "**/.venv",
    "**/.venv/**",
    "**/venv",
    "**/venv/**",
    "cdk/cdk.out",
    "cdk/cdk.out/**",
    "**/hidden_tests",
    "**/hidden_tests/**",
    "evals/*/results",
    "evals/*/results/**",
    "**/.env",
    "**/.env.*",
    "**/.aws",
    "**/.aws/**",
]

_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
_BUCKET = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]\Z")


class CodingAgentStack(Stack):

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        lambda_code: lambda_.Code | None = None,
        image_uri: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)

        if not image_uri:
            context_uri = self.node.try_get_context("codingAgentImageUri")
            if isinstance(context_uri, str) and context_uri.strip():
                image_uri = context_uri.strip()

        model_id = _context_str(self, "codingAgentModelId") or DEFAULT_MODEL_ID
        if not _MODEL_ID.fullmatch(model_id):
            raise ValueError(f"Invalid codingAgentModelId: {model_id}")

        regions = destination_regions(
            model_id,
            self.region,
            _context_str(self, "codingAgentModelRegions") or None,
        )
        snapshot_bucket = _context_str(self, "codingAgentSnapshotBucket")
        snapshot_prefix = _context_str(self, "codingAgentSnapshotPrefix")
        if snapshot_bucket and not _BUCKET.fullmatch(snapshot_bucket):
            raise ValueError("codingAgentSnapshotBucket is not a bucket name")
        if snapshot_prefix and (
            snapshot_prefix.startswith("/") or ".." in snapshot_prefix.split("/")
        ):
            raise ValueError("codingAgentSnapshotPrefix must be a relative prefix")

        project_root = Path(__file__).resolve().parents[4]
        agent_dir = project_root / "agents" / "coding_agent"
        lambda_dir = agent_dir / "invoker"

        repository = ecr.Repository(
            self,
            "CodingAgentRepository",
            repository_name=REPOSITORY_NAME,
            image_scan_on_push=True,
            image_tag_mutability=ecr.TagMutability.MUTABLE,
            removal_policy=RemovalPolicy.DESTROY,
            empty_on_delete=True,
            lifecycle_rules=[
                ecr.LifecycleRule(
                    description="Keep the last 20 pushed images",
                    max_image_count=20,
                ),
            ],
        )

        if image_uri:
            _require_ecr_image_uri(image_uri)
            artifact = agentcore.AgentRuntimeArtifact.from_image_uri(image_uri)
        else:
            # Context is the repo root so the Dockerfile can copy task
            # workspaces. hidden_tests is excluded from that context.
            artifact = agentcore.AgentRuntimeArtifact.from_asset(
                str(project_root),
                file="agents/coding_agent/Dockerfile",
                platform=ecr_assets.Platform.LINUX_ARM64,
                exclude=IMAGE_EXCLUDES,
                ignore_mode=IgnoreMode.DOCKER,
            )

        runtime = agentcore.Runtime(
            self,
            "CodingAgentRuntime",
            runtime_name=RUNTIME_NAME,
            agent_runtime_artifact=artifact,
            description=(
                "Coding agent: headless Claude Code on Amazon Bedrock"
            ),
            environment_variables={
                "CLAUDE_CODE_USE_BEDROCK": "1",
                "AWS_REGION": self.region,
                "AWS_DEFAULT_REGION": self.region,
                "ANTHROPIC_MODEL": model_id,
                "ANTHROPIC_DEFAULT_SONNET_MODEL": model_id,
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                "TASKS_ROOT": "/opt/tasks",
                "CLAUDE_TIMEOUT_SECONDS": "600",
                "CLAUDE_MAX_TURNS": "20",
                "AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT": "true",
                "OTEL_SERVICE_NAME": SERVICE_NAME,
                "OTEL_RESOURCE_ATTRIBUTES": "deployment.environment.name=dev",
                "UNIFIED_TRACES_DESTINATION_ENABLED": "true",
            },
            tracing_enabled=True,
        )

        if image_uri:
            if _repository_name(image_uri) == REPOSITORY_NAME:
                repository.grant_pull(runtime.role)
            else:
                ecr.Repository.from_repository_name(
                    self,
                    "PrebuiltAgentImage",
                    _repository_name(image_uri),
                ).grant_pull(runtime.role)

        if lambda_code is None:
            lambda_code = lambda_.Code.from_asset(
                str(lambda_dir),
                exclude=[
                    ".venv",
                    ".venv/**",
                    "venv",
                    "venv/**",
                    "**/__pycache__/**",
                    "**/*.pyc",
                    ".pytest_cache",
                    ".pytest_cache/**",
                    "tests",
                    "tests/**",
                    ".env",
                    ".env.*",
                ],
                bundling=_lambda_bundling(),
            )

        log_group = logs.LogGroup(
            self,
            "InvokerLogGroup",
            log_group_name=f"/aws/lambda/{FUNCTION_NAME}",
            retention=logs.RetentionDays.ONE_MONTH,
            removal_policy=RemovalPolicy.DESTROY,
        )

        invoker = lambda_.Function(
            self,
            "AgentInvoker",
            function_name=FUNCTION_NAME,
            description="Invokes the coding-agent AgentCore runtime",
            runtime=lambda_.Runtime.PYTHON_3_12,
            architecture=lambda_.Architecture.ARM_64,
            handler="coding_handler.handler",
            code=lambda_code,
            memory_size=256,
            timeout=Duration.seconds(900),
            log_group=log_group,
            environment={
                "AGENT_RUNTIME_ARN": runtime.agent_runtime_arn,
                "AGENT_RUNTIME_QUALIFIER": "DEFAULT",
                "TRACE_SAMPLE_RATE": "1.0",
            },
        )

        runtime.grant_invoke_runtime(invoker)

        model_arns = invoke_arns(
            self.partition,
            self.account,
            self.region,
            model_id,
            regions,
        )
        runtime.role.add_to_principal_policy(
            iam.PolicyStatement(
                sid="InvokeCodingAgentModel",
                effect=iam.Effect.ALLOW,
                actions=[
                    "bedrock:InvokeModel",
                    "bedrock:InvokeModelWithResponseStream",
                ],
                resources=model_arns,
            )
        )

        if is_geo_profile(model_id):
            # Claude Code calls GetInferenceProfile to learn the profile's
            # foundation model. Scoped to this profile, not every profile.
            runtime.role.add_to_principal_policy(
                iam.PolicyStatement(
                    sid="GetCodingAgentInferenceProfile",
                    effect=iam.Effect.ALLOW,
                    actions=["bedrock:GetInferenceProfile"],
                    resources=[model_arns[0]],
                )
            )

        # Claude Sonnet on Bedrock is a Marketplace model. Subscribe cannot
        # be scoped to a model ARN; CalledViaLast limits it to Bedrock.
        runtime.role.add_to_principal_policy(
            iam.PolicyStatement(
                sid="AllowMarketplaceSubscription",
                effect=iam.Effect.ALLOW,
                actions=[
                    "aws-marketplace:ViewSubscriptions",
                    "aws-marketplace:Subscribe",
                ],
                resources=["*"],
                conditions={
                    "StringEquals": {"aws:CalledViaLast": "bedrock.amazonaws.com"},
                },
            )
        )

        runtime.role.add_to_principal_policy(
            iam.PolicyStatement(
                sid="PutRuntimeLogResourcePolicy",
                effect=iam.Effect.ALLOW,
                actions=["logs:PutResourcePolicy"],
                resources=[
                    (
                        f"arn:{self.partition}:logs:{self.region}:"
                        f"{self.account}:log-group:{RUNTIME_LOG_PREFIX}*"
                    ),
                ],
            )
        )

        if snapshot_bucket:
            runtime.role.add_to_principal_policy(
                iam.PolicyStatement(
                    sid="ReadTaskSnapshots",
                    effect=iam.Effect.ALLOW,
                    actions=["s3:GetObject"],
                    resources=[_snapshot_arn(snapshot_bucket, snapshot_prefix)],
                )
            )

        # The build job pushes with the runner role, and the smoke test and
        # eval invoke this function with that same role. RunnerStack only
        # allows the small-talker repository and function. Attaching the
        # extra policy here leaves that stack's template unchanged.
        runner = iam.Role.from_role_name(
            self,
            "GitHubRunnerRole",
            RUNNER_ROLE_NAME,
            mutable=True,
        )
        invoker.grant_invoke(runner)
        runner.add_to_principal_policy(
            iam.PolicyStatement(
                sid="PushCodingAgentImage",
                effect=iam.Effect.ALLOW,
                actions=[
                    "ecr:BatchCheckLayerAvailability",
                    "ecr:BatchGetImage",
                    "ecr:CompleteLayerUpload",
                    "ecr:DescribeImages",
                    "ecr:DescribeRepositories",
                    "ecr:GetDownloadUrlForLayer",
                    "ecr:InitiateLayerUpload",
                    "ecr:PutImage",
                    "ecr:UploadLayerPart",
                ],
                resources=[repository.repository_arn],
            )
        )

        # TODO: do not add an AgentCore online evaluation for this agent yet.
        # Code-based evaluators exist (a Lambda at trace, tool, or session
        # level) but an enabled online config would score traces continuously.
        # Hidden pytest fixtures are not on the trace, so the CI harness is
        # the gate. See the README for the evaluator docs.

        Tags.of(self).add("Project", "aws-codebuild-agentcore")
        Tags.of(self).add("Environment", "dev")
        Tags.of(self).add("ManagedBy", "CDK")

        self.runtime = runtime
        self.invoker = invoker
        self.repository = repository

        CfnOutput(self, "AgentRuntimeArn", value=runtime.agent_runtime_arn)
        CfnOutput(self, "AgentRuntimeId", value=runtime.agent_runtime_id)
        CfnOutput(self, "AgentRuntimeName", value=RUNTIME_NAME)
        CfnOutput(self, "AgentRuntimeQualifier", value="DEFAULT")
        CfnOutput(self, "LambdaFunctionName", value=invoker.function_name)
        CfnOutput(self, "LambdaFunctionArn", value=invoker.function_arn)
        CfnOutput(self, "RepositoryName", value=repository.repository_name)
        CfnOutput(self, "RepositoryUri", value=repository.repository_uri)
        CfnOutput(self, "BedrockModelId", value=model_id)
        CfnOutput(self, "LambdaLogGroup", value=log_group.log_group_name)
        if image_uri:
            CfnOutput(self, "AgentImageUri", value=image_uri)


def destination_regions(
    model_id: str,
    source_region: str,
    override: str | None,
) -> tuple[str, ...]:
    if override:
        regions = tuple(part.strip() for part in override.split(",") if part.strip())
        if not regions:
            raise ValueError("codingAgentModelRegions is empty")
        return regions
    if model_id.startswith("au."):
        return AU_DESTINATION_REGIONS
    if is_geo_profile(model_id):
        raise ValueError(
            "Set -c codingAgentModelRegions=region-a,region-b for this "
            "inference profile. The default au. profile routes to "
            "ap-southeast-2 and ap-southeast-4."
        )
    return (source_region,)


def is_geo_profile(model_id: str) -> bool:
    return any(model_id.startswith(prefix) for prefix in GEO_PREFIXES)


def foundation_model_id(model_id: str) -> str:
    for prefix in GEO_PREFIXES:
        if model_id.startswith(prefix):
            return model_id[len(prefix) :]
    return model_id


def invoke_arns(
    partition: str,
    account: str,
    source_region: str,
    model_id: str,
    regions: tuple[str, ...],
) -> list[str]:
    foundation = foundation_model_id(model_id)
    resources = [
        f"arn:{partition}:bedrock:{dest}::foundation-model/{foundation}"
        for dest in regions
    ]
    if is_geo_profile(model_id):
        resources.insert(
            0,
            (
                f"arn:{partition}:bedrock:{source_region}:{account}:"
                f"inference-profile/{model_id}"
            ),
        )
    return resources


def _snapshot_arn(bucket: str, prefix: str) -> str:
    key = f"{prefix.strip('/')}/*" if prefix else "*"
    return f"arn:aws:s3:::{bucket}/{key}"


def _context_str(stack: Stack, key: str) -> str:
    value = stack.node.try_get_context(key)
    if isinstance(value, str):
        return value.strip()
    return ""


def _lambda_bundling() -> BundlingOptions:
    return BundlingOptions(
        image=lambda_.Runtime.PYTHON_3_12.bundling_image,
        platform="linux/arm64",
        output_type=BundlingOutput.NOT_ARCHIVED,
        environment={
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            "PIP_NO_CACHE_DIR": "1",
        },
        command=[
            "bash",
            "-c",
            (
                "set -euo pipefail && "
                "python -m pip install "
                "-r /asset-input/requirements.txt "
                "-t /asset-output && "
                "cp /asset-input/coding_handler.py "
                "/asset-output/coding_handler.py"
            ),
        ],
    )


def _require_ecr_image_uri(image_uri: str) -> None:
    if ".dkr.ecr." not in image_uri or "/" not in image_uri:
        raise ValueError(
            "codingAgentImageUri must be an ECR image URI "
            "(<account>.dkr.ecr.<region>.amazonaws.com/<repository>:<tag>)"
        )
    path = image_uri.split("/", 1)[1]
    if ":" not in path or not path.rsplit(":", 1)[1]:
        raise ValueError("codingAgentImageUri must include an image tag")


def _repository_name(image_uri: str) -> str:
    return image_uri.split("/", 1)[1].rsplit(":", 1)[0]
