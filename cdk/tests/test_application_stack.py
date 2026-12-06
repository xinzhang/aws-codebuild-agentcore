import json
from pathlib import Path

import aws_cdk as cdk

from aws_cdk import aws_lambda as lambda_

from aws_cdk.assertions import (
    Template,
    Match,
)

from stacks.application_stack import (
    ApplicationStack,
)


def create_template():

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

        env=cdk.Environment(
            account="123456789012",
            region="ap-southeast-2",
        ),
    )

    return Template.from_stack(stack)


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
                "agentcore_echo_agent"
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
                "agentcore-echo-invoker"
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
                                "^EchoAgentRuntime"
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
                "agentcore-echo-invoker"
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

    app = cdk.App()

    ApplicationStack(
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
