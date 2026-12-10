import json


import aws_cdk as cdk

from aws_cdk.assertions import Template, Match

from stacks.shared.runner_stack import RunnerStack


CONNECTION_ARN = (
    "arn:aws:codeconnections:"
    "ap-southeast-2:123456789012:"
    "connection/11111111-2222-3333-4444-555555555555"
)


def create_template():

    app = cdk.App()

    stack = RunnerStack(
        app,
        "TestRunnerStack",
        connection_arn=CONNECTION_ARN,
        github_owner="test-owner",
        github_repo="aws-codebuild-agentcore",
        env=cdk.Environment(
            account="123456789012",
            region="ap-southeast-2",
        ),
    )

    return Template.from_stack(stack)


def test_codebuild_project_created():

    template = create_template()

    template.resource_count_is(
        "AWS::CodeBuild::Project",
        1,
    )


def test_arm64_environment():

    template = create_template()

    template.has_resource_properties(
        "AWS::CodeBuild::Project",
        {
            "Environment": {
                "Type": "ARM_CONTAINER",
                "ComputeType": "BUILD_GENERAL1_SMALL",
                "PrivilegedMode": True,
                "Image": (
                    "aws/codebuild/"
                    "amazonlinux-aarch64-standard:3.0"
                ),
            },
            "VpcConfig": Match.absent(),
        },
    )


def test_github_connection_authentication():

    template = create_template()

    template.has_resource_properties(
        "AWS::CodeBuild::Project",
        {
            "Source": {
                "Type": "GITHUB",
                "Auth": {
                    "Type": "CODECONNECTIONS",
                    "Resource": CONNECTION_ARN,
                },
            },
        },
    )


def test_github_runner_webhook():

    template = create_template()

    template.has_resource_properties(
        "AWS::CodeBuild::Project",
        {
            "Triggers": {
                "Webhook": True,
                "FilterGroups": [
                    [
                        {
                            "Type": "EVENT",
                            "Pattern": "WORKFLOW_JOB_QUEUED",
                        },
                    ],
                ],
            },
        },
    )


def test_bootstrap_deployment_permissions():

    template = create_template()

    # Role ARNs include ${AWS::Partition}, so they render as Fn::Join
    # objects rather than plain strings; match on the serialized statement.
    statements = [
        statement
        for policy in template.find_resources("AWS::IAM::Policy").values()
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
        if statement.get("Sid") == "AssumeCDKBootstrapRoles"
    ]

    assert len(statements) == 1
    statement = statements[0]
    assert statement["Effect"] == "Allow"
    assert statement["Action"] == "sts:AssumeRole"

    resources = json.dumps(statement["Resource"])
    for role_type in ("deploy", "file-publishing", "image-publishing", "lookup"):
        assert (
            f"role/cdk-hnb659fds-{role_type}-role-123456789012-ap-southeast-2"
            in resources
        )


def test_smoke_test_invoke_permission():

    template = create_template()

    statements = [
        statement
        for policy in template.find_resources("AWS::IAM::Policy").values()
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
        if statement.get("Sid") == "InvokeSmokeTestFunction"
    ]

    assert len(statements) == 1
    statement = statements[0]
    assert statement["Effect"] == "Allow"
    assert statement["Action"] == "lambda:InvokeFunction"
    assert (
        ":lambda:ap-southeast-2:123456789012:function:agentcore-small-talker-invoker"
        in json.dumps(statement["Resource"])
    )


def test_eval_metrics_permission_scoped_to_namespace():

    template = create_template()

    statements = [
        statement
        for policy in template.find_resources("AWS::IAM::Policy").values()
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
        if statement.get("Sid") == "PublishEvaluationMetrics"
    ]

    assert len(statements) == 1
    statement = statements[0]
    assert statement["Action"] == "cloudwatch:PutMetricData"
    assert statement["Condition"] == {
        "StringEquals": {"cloudwatch:namespace": "AgentCoreEval"}
    }


def test_eval_judge_can_invoke_nova_micro():

    template = create_template()

    statements = [
        statement
        for policy in template.find_resources("AWS::IAM::Policy").values()
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
        if statement.get("Sid") == "InvokeEvalJudgeModel"
    ]

    assert len(statements) == 1
    statement = statements[0]
    assert statement["Action"] == [
        "bedrock:InvokeModel",
        "bedrock:InvokeModelWithResponseStream",
    ]
    assert (
        "foundation-model/amazon.nova-micro-v1:0"
        in json.dumps(statement["Resource"])
    )


def test_runner_can_push_the_agent_image():

    template = create_template()

    statements = [
        statement
        for policy in template.find_resources("AWS::IAM::Policy").values()
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
    ]

    auth = next(
        statement for statement in statements
        if statement.get("Sid") == "AgentImageAuth"
    )
    assert auth["Action"] == "ecr:GetAuthorizationToken"
    assert auth["Resource"] == "*"

    push = next(
        statement for statement in statements
        if statement.get("Sid") == "PushAgentImage"
    )
    assert "ecr:PutImage" in push["Action"]
    assert "ecr:InitiateLayerUpload" in push["Action"]
    assert (
        "repository/agentcore-small-talker"
        in json.dumps(push["Resource"])
    )


def test_concurrent_build_limit_allows_parallel_workflows():

    template = create_template()

    template.has_resource_properties(
        "AWS::CodeBuild::Project",
        {"ConcurrentBuildLimit": 3},
    )
