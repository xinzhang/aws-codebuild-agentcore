
#!/usr/bin/env python3

import os

import aws_cdk as cdk

from stacks.github_connection_stack import (
    GitHubConnectionStack,
)

from stacks.runner_stack import (
    RunnerStack,
)

from stacks.application_stack import (
    ApplicationStack,
)


app = cdk.App()


# ----------------------------------------
# AWS deployment environment
# ----------------------------------------

env = cdk.Environment(
    account=os.environ["CDK_DEFAULT_ACCOUNT"],
    region="ap-southeast-2",
)


# ----------------------------------------
# Project configuration
# ----------------------------------------

github_owner = app.node.try_get_context(
    "githubOwner"
)

if not github_owner:

    raise ValueError(
        "Missing CDK context: githubOwner"
    )

github_repo = "aws-codebuild-agentcore"


# ----------------------------------------
# Stack 1: Shared GitHub authentication
# ----------------------------------------

connection_stack = GitHubConnectionStack(
    app,
    "GitHubConnectionStack",
    env=env,
)


# ----------------------------------------
# Stack 2: CI/CD execution infrastructure
# ----------------------------------------

runner_stack = RunnerStack(
    app,
    "RunnerStack",

    connection_arn=(
        connection_stack.connection_arn
    ),

    github_owner=github_owner,

    github_repo=github_repo,

    bootstrap_qualifier="hnb659fds",

    env=env,
)

runner_stack.add_stack_dependency(
    connection_stack
)


# ----------------------------------------
# Stack 3: Application infrastructure
# ----------------------------------------

application_stack = ApplicationStack(
    app,
    "ApplicationStack",
    env=env,
)


# ApplicationStack does not depend
# on RunnerStack or GitHubConnectionStack.


app.synth()
