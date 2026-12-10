import aws_cdk as cdk

from aws_cdk.assertions import Template

from stacks.shared.agent_image_repository_stack import (
    AGENT_REPOSITORY_NAME,
    AgentImageRepositoryStack,
)


def create_template():

    app = cdk.App()

    stack = AgentImageRepositoryStack(
        app,
        "TestImageRepositoryStack",
        env=cdk.Environment(
            account="123456789012",
            region="ap-southeast-2",
        ),
    )

    return Template.from_stack(stack)


def test_repository_name_is_stable():

    template = create_template()

    template.resource_count_is("AWS::ECR::Repository", 1)

    template.has_resource_properties(
        "AWS::ECR::Repository",
        {
            "RepositoryName": AGENT_REPOSITORY_NAME,
            "ImageScanningConfiguration": {
                "ScanOnPush": True,
            },
            "ImageTagMutability": "MUTABLE",
            "EmptyOnDelete": True,
        },
    )


def test_repository_uri_is_exported():

    template = create_template()

    template.has_output("RepositoryUri", {})
    template.has_output("RepositoryName", {})
