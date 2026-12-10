
from pathlib import Path

from aws_cdk import (
    Stack,
    CfnOutput,
    CfnTag,
    Duration,
    RemovalPolicy,
    BundlingOptions,
    BundlingOutput,
    Tags,
    aws_bedrockagentcore as agentcore,
    aws_ecr as ecr,
    aws_ecr_assets as ecr_assets,
    aws_iam as iam,
    aws_lambda as lambda_,
    aws_logs as logs,
)
from constructs import Construct

from invoker_config import invoker_function_name


# Runtime names cannot contain hyphens. The OpenTelemetry service name can.
RUNTIME_NAME = "small_talker"
SERVICE_NAME = "small-talker"
# Same name the eval invokes (evals/small_talker/config.yaml agent.function_name).
FUNCTION_NAME = invoker_function_name()

# On-demand Nova Micro in ap-southeast-2. Keep in sync with
# agents/small_talker/main.py DEFAULT_MODEL_ID and
# evals/small_talker/config.yaml. There is no au./apac. profile for
# this model; Sydney calls the foundation model ID directly.
MODEL_ID = "amazon.nova-micro-v1:0"

# AgentCore writes this runtime's spans under this prefix when unified
# trace destination is on. The online evaluation reads the same prefix.
RUNTIME_LOG_PREFIX = "/aws/bedrock-agentcore/runtimes/"


class ApplicationStack(Stack):

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        lambda_code: lambda_.Code | None = None,
        image_uri: str | None = None,
        **kwargs,
    ) -> None:

        super().__init__(
            scope,
            construct_id,
            **kwargs,
        )

        # CI passes -c agentImageUri=<account>.dkr.ecr.<region>.amazonaws.com/repo:tag
        # after the build job pushes. Local `cdk deploy` omits it and CDK
        # builds the ARM64 asset itself.
        if not image_uri:
            context_uri = self.node.try_get_context("agentImageUri")
            if isinstance(context_uri, str) and context_uri.strip():
                image_uri = context_uri.strip()

        # ----------------------------------------
        # 1. Resolve application source directories
        # ----------------------------------------

        # cdk/stacks/agents/small_talker/application_stack.py → repo root.
        project_root = (
            Path(__file__).resolve().parents[4]
        )

        agent_dir = (
            project_root / "agents" / "small_talker"
        )

        lambda_dir = project_root / "lambda"

        # ----------------------------------------
        # 2. Agent image
        # ----------------------------------------

        # A pre-built URI skips the Docker asset. Otherwise CDK builds
        # agents/small_talker for linux/arm64 during deploy (local fallback).
        if image_uri:
            _require_ecr_image_uri(image_uri)
            artifact = (
                agentcore.AgentRuntimeArtifact.from_image_uri(
                    image_uri
                )
            )
        else:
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
            "SmallTalkerRuntime",

            runtime_name=RUNTIME_NAME,

            agent_runtime_artifact=artifact,

            description=(
                "Small-talker: jokes and ice-breakers "
                "on Amazon Nova Micro"
            ),

            # Service-side runtime traces delivered to CloudWatch/X-Ray.
            # In-agent spans come from Strands via ADOT in the container.
            # AgentCore injects the OTEL exporter settings. These variables
            # only add the service name, the dev environment, content capture,
            # and the model id. They do not repeat the exporter defaults.
            environment_variables={
                "BEDROCK_MODEL_ID": MODEL_ID,
                "AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT": "true",
                "OTEL_SERVICE_NAME": SERVICE_NAME,
                "OTEL_RESOURCE_ATTRIBUTES": (
                    "deployment.environment.name=dev"
                ),
                "UNIFIED_TRACES_DESTINATION_ENABLED": "true",
            },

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

        # from_image_uri does not grant pull. The asset path does.
        if image_uri:
            repository = ecr.Repository.from_repository_name(
                self,
                "PrebuiltAgentImage",
                _repository_name(image_uri),
            )
            repository.grant_pull(runtime.role)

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

        function_name = FUNCTION_NAME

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
                "Invokes the small-talker AgentCore runtime"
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
        # 7b. Model invoke and span delivery
        # ----------------------------------------

        # The L2 role already allows runtime logs, X-Ray
        # PutTraceSegments/PutTelemetryRecords, CloudWatch metrics in the
        # bedrock-agentcore namespace, and ECR pull. These two are not in
        # that default policy.

        model_arn = (
            f"arn:{self.partition}:bedrock:{self.region}"
            f"::foundation-model/{MODEL_ID}"
        )

        runtime.role.add_to_principal_policy(
            iam.PolicyStatement(
                sid="InvokeSmallTalkerModel",
                effect=iam.Effect.ALLOW,
                actions=[
                    "bedrock:InvokeModel",
                    "bedrock:InvokeModelWithResponseStream",
                ],
                resources=[model_arn],
            )
        )

        # Unified traces need logs:PutResourcePolicy so X-Ray can write
        # spans into this runtime's log group.
        runtime.role.add_to_principal_policy(
            iam.PolicyStatement(
                sid="PutRuntimeLogResourcePolicy",
                effect=iam.Effect.ALLOW,
                actions=["logs:PutResourcePolicy"],
                resources=[
                    (
                        f"arn:{self.partition}:logs:{self.region}:"
                        f"{self.account}:log-group:"
                        f"{RUNTIME_LOG_PREFIX}*"
                    ),
                ],
            )
        )

        self._add_online_evaluation(model_arn)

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
            value=RUNTIME_NAME,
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

        CfnOutput(
            self,
            "BedrockModelId",
            value=MODEL_ID,
        )

        if image_uri:
            CfnOutput(
                self,
                "AgentImageUri",
                value=image_uri,
            )

    def _add_online_evaluation(self, model_arn: str) -> None:
        """Trace-level funniness evaluator, sampled in Omni.

        CloudFormation supports AWS::BedrockAgentCore::Evaluator and
        AWS::BedrockAgentCore::OnlineEvaluationConfig. The judge instruction
        uses the trace placeholders {context} and {assistant_turn}, so it can
        run online (no ground-truth placeholder).
        """

        tags = [
            CfnTag(key="Project", value="aws-codebuild-agentcore"),
            CfnTag(key="Environment", value="dev"),
            CfnTag(key="ManagedBy", value="CDK"),
        ]

        evaluator = agentcore.CfnEvaluator(
            self,
            "FunninessEvaluator",
            evaluator_name="small_talker_funniness",
            description=(
                "Scores a small-talker turn for funniness, "
                "or how engaging an ice-breaker is."
            ),
            level="TRACE",
            tags=tags,
            evaluator_config=agentcore.CfnEvaluator.EvaluatorConfigProperty(
                llm_as_a_judge=agentcore.CfnEvaluator.LlmAsAJudgeEvaluatorConfigProperty(
                    instructions=(
                        "You score one turn from the small-talker agent.\n\n"
                        "Conversation context:\n{context}\n\n"
                        "Assistant turn:\n{assistant_turn}\n\n"
                        "If the turn is a joke, score how funny it is. "
                        "If the turn is an ice-breaker, score how engaging "
                        "and appropriate it is. Use the whole scale from "
                        "1 (poor) to 5 (excellent). Score the line a person "
                        "would actually say."
                    ),
                    model_config=agentcore.CfnEvaluator.EvaluatorModelConfigProperty(
                        bedrock_evaluator_model_config=(
                            agentcore.CfnEvaluator.BedrockEvaluatorModelConfigProperty(
                                model_id=MODEL_ID,
                                inference_config=(
                                    agentcore.CfnEvaluator.InferenceConfigurationProperty(
                                        # CreateEvaluator rejects maxTokens <= 400.
                                        max_tokens=512,
                                        temperature=0,
                                    )
                                ),
                            )
                        ),
                    ),
                    rating_scale=agentcore.CfnEvaluator.RatingScaleProperty(
                        numerical=[
                            agentcore.CfnEvaluator.NumericalScaleDefinitionProperty(
                                value=1,
                                label="Poor",
                                definition="Not funny, or an ice-breaker that is awkward or off-topic.",
                            ),
                            agentcore.CfnEvaluator.NumericalScaleDefinitionProperty(
                                value=2,
                                label="Weak",
                                definition="An attempt with little payoff, or a generic opener.",
                            ),
                            agentcore.CfnEvaluator.NumericalScaleDefinitionProperty(
                                value=3,
                                label="Okay",
                                definition="A real joke with a mild payoff, or a friendly usable opener.",
                            ),
                            agentcore.CfnEvaluator.NumericalScaleDefinitionProperty(
                                value=4,
                                label="Good",
                                definition="Funny or specifically engaging for the situation.",
                            ),
                            agentcore.CfnEvaluator.NumericalScaleDefinitionProperty(
                                value=5,
                                label="Excellent",
                                definition="A line people would repeat, or a warm opener that is easy to answer.",
                            ),
                        ],
                    ),
                ),
            ),
        )

        eval_role = iam.Role(
            self,
            "EvaluationExecutionRole",
            role_name="small-talker-eval-role",
            description="Runs the small-talker online funniness evaluation",
            assumed_by=iam.ServicePrincipal(
                "bedrock-agentcore.amazonaws.com",
                conditions={
                    "StringEquals": {
                        "aws:SourceAccount": self.account,
                        "aws:ResourceAccount": self.account,
                    },
                    "ArnLike": {
                        "aws:SourceArn": [
                            self.format_arn(
                                service="bedrock-agentcore",
                                resource="evaluator",
                                resource_name="*",
                            ),
                            self.format_arn(
                                service="bedrock-agentcore",
                                resource="online-evaluation-config",
                                resource_name="*",
                            ),
                        ],
                    },
                },
            ),
        )

        eval_role.add_to_policy(
            iam.PolicyStatement(
                sid="CloudWatchLogReadStatement",
                actions=[
                    "logs:DescribeLogGroups",
                    "logs:GetQueryResults",
                    "logs:StartQuery",
                ],
                resources=["*"],
            )
        )

        eval_role.add_to_policy(
            iam.PolicyStatement(
                sid="CloudWatchLogWriteStatement",
                actions=[
                    "logs:CreateLogGroup",
                    "logs:CreateLogStream",
                    "logs:PutLogEvents",
                ],
                resources=[
                    (
                        f"arn:{self.partition}:logs:{self.region}:"
                        f"{self.account}:log-group:"
                        "/aws/bedrock-agentcore/evaluations/*"
                    ),
                ],
            )
        )

        eval_role.add_to_policy(
            iam.PolicyStatement(
                sid="CloudWatchIndexPolicyStatement",
                actions=[
                    "logs:DescribeIndexPolicies",
                    "logs:PutIndexPolicy",
                ],
                resources=[
                    (
                        f"arn:{self.partition}:logs:{self.region}:"
                        f"{self.account}:log-group:aws/spans"
                    ),
                    (
                        f"arn:{self.partition}:logs:{self.region}:"
                        f"{self.account}:log-group:aws/spans:*"
                    ),
                    (
                        f"arn:{self.partition}:logs:{self.region}:"
                        f"{self.account}:log-group:{RUNTIME_LOG_PREFIX}*"
                    ),
                    (
                        f"arn:{self.partition}:logs:{self.region}:"
                        f"{self.account}:log-group:{RUNTIME_LOG_PREFIX}*:*"
                    ),
                ],
            )
        )

        eval_role.add_to_policy(
            iam.PolicyStatement(
                sid="BedrockInvokeStatement",
                actions=[
                    "bedrock:InvokeModel",
                    "bedrock:InvokeModelWithResponseStream",
                ],
                resources=[model_arn],
            )
        )

        online = agentcore.CfnOnlineEvaluationConfig(
            self,
            "FunninessOnlineEvaluation",
            online_evaluation_config_name="small_talker_online",
            description=(
                "Scores small-talker traces with the funniness evaluator."
            ),
            execution_status="ENABLED",
            evaluation_execution_role_arn=eval_role.role_arn,
            tags=tags,
            data_source_config=(
                agentcore.CfnOnlineEvaluationConfig.DataSourceConfigProperty(
                    cloud_watch_logs=(
                        agentcore.CfnOnlineEvaluationConfig.CloudWatchLogsInputConfigProperty(
                            log_group_name_prefixes=[RUNTIME_LOG_PREFIX],
                            service_names=[SERVICE_NAME],
                        )
                    ),
                )
            ),
            rule=agentcore.CfnOnlineEvaluationConfig.RuleProperty(
                sampling_config=(
                    agentcore.CfnOnlineEvaluationConfig.SamplingConfigProperty(
                        sampling_percentage=100,
                    )
                ),
            ),
            evaluators=[
                agentcore.CfnOnlineEvaluationConfig.EvaluatorReferenceProperty(
                    evaluator_id=evaluator.attr_evaluator_id,
                ),
            ],
        )

        online.node.add_dependency(evaluator)
        online.node.add_dependency(eval_role)

        CfnOutput(
            self,
            "FunninessEvaluatorId",
            value=evaluator.attr_evaluator_id,
        )

        CfnOutput(
            self,
            "OnlineEvaluationConfigId",
            value=online.attr_online_evaluation_config_id,
        )


def _require_ecr_image_uri(image_uri: str) -> None:

    if ".dkr.ecr." not in image_uri or "/" not in image_uri:
        raise ValueError(
            "agentImageUri must be an ECR image URI "
            "(<account>.dkr.ecr.<region>.amazonaws.com/<repository>:<tag>)"
        )

    path = image_uri.split("/", 1)[1]

    if ":" not in path or not path.rsplit(":", 1)[1]:
        raise ValueError(
            "agentImageUri must include an image tag"
        )


def _repository_name(image_uri: str) -> str:

    return image_uri.split("/", 1)[1].rsplit(":", 1)[0]
