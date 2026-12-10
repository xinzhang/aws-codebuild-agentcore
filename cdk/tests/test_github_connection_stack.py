
import aws_cdk as cdk

from aws_cdk.assertions import Template

from stacks.shared.github_connection_stack import (
    GitHubConnectionStack,
)


def test_github_connection_created():

    app = cdk.App()

    stack = GitHubConnectionStack(
        app,
        "TestGitHubConnectionStack",
    )

    template = Template.from_stack(stack)

    template.resource_count_is(
        "AWS::CodeConnections::Connection",
        1,
    )

    template.has_resource_properties(
        "AWS::CodeConnections::Connection",
        {
            "ConnectionName": "agentcore-github",
            "ProviderType": "GitHub",
        },
    )


def test_connection_retention_policy():

    app = cdk.App()

    stack = GitHubConnectionStack(
        app,
        "TestRetentionStack",
    )

    template = Template.from_stack(stack)

    template.has_resource(
        "AWS::CodeConnections::Connection",
        {
            "DeletionPolicy": "Retain",
            "UpdateReplacePolicy": "Retain",
        },
    )
