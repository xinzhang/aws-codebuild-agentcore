
from aws_cdk import (
    Stack,
    CfnOutput,
    RemovalPolicy,
    Tags,
    aws_codeconnections as codeconnections,
)
from constructs import Construct


class GitHubConnectionStack(Stack):

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        **kwargs,
    ) -> None:

        super().__init__(
            scope,
            construct_id,
            **kwargs,
        )

        # Create AWS CodeConnections resource
        self.connection = codeconnections.CfnConnection(
            self,
            "GitHubConnection",
            connection_name="agentcore-github",
            provider_type="GitHub",
        )

        # Preserve the authorised connection
        # if the CloudFormation stack is deleted
        self.connection.apply_removal_policy(
            RemovalPolicy.RETAIN
        )

        # Expose ARN to other CDK stacks
        self.connection_arn = (
            self.connection.attr_connection_arn
        )

        # Resource tags
        Tags.of(self.connection).add(
            "Project",
            "aws-codebuild-agentcore",
        )

        Tags.of(self.connection).add(
            "Environment",
            "dev",
        )

        Tags.of(self.connection).add(
            "ManagedBy",
            "CDK",
        )

        # CloudFormation outputs
        CfnOutput(
            self,
            "ConnectionArn",
            value=self.connection_arn,
            description="AWS CodeConnections ARN for GitHub",
        )

        CfnOutput(
            self,
            "ConnectionName",
            value="agentcore-github",
            description="GitHub connection name",
        )
