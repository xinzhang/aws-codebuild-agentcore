
from aws_cdk import (
    Stack,
    CfnOutput,
    RemovalPolicy,
    aws_s3 as s3,
)
from constructs import Construct


class ValidationStack(Stack):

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

        bucket = s3.Bucket(
            self,
            "ValidationBucket",

            encryption=s3.BucketEncryption.S3_MANAGED,

            block_public_access=(
                s3.BlockPublicAccess.BLOCK_ALL
            ),

            enforce_ssl=True,

            removal_policy=RemovalPolicy.RETAIN,
        )

        CfnOutput(
            self,
            "BucketName",
            value=bucket.bucket_name,
        )
