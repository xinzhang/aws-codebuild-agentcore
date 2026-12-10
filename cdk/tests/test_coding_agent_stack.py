import json
from pathlib import Path

import aws_cdk as cdk
import pytest
from aws_cdk import aws_lambda as lambda_
from aws_cdk.assertions import Match, Template

from stacks.agents.coding_agent.stack import (
    DEFAULT_MODEL_ID,
    IMAGE_EXCLUDES,
    REPOSITORY_NAME,
    RUNTIME_NAME,
    CodingAgentStack,
)

PREBUILT_IMAGE_URI = (
    "123456789012.dkr.ecr.ap-southeast-2.amazonaws.com/"
    "agentcore-coding-agent:abc123"
)

INLINE_LAMBDA = lambda_.Code.from_inline(
    "def handler(event, context):\n    return {'status': 'ok'}\n"
)


def create_stack(image_uri=None, context=None):
    app = cdk.App(context=context)
    stack = CodingAgentStack(
        app,
        "TestCodingAgentStack",
        lambda_code=INLINE_LAMBDA,
        image_uri=image_uri,
        env=cdk.Environment(account="123456789012", region="ap-southeast-2"),
    )
    return app, stack


def create_template(image_uri=PREBUILT_IMAGE_URI, context=None):
    _, stack = create_stack(image_uri=image_uri, context=context)
    return Template.from_stack(stack)


def test_repository_runtime_and_lambda():
    template = create_template()

    template.has_resource_properties(
        "AWS::ECR::Repository",
        {
            "RepositoryName": REPOSITORY_NAME,
            "ImageScanningConfiguration": {"ScanOnPush": True},
            "LifecyclePolicy": Match.any_value(),
        },
    )
    template.has_resource_properties(
        "AWS::BedrockAgentCore::Runtime",
        {
            "AgentRuntimeName": RUNTIME_NAME,
            "AgentRuntimeArtifact": {
                "ContainerConfiguration": {"ContainerUri": PREBUILT_IMAGE_URI},
            },
            "NetworkConfiguration": {"NetworkMode": "PUBLIC"},
            "EnvironmentVariables": {
                "CLAUDE_CODE_USE_BEDROCK": "1",
                "AWS_REGION": "ap-southeast-2",
                "ANTHROPIC_MODEL": DEFAULT_MODEL_ID,
                "ANTHROPIC_DEFAULT_SONNET_MODEL": DEFAULT_MODEL_ID,
                "OTEL_SERVICE_NAME": "coding-agent",
                "OTEL_RESOURCE_ATTRIBUTES": "deployment.environment.name=dev",
                "UNIFIED_TRACES_DESTINATION_ENABLED": "true",
                "AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT": "true",
                "TASKS_ROOT": "/opt/tasks",
            },
        },
    )
    environment = next(iter(template.find_resources(
        "AWS::BedrockAgentCore::Runtime"
    ).values()))["Properties"]["EnvironmentVariables"]
    assert "AGENT_OBSERVABILITY_ENABLED" not in environment
    assert "OTEL_TRACES_EXPORTER" not in environment
    assert "ANTHROPIC_API_KEY" not in environment

    template.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "FunctionName": "agentcore-coding-agent-invoker",
            "Runtime": "python3.12",
            "Architectures": ["arm64"],
            "Handler": "coding_handler.handler",
            "MemorySize": 256,
            "Timeout": 900,
            "VpcConfig": Match.absent(),
        },
    )
    template.has_resource_properties(
        "AWS::Logs::LogGroup",
        {
            "LogGroupName": "/aws/lambda/agentcore-coding-agent-invoker",
            "RetentionInDays": 30,
        },
    )


def test_model_invoke_is_scoped_to_the_au_profile_and_destinations():
    template = create_template()
    statements = _statements(template)
    invoke = _sid(statements, "InvokeCodingAgentModel")
    assert _as_list(invoke["Action"]) == [
        "bedrock:InvokeModel",
        "bedrock:InvokeModelWithResponseStream",
    ]
    rendered = json.dumps(invoke["Resource"])
    assert "inference-profile/au.anthropic.claude-sonnet-4-6" in rendered
    assert "123456789012:inference-profile/" in rendered
    assert ":bedrock:ap-southeast-2::foundation-model/anthropic.claude-sonnet-4-6" in rendered
    assert ":bedrock:ap-southeast-4::foundation-model/anthropic.claude-sonnet-4-6" in rendered
    assert len(_as_list(invoke["Resource"])) == 3

    profile = _sid(statements, "GetCodingAgentInferenceProfile")
    assert profile["Action"] == "bedrock:GetInferenceProfile"
    assert "inference-profile/au.anthropic.claude-sonnet-4-6" in json.dumps(profile["Resource"])

    marketplace = _sid(statements, "AllowMarketplaceSubscription")
    assert marketplace["Resource"] == "*"
    assert marketplace["Condition"] == {
        "StringEquals": {"aws:CalledViaLast": "bedrock.amazonaws.com"},
    }

    spans = _sid(statements, "PutRuntimeLogResourcePolicy")
    assert spans["Action"] == "logs:PutResourcePolicy"

    actions = json.dumps(statements)
    assert "xray:PutTraceSegments" in actions
    assert "xray:PutTelemetryRecords" in actions
    assert "ecr:GetAuthorizationToken" in actions
    assert "ecr:BatchGetImage" in actions
    assert "bedrock-agentcore:InvokeAgentRuntime" in actions
    assert "s3:GetObject" not in actions


def test_model_override_changes_the_arns():
    override = "au.anthropic.claude-sonnet-4-5-20250929-v1:0"
    template = create_template(context={"codingAgentModelId": override})
    invoke = _sid(_statements(template), "InvokeCodingAgentModel")
    rendered = json.dumps(invoke["Resource"])
    assert override in rendered
    assert "foundation-model/anthropic.claude-sonnet-4-5-20250929-v1:0" in rendered
    assert DEFAULT_MODEL_ID not in rendered


def test_non_au_profile_requires_destination_regions():
    with pytest.raises(ValueError, match="codingAgentModelRegions"):
        create_template(context={"codingAgentModelId": "apac.anthropic.claude-sonnet-4-6"})


def test_snapshot_bucket_is_optional_and_scoped():
    template = create_template(context={
        "codingAgentSnapshotBucket": "task-snapshots",
        "codingAgentSnapshotPrefix": "coding",
    })
    statement = _sid(_statements(template), "ReadTaskSnapshots")
    assert statement["Action"] == "s3:GetObject"
    assert statement["Resource"] == "arn:aws:s3:::task-snapshots/coding/*"


def test_bad_bucket_name_is_rejected():
    with pytest.raises(ValueError, match="bucket"):
        create_template(context={"codingAgentSnapshotBucket": "Not_A_Bucket"})


def test_no_online_evaluation():
    template = create_template()
    assert template.find_resources("AWS::BedrockAgentCore::Evaluator") == {}
    assert template.find_resources("AWS::BedrockAgentCore::OnlineEvaluationConfig") == {}


def test_runner_can_push_the_image_and_invoke_the_function():
    template = create_template()
    statements = _statements(template)
    push = _sid(statements, "PushCodingAgentImage")
    assert "ecr:PutImage" in _as_list(push["Action"])
    assert "ecr:DescribeRepositories" in _as_list(push["Action"])
    assert "CodingAgentRepository" in json.dumps(push["Resource"])

    rendered = json.dumps(template.to_json())
    assert "agentcore-github-runner-role" in rendered
    assert "lambda:InvokeFunction" in rendered


def test_traces_go_to_xray():
    template = create_template()
    template.has_resource_properties("AWS::Logs::DeliverySource", {"LogType": "TRACES"})
    template.has_resource_properties(
        "AWS::Logs::DeliveryDestination",
        {"DeliveryDestinationType": "XRAY"},
    )


def test_outputs():
    template = create_template()
    for name in (
        "AgentRuntimeArn",
        "LambdaFunctionName",
        "RepositoryUri",
        "BedrockModelId",
    ):
        template.has_output(name, {"Value": Match.any_value()})


def test_asset_image_is_arm64_and_excludes_hidden_tests():
    assert any("hidden_tests" in pattern for pattern in IMAGE_EXCLUDES)
    app, _ = create_stack(image_uri=None)
    manifest = json.loads(
        (Path(app.synth().directory) / "TestCodingAgentStack.assets.json").read_text()
    )
    images = list(manifest["dockerImages"].values())
    assert len(images) == 1
    assert images[0]["source"]["platform"] == "linux/arm64"
    assert images[0]["source"]["dockerFile"] == "agents/coding_agent/Dockerfile"


def test_image_uri_without_a_tag_is_rejected():
    with pytest.raises(ValueError, match="image tag"):
        create_template(
            "123456789012.dkr.ecr.ap-southeast-2.amazonaws.com/agentcore-coding-agent"
        )


def test_default_model_matches_the_image():
    repo = Path(__file__).resolve().parents[2]
    dockerfile = (repo / "agents" / "coding_agent" / "Dockerfile").read_text()
    assert f"ANTHROPIC_MODEL={DEFAULT_MODEL_ID}" in dockerfile
    ignore = (repo / ".dockerignore").read_text()
    assert "hidden_tests" in ignore


def _statements(template: Template) -> list[dict]:
    return [
        statement
        for policy in template.find_resources("AWS::IAM::Policy").values()
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
    ]


def _sid(statements: list[dict], sid: str) -> dict:
    return next(statement for statement in statements if statement.get("Sid") == sid)


def _as_list(value: object) -> list:
    if isinstance(value, list):
        return value
    return [value]
