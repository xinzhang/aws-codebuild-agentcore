import json
from pathlib import Path

import aws_cdk as cdk
import pytest

from aws_cdk import aws_lambda as lambda_

from aws_cdk.assertions import (
    Template,
    Match,
)

from stacks.agents.small_talker.application_stack import (
    ApplicationStack,
)


def create_stack(image_uri=None):

    app = cdk.App()

    stack = ApplicationStack(
        app,
        "TestApplicationStack",

        # Avoid real Lambda Docker bundling
        # when testing infrastructure.

        lambda_code=lambda_.Code.from_inline(
            "def handler(event, context):\n"
            "    return {'status': 'ok'}\n"
        ),

        image_uri=image_uri,

        env=cdk.Environment(
            account="123456789012",
            region="ap-southeast-2",
        ),
    )

    return app, stack


def create_template(image_uri=None):

    _, stack = create_stack(image_uri)

    return Template.from_stack(stack)


PREBUILT_IMAGE_URI = (
    "123456789012.dkr.ecr.ap-southeast-2.amazonaws.com/"
    "agentcore-small-talker:abc123"
)


# ----------------------------------------
# Test 1: AgentCore Runtime
# ----------------------------------------

def test_agentcore_runtime_created():

    template = create_template()

    template.resource_count_is(
        "AWS::BedrockAgentCore::Runtime",
        1,
    )

    template.has_resource_properties(
        "AWS::BedrockAgentCore::Runtime",
        {
            "AgentRuntimeName": (
                "small_talker"
            ),

            "AgentRuntimeArtifact": {
                "ContainerConfiguration": {
                    "ContainerUri": Match.any_value(),
                },
            },

            "NetworkConfiguration": {
                "NetworkMode": "PUBLIC",
            },
        },
    )


# ----------------------------------------
# Test 2: Lambda runtime configuration
# ----------------------------------------

def test_lambda_configuration():

    template = create_template()

    template.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "FunctionName": (
                "agentcore-small-talker-invoker"
            ),

            "Runtime": "python3.12",

            "Architectures": [
                "arm64",
            ],

            "Handler": "handler.handler",

            "MemorySize": 256,

            "Timeout": 120,

            "VpcConfig": Match.absent(),
        },
    )


# ----------------------------------------
# Test 3: Lambda environment variables
# ----------------------------------------

def test_lambda_runtime_reference():

    template = create_template()

    template.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "Environment": {
                "Variables": {
                    "AGENT_RUNTIME_ARN": {
                        # anyValue() cannot be nested in
                        # arrayWith(), so match the exact
                        # two-element GetAtt array instead.
                        "Fn::GetAtt": [
                            Match.string_like_regexp(
                                "^SmallTalkerRuntime"
                            ),
                            "AgentRuntimeArn",
                        ],
                    },

                    "AGENT_RUNTIME_QUALIFIER": (
                        "DEFAULT"
                    ),
                },
            },
        },
    )


# ----------------------------------------
# Test 4: IAM invocation permission
# ----------------------------------------

def test_agentcore_invocation_permission():

    template = create_template()

    template.has_resource_properties(
        "AWS::IAM::Policy",
        {
            "PolicyDocument": {
                "Statement": Match.array_with([
                    Match.object_like({
                        "Effect": "Allow",
                        "Action": (
                            "bedrock-agentcore:"
                            "InvokeAgentRuntime"
                        ),
                    }),
                ]),
            },
        },
    )


# ----------------------------------------
# Test 5: CloudWatch log retention
# ----------------------------------------

def test_lambda_log_group():

    template = create_template()

    template.has_resource_properties(
        "AWS::Logs::LogGroup",
        {
            "LogGroupName": (
                "/aws/lambda/"
                "agentcore-small-talker-invoker"
            ),

            "RetentionInDays": 30,
        },
    )


# ----------------------------------------
# Test 6: CloudFormation outputs
# ----------------------------------------

def test_stack_outputs():

    template = create_template()

    template.has_output(
        "AgentRuntimeArn",
        {
            "Value": Match.any_value(),
        },
    )

    template.has_output(
        "LambdaFunctionName",
        {
            "Value": Match.any_value(),
        },
    )

    template.has_output(
        "AgentRuntimeQualifier",
        {
            "Value": "DEFAULT",
        },
    )


# ----------------------------------------
# Test 7: AgentCore image built for ARM64
# ----------------------------------------

def test_agent_image_is_arm64():

    app, _ = create_stack()

    assembly = app.synth()

    # The default synthesizer lists Docker image assets in the
    # stack's asset manifest (<stack>.assets.json).
    manifest = json.loads(
        (
            Path(assembly.directory)
            / "TestApplicationStack.assets.json"
        ).read_text()
    )

    images = list(manifest["dockerImages"].values())

    assert len(images) == 1

    assert images[0]["source"]["platform"] == "linux/arm64"


def test_prebuilt_image_uri_is_used_as_is():

    template = create_template(PREBUILT_IMAGE_URI)

    template.has_resource_properties(
        "AWS::BedrockAgentCore::Runtime",
        {
            "AgentRuntimeArtifact": {
                "ContainerConfiguration": {
                    "ContainerUri": PREBUILT_IMAGE_URI,
                },
            },
        },
    )

    app, _ = create_stack(PREBUILT_IMAGE_URI)
    manifest = json.loads(
        (
            Path(app.synth().directory)
            / "TestApplicationStack.assets.json"
        ).read_text()
    )

    assert manifest.get("dockerImages", {}) == {}

    statements = _policy_statements(template)
    pull = [
        statement for statement in statements
        if "ecr:BatchGetImage" in json.dumps(statement.get("Action"))
        and "agentcore-small-talker" in json.dumps(statement.get("Resource"))
    ]
    assert pull, "runtime role was not granted pull on the prebuilt repository"


def test_image_uri_context_is_accepted():

    app = cdk.App(context={"agentImageUri": PREBUILT_IMAGE_URI})

    stack = ApplicationStack(
        app,
        "TestApplicationStack",
        lambda_code=lambda_.Code.from_inline(
            "def handler(event, context):\n"
            "    return {'status': 'ok'}\n"
        ),
        env=cdk.Environment(
            account="123456789012",
            region="ap-southeast-2",
        ),
    )

    template = Template.from_stack(stack)

    template.has_resource_properties(
        "AWS::BedrockAgentCore::Runtime",
        {
            "AgentRuntimeArtifact": {
                "ContainerConfiguration": {
                    "ContainerUri": PREBUILT_IMAGE_URI,
                },
            },
        },
    )


def test_image_uri_without_a_tag_is_rejected():

    with pytest.raises(ValueError, match="image tag"):
        create_template(
            "123456789012.dkr.ecr.ap-southeast-2.amazonaws.com/"
            "agentcore-small-talker"
        )


# ----------------------------------------
# Test 8: Runtime tracing delivered to X-Ray
# ----------------------------------------

def test_runtime_traces_delivered_to_xray():

    template = create_template()

    template.has_resource_properties(
        "AWS::Logs::DeliverySource",
        {"LogType": "TRACES"},
    )

    template.has_resource_properties(
        "AWS::Logs::DeliveryDestination",
        {"DeliveryDestinationType": "XRAY"},
    )

    template.resource_count_is("AWS::Logs::Delivery", 1)


# ----------------------------------------
# Test 9: Runtime env for Omni
# ----------------------------------------

def test_runtime_environment_names_the_service():

    template = create_template()

    template.has_resource_properties(
        "AWS::BedrockAgentCore::Runtime",
        {
            "AgentRuntimeName": "small_talker",
            "EnvironmentVariables": {
                "BEDROCK_MODEL_ID": "amazon.nova-micro-v1:0",
                "AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT": "true",
                "OTEL_SERVICE_NAME": "small-talker",
                "OTEL_RESOURCE_ATTRIBUTES": (
                    "deployment.environment.name=dev"
                ),
                "UNIFIED_TRACES_DESTINATION_ENABLED": "true",
            },
        },
    )

    resources = template.find_resources(
        "AWS::BedrockAgentCore::Runtime"
    )
    environment = next(iter(resources.values()))[
        "Properties"
    ]["EnvironmentVariables"]

    assert "AGENT_OBSERVABILITY_ENABLED" not in environment
    assert "OTEL_TRACES_EXPORTER" not in environment
    assert "OTEL_EXPORTER_OTLP_ENDPOINT" not in environment


# ----------------------------------------
# Test 10: Model invoke and telemetry
# ----------------------------------------

def _policy_statements(template):

    return [
        statement
        for policy in template.find_resources(
            "AWS::IAM::Policy"
        ).values()
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
    ]


def test_runtime_can_invoke_nova_micro_and_deliver_spans():

    template = create_template()
    statements = _policy_statements(template)

    invoke = next(
        statement for statement in statements
        if statement.get("Sid") == "InvokeSmallTalkerModel"
    )
    assert invoke["Action"] == [
        "bedrock:InvokeModel",
        "bedrock:InvokeModelWithResponseStream",
    ]
    assert (
        "foundation-model/amazon.nova-micro-v1:0"
        in json.dumps(invoke["Resource"])
    )

    spans = next(
        statement for statement in statements
        if statement.get("Sid") == "PutRuntimeLogResourcePolicy"
    )
    assert spans["Action"] == "logs:PutResourcePolicy"

    actions = json.dumps(statements)
    assert "xray:PutTraceSegments" in actions
    assert "xray:PutTelemetryRecords" in actions
    assert "ecr:BatchGetImage" in actions
    assert "ecr:GetAuthorizationToken" in actions

    metrics = next(
        statement for statement in statements
        if statement.get("Sid") == "CloudWatchMetrics"
    )
    assert metrics["Action"] == "cloudwatch:PutMetricData"
    assert metrics["Condition"] == {
        "StringEquals": {
            "cloudwatch:namespace": "bedrock-agentcore",
        },
    }


# ----------------------------------------
# Test 11: Online funniness evaluation
# ----------------------------------------

def test_online_funniness_evaluation():

    template = create_template()

    evaluators = template.find_resources(
        "AWS::BedrockAgentCore::Evaluator"
    )
    assert len(evaluators) == 1
    evaluator = next(iter(evaluators.values()))["Properties"]
    assert evaluator["EvaluatorName"] == "small_talker_funniness"
    assert evaluator["Level"] == "TRACE"

    judge = evaluator["EvaluatorConfig"]["LlmAsAJudge"]
    assert "{assistant_turn}" in judge["Instructions"]
    assert "{context}" in judge["Instructions"]
    assert (
        judge["ModelConfig"]["BedrockEvaluatorModelConfig"]["ModelId"]
        == "amazon.nova-micro-v1:0"
    )
    assert (
        judge["ModelConfig"]["BedrockEvaluatorModelConfig"]["InferenceConfig"]["MaxTokens"]
        > 400
    )
    assert [
        item["Value"]
        for item in judge["RatingScale"]["Numerical"]
    ] == [1, 2, 3, 4, 5]

    configs = template.find_resources(
        "AWS::BedrockAgentCore::OnlineEvaluationConfig"
    )
    assert len(configs) == 1
    config = next(iter(configs.values()))["Properties"]
    assert config["OnlineEvaluationConfigName"] == "small_talker_online"
    assert config["ExecutionStatus"] == "ENABLED"
    logs = config["DataSourceConfig"]["CloudWatchLogs"]
    assert logs["ServiceNames"] == ["small-talker"]
    assert logs["LogGroupNamePrefixes"] == [
        "/aws/bedrock-agentcore/runtimes/",
    ]
    assert config["Rule"]["SamplingConfig"]["SamplingPercentage"] == 100
    assert "EvaluatorId" in json.dumps(config["Evaluators"])
