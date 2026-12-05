
#!/usr/bin/env python3

import os

import aws_cdk as cdk

from stacks.validation_stack import ValidationStack


app = cdk.App()


# AWS deployment environment
account = os.environ["CDK_DEFAULT_ACCOUNT"]
region = "ap-southeast-2"


env = cdk.Environment(
    account=account,
    region=region,
)


# Temporary validation stack
ValidationStack(
    app,
    "ValidationStack",
    env=env,
)


app.synth()
