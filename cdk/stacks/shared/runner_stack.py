
from aws_cdk import (
    ArnFormat,
    CfnOutput,
    RemovalPolicy,
    Stack,
    Tags,
    aws_codebuild as codebuild,
    aws_iam as iam,
    aws_logs as logs,
)
from constructs import Construct

from invoker_config import invoker_function_name
from stacks.shared.agent_image_repository_stack import (
    AGENT_REPOSITORY_NAME,
)


class RunnerStack(Stack):

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        connection_arn: str,
        github_owner: str,
        github_repo: str,
        bootstrap_qualifier: str = "hnb659fds",
        smoke_test_function_name: str | None = None,
        eval_metrics_namespace: str = "AgentCoreEval",
        **kwargs,
    ) -> None:

        super().__init__(
            scope,
            construct_id,
            **kwargs,
        )

        # Default matches the Lambda ApplicationStack creates, which
        # itself comes from evals/small_talker/config.yaml.
        if smoke_test_function_name is None:
            smoke_test_function_name = invoker_function_name()

        project_name = "agentcore-github-runner"

        repository_url = (
            f"https://github.com/"
            f"{github_owner}/{github_repo}.git"
        )

        project_arn = self.format_arn(
            service="codebuild",
            resource="project",
            resource_name=project_name,
            arn_format=ArnFormat.SLASH_RESOURCE_NAME,
        )

        # ----------------------------------------
        # 1. CloudWatch Log Group
        # ----------------------------------------

        log_group = logs.LogGroup(
            self,
            "RunnerLogGroup",
            log_group_name=f"/aws/codebuild/{project_name}",
            retention=logs.RetentionDays.ONE_MONTH,
            removal_policy=RemovalPolicy.DESTROY,
        )

        # ----------------------------------------
        # 2. CodeBuild IAM Service Role
        # ----------------------------------------

        runner_role = iam.Role(
            self,
            "RunnerServiceRole",
            role_name=f"{project_name}-role",
            assumed_by=iam.ServicePrincipal(
                "codebuild.amazonaws.com",
                conditions={
                    "StringEquals": {
                        "aws:SourceAccount": self.account,
                    },
                    "ArnEquals": {
                        "aws:SourceArn": project_arn,
                    },
                },
            ),
            description=(
                "GitHub Actions runner role for "
                "AWS CDK deployment"
            ),
        )

        # ----------------------------------------
        # 3. CodeConnections Permissions
        # ----------------------------------------

        connection_policy = iam.PolicyStatement(
            sid="UseGitHubConnection",
            effect=iam.Effect.ALLOW,
            actions=[
                "codeconnections:GetConnection",
                "codeconnections:GetConnectionToken",
            ],
            resources=[
                connection_arn,
            ],
        )

        # ----------------------------------------
        # 4. CloudWatch Logs Permissions
        # ----------------------------------------

        logging_policy = iam.PolicyStatement(
            sid="WriteBuildLogs",
            effect=iam.Effect.ALLOW,
            actions=[
                "logs:CreateLogStream",
                "logs:PutLogEvents",
            ],
            resources=[
                log_group.log_group_arn,
            ],
        )

        # ----------------------------------------
        # 5. CDK Bootstrap AssumeRole Permissions
        # ----------------------------------------

        # cdk deploy from the GitHub runner assumes these bootstrap roles.
        # CloudFormation's cfn-exec role then updates this runner role.
        # Do not remove this statement or the codebuild.amazonaws.com trust
        # above. The in-flight deploy can finish, but the next workflow run
        # would be locked out. The first deploy of this stack is local:
        # the workflow runs on the CodeBuild project created here.

        bootstrap_role_types = [
            "deploy",
            "file-publishing",
            "image-publishing",
            "lookup",
        ]

        bootstrap_role_arns = [
            self.format_arn(
                service="iam",
                region="",
                resource="role",
                resource_name=(
                    f"cdk-{bootstrap_qualifier}-"
                    f"{role_type}-role-"
                    f"{self.account}-{self.region}"
                ),
                arn_format=ArnFormat.SLASH_RESOURCE_NAME,
            )
            for role_type in bootstrap_role_types
        ]

        bootstrap_policy = iam.PolicyStatement(
            sid="AssumeCDKBootstrapRoles",
            effect=iam.Effect.ALLOW,
            actions=[
                "sts:AssumeRole",
            ],
            resources=bootstrap_role_arns,
        )

        # ----------------------------------------
        # 6. Read CDK Bootstrap Version
        # ----------------------------------------

        bootstrap_parameter_arn = self.format_arn(
            service="ssm",
            resource="parameter",
            resource_name=(
                f"cdk-bootstrap/"
                f"{bootstrap_qualifier}/version"
            ),
            arn_format=ArnFormat.SLASH_RESOURCE_NAME,
        )

        bootstrap_version_policy = iam.PolicyStatement(
            sid="ReadCDKBootstrapVersion",
            effect=iam.Effect.ALLOW,
            actions=[
                "ssm:GetParameter",
                "ssm:GetParameters",
            ],
            resources=[
                bootstrap_parameter_arn,
            ],
        )

        # ----------------------------------------
        # 6b. Post-deployment smoke test
        # ----------------------------------------

        # Referenced by name (not a cross-stack
        # reference) so RunnerStack stays
        # independent of ApplicationStack.

        smoke_test_function_arn = self.format_arn(
            service="lambda",
            resource="function",
            resource_name=smoke_test_function_name,
            arn_format=ArnFormat.COLON_RESOURCE_NAME,
        )

        smoke_test_policy = iam.PolicyStatement(
            sid="InvokeSmokeTestFunction",
            effect=iam.Effect.ALLOW,
            actions=[
                "lambda:InvokeFunction",
            ],
            resources=[
                smoke_test_function_arn,
            ],
        )

        # ----------------------------------------
        # 6c. Publish evaluation scores
        # ----------------------------------------

        # PutMetricData does not support resource
        # ARNs; scope it to one namespace instead.

        eval_metrics_policy = iam.PolicyStatement(
            sid="PublishEvaluationMetrics",
            effect=iam.Effect.ALLOW,
            actions=[
                "cloudwatch:PutMetricData",
            ],
            resources=["*"],
            conditions={
                "StringEquals": {
                    "cloudwatch:namespace": eval_metrics_namespace,
                },
            },
        )

        # The eval workflow's LLM judge calls this on-demand model.
        # Same ID as the agent (amazon.nova-micro-v1:0 in ap-southeast-2).
        judge_model_arn = (
            f"arn:{self.partition}:bedrock:{self.region}"
            "::foundation-model/amazon.nova-micro-v1:0"
        )

        judge_model_policy = iam.PolicyStatement(
            sid="InvokeEvalJudgeModel",
            effect=iam.Effect.ALLOW,
            actions=[
                "bedrock:InvokeModel",
                "bedrock:InvokeModelWithResponseStream",
            ],
            resources=[judge_model_arn],
        )

        # Docker push in the build job uses this role, not the CDK
        # image-publishing role (that role only covers the asset repo).
        agent_repository_arn = self.format_arn(
            service="ecr",
            resource="repository",
            resource_name=AGENT_REPOSITORY_NAME,
            arn_format=ArnFormat.SLASH_RESOURCE_NAME,
        )

        ecr_auth_policy = iam.PolicyStatement(
            sid="AgentImageAuth",
            effect=iam.Effect.ALLOW,
            actions=[
                "ecr:GetAuthorizationToken",
            ],
            resources=["*"],
        )

        ecr_push_policy = iam.PolicyStatement(
            sid="PushAgentImage",
            effect=iam.Effect.ALLOW,
            actions=[
                "ecr:BatchCheckLayerAvailability",
                "ecr:BatchGetImage",
                "ecr:CompleteLayerUpload",
                "ecr:DescribeImages",
                "ecr:DescribeRepositories",
                "ecr:GetDownloadUrlForLayer",
                "ecr:InitiateLayerUpload",
                "ecr:PutImage",
                "ecr:UploadLayerPart",
            ],
            resources=[
                agent_repository_arn,
            ],
        )

        # Explicit policy resource so that
        # CodeBuild can depend on its creation.

        runner_policy = iam.Policy(
            self,
            "RunnerPermissions",
            statements=[
                connection_policy,
                logging_policy,
                bootstrap_policy,
                bootstrap_version_policy,
                smoke_test_policy,
                eval_metrics_policy,
                judge_model_policy,
                ecr_auth_policy,
                ecr_push_policy,
            ],
        )

        runner_policy.attach_to_role(runner_role)

        # ----------------------------------------
        # 7. CodeBuild Project
        # ----------------------------------------

        project = codebuild.CfnProject(
            self,
            "GitHubActionsRunner",

            name=project_name,

            description=(
                "ARM64 GitHub Actions runner "
                "for AgentCore CDK deployments"
            ),

            service_role=runner_role.role_arn,

            # GitHub source and project-level auth

            source=codebuild.CfnProject.SourceProperty(
                type="GITHUB",

                location=repository_url,

                auth=codebuild.CfnProject.SourceAuthProperty(
                    type="CODECONNECTIONS",
                    resource=connection_arn,
                ),

                git_clone_depth=1,
                report_build_status=False,
            ),

            # The workflow manages its own artifacts.

            artifacts=codebuild.CfnProject.ArtifactsProperty(
                type="NO_ARTIFACTS",
            ),

            # ARM64 Docker-capable build environment

            environment=(
                codebuild.CfnProject.EnvironmentProperty(
                    type="ARM_CONTAINER",

                    compute_type="BUILD_GENERAL1_SMALL",

                    image=(
                        "aws/codebuild/"
                        "amazonlinux-aarch64-standard:3.0"
                    ),

                    image_pull_credentials_type="CODEBUILD",

                    privileged_mode=True,

                    environment_variables=[
                        codebuild.CfnProject.EnvironmentVariableProperty(
                            name="CDK_DEPLOY_REGION",
                            value=self.region,
                            type="PLAINTEXT",
                        ),
                        codebuild.CfnProject.EnvironmentVariableProperty(
                            name="CDK_BOOTSTRAP_QUALIFIER",
                            value=bootstrap_qualifier,
                            type="PLAINTEXT",
                        ),
                    ],
                )
            ),

            # GitHub Actions runner webhook

            triggers=(
                codebuild.CfnProject.ProjectTriggersProperty(
                    webhook=True,

                    filter_groups=[
                        [
                            codebuild.CfnProject.WebhookFilterProperty(
                                type="EVENT",
                                pattern="WORKFLOW_JOB_QUEUED",
                            ),
                        ],
                    ],

                    build_type="BUILD",
                )
            ),

            # CloudWatch logging

            logs_config=(
                codebuild.CfnProject.LogsConfigProperty(
                    cloud_watch_logs=(
                        codebuild.CfnProject.CloudWatchLogsConfigProperty(
                            status="ENABLED",
                            group_name=log_group.log_group_name,
                        )
                    ),
                )
            ),

            timeout_in_minutes=60,

            queued_timeout_in_minutes=30,

            # Allow deploy and evaluation workflows to run at the same
            # time. With a limit of 1, CodeBuild rejects the second job's
            # webhook and GitHub never retries it, so that job stays queued.
            concurrent_build_limit=3,

            # No vpc_config:
            # use the standard managed network.

        )

        # The service role's permissions must exist
        # before CodeBuild creates its webhook.

        project.node.add_dependency(runner_policy)

        # ----------------------------------------
        # 8. Resource Tags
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

        self.project = project

        self.runner_role = runner_role

        self.project_name = project_name

        # ----------------------------------------
        # 10. CloudFormation Outputs
        # ----------------------------------------

        CfnOutput(
            self,
            "RunnerProjectName",
            value=project_name,
        )

        CfnOutput(
            self,
            "RunnerProjectArn",
            value=project.attr_arn,
        )

        CfnOutput(
            self,
            "RunnerRoleArn",
            value=runner_role.role_arn,
        )

        CfnOutput(
            self,
            "GitHubRepositoryUrl",
            value=repository_url,
        )

        CfnOutput(
            self,
            "ConnectionArn",
            value=connection_arn,
        )

        CfnOutput(
            self,
            "CloudWatchLogGroup",
            value=log_group.log_group_name,
        )
