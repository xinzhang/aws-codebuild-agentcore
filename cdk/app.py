
#!/usr/bin/env python3

import os

import aws_cdk as cdk

from stacks.github_connection_stack import (
    GitHubConnectionStack,
)


app = cdk.App()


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

app.synth()
