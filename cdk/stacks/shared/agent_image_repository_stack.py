from aws_cdk import (
    CfnOutput,
    RemovalPolicy,
    Stack,
    Tags,
    aws_ecr as ecr,
)
from constructs import Construct


# Fixed name so the build job can push before ApplicationStack exists,
# and so ApplicationStack can grant pull on the same repository.
AGENT_REPOSITORY_NAME = "agentcore-small-talker"


class AgentImageRepositoryStack(Stack):

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        **kwargs,
    ) -> None:

        super().__init__(scope, construct_id, **kwargs)

        repository = ecr.Repository(
            self,
            "AgentImageRepository",

            repository_name=AGENT_REPOSITORY_NAME,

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

        Tags.of(self).add("Project", "aws-codebuild-agentcore")
        Tags.of(self).add("Environment", "dev")
        Tags.of(self).add("ManagedBy", "CDK")

        self.repository = repository

        CfnOutput(
            self,
            "RepositoryName",
            value=repository.repository_name,
        )

        CfnOutput(
            self,
            "RepositoryUri",
            value=repository.repository_uri,
        )
