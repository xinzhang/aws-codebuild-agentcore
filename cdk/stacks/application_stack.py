
from pathlib import Path

from aws_cdk import (
    Stack,
    CfnOutput,
    Duration,
    RemovalPolicy,
    BundlingOptions,
    BundlingOutput,
    Tags,
    aws_bedrockagentcore as agentcore,
    aws_ecr_assets as ecr_assets,
    aws_lambda as lambda_,
    aws_logs as logs,
)
from constructs import Construct


class ApplicationStack(Stack):

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        lambda_code: lambda_.Code | None = None,
        **kwargs,
    ) -> None:

        super().__init__(
            scope,
            construct_id,
            **kwargs,
        )

        # ----------------------------------------
        # 1. Resolve application source directories
        # ----------------------------------------

        project_root = (
            Path(__file__).resolve().parents[2]
        )

        agent_dir = project_root / "agent"

        lambda_dir = project_root / "lambda"

        # ----------------------------------------
        # 2. AgentCore Docker Image Asset
        # ----------------------------------------

        # In Python, the DockerImageAssetOptions fields are passed
        # as keyword arguments rather than as an options object.
        artifact = (
            agentcore.AgentRuntimeArtifact.from_asset(
                str(agent_dir),

                platform=(
                    ecr_assets.Platform.LINUX_ARM64
                ),

                exclude=[
                    ".venv",
                    ".venv/**",
                    "venv",
                    "venv/**",
                    "**/__pycache__/**",
                    "**/*.pyc",
                    ".pytest_cache",
                    ".pytest_cache/**",
                    ".env",
                    ".env.*",
                    "tests",
                    "tests/**",
                ],
            )
        )

        # ----------------------------------------
        # 3. AgentCore Runtime
        # ----------------------------------------

        runtime = agentcore.Runtime(
            self,
            "EchoAgentRuntime",

            runtime_name="agentcore_echo_agent",

            agent_runtime_artifact=artifact,

            description=(
                "Python ARM64 Echo Agent "
                "deployed using AWS CDK"
            ),

            # Service-side runtime traces delivered to CloudWatch/X-Ray.
            # In-agent spans come from ADOT in the container (agent/Dockerfile).
            tracing_enabled=True,

            # PUBLIC network is the default.
            # HTTP is the default protocol.
            # IAM is the default authentication.
            #
            # The L2 construct automatically
            # creates the Runtime Execution Role.
            #
            # AgentCore automatically creates
            # the DEFAULT endpoint.
        )

        # ----------------------------------------
        # 4. Lambda ZIP Asset
        # ----------------------------------------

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

                bundling=BundlingOptions(
                    image=(
                        lambda_.Runtime
                        .PYTHON_3_12
                        .bundling_image
                    ),

                    platform="linux/arm64",

                    output_type=(
                        BundlingOutput.NOT_ARCHIVED
                    ),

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
                            "cp /asset-input/handler.py "
                            "/asset-output/handler.py"
                        ),
                    ],
                ),
            )

        # ----------------------------------------
        # 5. Lambda CloudWatch Log Group
        # ----------------------------------------

        function_name = "agentcore-echo-invoker"

        log_group = logs.LogGroup(
            self,
            "InvokerLogGroup",

            log_group_name=(
                f"/aws/lambda/{function_name}"
            ),

            retention=logs.RetentionDays.ONE_MONTH,

            removal_policy=RemovalPolicy.DESTROY,
        )

        # ----------------------------------------
        # 6. Lambda Invoker Function
        # ----------------------------------------

        invoker = lambda_.Function(
            self,
            "AgentInvoker",

            function_name=function_name,

            description=(
                "Invokes the AgentCore Echo Runtime"
            ),

            runtime=lambda_.Runtime.PYTHON_3_12,

            architecture=lambda_.Architecture.ARM_64,

            handler="handler.handler",

            code=lambda_code,

            memory_size=256,

            timeout=Duration.seconds(120),

            log_group=log_group,

            environment={
                "AGENT_RUNTIME_ARN": (
                    runtime.agent_runtime_arn
                ),

                "AGENT_RUNTIME_QUALIFIER": "DEFAULT",

                # Fraction of AgentCore calls whose traces are exported
                # (AgentCore takes sampling from the caller's traceparent).
                # 1.0 = every call in dev; lower it for high traffic.
                "TRACE_SAMPLE_RATE": "1.0",
            },

            # No VPC configuration.
            #
            # CDK creates the Lambda Execution Role.
        )

        # ----------------------------------------
        # 7. Grant Lambda permission to invoke
        #    this particular AgentCore Runtime
        # ----------------------------------------

        runtime.grant_invoke_runtime(invoker)

        # ----------------------------------------
        # 8. Resource tags
        # ----------------------------------------

        Tags.of(self).add(
            "Project",
            "aws-codebuild-agentcore",
        )

        Tags.of(self).add(
            "Environment",
            "dev",
        )

        Tags.of(self).add(
            "ManagedBy",
            "CDK",
        )

        # ----------------------------------------
        # 9. Expose resources
        # ----------------------------------------

        self.runtime = runtime

        self.invoker = invoker

        # ----------------------------------------
        # 10. CloudFormation Outputs
        # ----------------------------------------

        CfnOutput(
            self,
            "AgentRuntimeArn",
            value=runtime.agent_runtime_arn,
        )

        CfnOutput(
            self,
            "AgentRuntimeId",
            value=runtime.agent_runtime_id,
        )

        CfnOutput(
            self,
            "AgentRuntimeName",
            value="agentcore_echo_agent",
        )

        CfnOutput(
            self,
            "AgentRuntimeQualifier",
            value="DEFAULT",
        )

        CfnOutput(
            self,
            "LambdaFunctionName",
            value=invoker.function_name,
        )

        CfnOutput(
            self,
            "LambdaFunctionArn",
            value=invoker.function_arn,
        )

        CfnOutput(
            self,
            "LambdaExecutionRoleArn",
            value=invoker.role.role_arn,
        )

        CfnOutput(
            self,
            "LambdaLogGroup",
            value=log_group.log_group_name,
        )
