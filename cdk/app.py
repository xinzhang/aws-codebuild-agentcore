
#!/usr/bin/env python3

import os

import aws_cdk as cdk

from stacks.agents.coding_agent.stack import (
    CodingAgentStack,
)
from stacks.agents.small_talker.application_stack import (
    ApplicationStack,
)
from stacks.shared.agent_image_repository_stack import (
    AgentImageRepositoryStack,
)
from stacks.shared.github_connection_stack import (
    GitHubConnectionStack,
)
from stacks.shared.runner_stack import (
    RunnerStack,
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
# Stack 3: ECR repository for the agent image
# ----------------------------------------

# Deploy this before pushing an image. ApplicationStack does not
# depend on it: without -c agentImageUri, it builds the image itself.

image_repository_stack = AgentImageRepositoryStack(
    app,
    "AgentImageRepositoryStack",
    env=env,
)


# ----------------------------------------
# Stack 4: small_talker application
# ----------------------------------------
#
# Construct id "ApplicationStack" is the CloudFormation stack name.
# A later agent gets its own module under cdk/stacks/agents/<name>/
# and its own construct id. Do not rename this one.

image_uri = app.node.try_get_context("agentImageUri")

application_stack = ApplicationStack(
    app,
    "ApplicationStack",

    image_uri=(
        image_uri.strip()
        if isinstance(image_uri, str) and image_uri.strip()
        else None
    ),

    env=env,
)


# ApplicationStack does not depend
# on RunnerStack, GitHubConnectionStack, or the image repository.
# CI deploys the repository, pushes a tag, then deploys this stack
# with -c agentImageUri=<uri>.


# ----------------------------------------
# Stack 5: coding_agent
# ----------------------------------------
#
# Construct id "CodingAgentStack" is this CloudFormation stack name.
# ApplicationStack stays the small_talker stack.

coding_image_uri = app.node.try_get_context("codingAgentImageUri")

coding_agent_stack = CodingAgentStack(
    app,
    "CodingAgentStack",

    image_uri=(
        coding_image_uri.strip()
        if isinstance(coding_image_uri, str) and coding_image_uri.strip()
        else None
    ),

    env=env,
)


app.synth()
