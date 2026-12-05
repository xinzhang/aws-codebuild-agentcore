
#!/usr/bin/env python3

import os

import aws_cdk as cdk

from stacks.github_connection_stack import (
    GitHubConnectionStack,
)
from stacks.runner_stack import (
    RunnerStack,
)


app = cdk.App()


# GitHub repository (from cdk.json context; override with -c githubOwner=... -c githubRepo=...)
github_owner = app.node.try_get_context("githubOwner")
github_repo = app.node.try_get_context("githubRepo")

if not github_owner or not github_repo:
    raise ValueError(
        "Missing CDK context 'githubOwner' and/or 'githubRepo' (set them in cdk.json or pass -c)"
    )


# AWS deployment environment
env = cdk.Environment(
    account=os.environ["CDK_DEFAULT_ACCOUNT"],
    region="ap-southeast-2",
)


# Shared CI/CD infrastructure
connection_stack = GitHubConnectionStack(
    app,
    "GitHubConnectionStack",
    env=env,
)


# ----------------------------------------
# Stack 2: CodeBuild Runner
# ----------------------------------------

runner_stack = RunnerStack(
    app,
    "RunnerStack",

    connection_arn=connection_stack.connection_arn,

    github_owner=github_owner,

    github_repo=github_repo,

    bootstrap_qualifier="hnb659fds",

    env=env,
)


# Explicit deployment order
runner_stack.add_stack_dependency(connection_stack)

app.synth()
