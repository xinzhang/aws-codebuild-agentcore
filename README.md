
# AWS CodeBuild AgentCore

AWS AgentCore deployment using Python CDK
and CodeBuild-hosted GitHub Actions runners.

## Architecture

- AWS CDK v2 with Python
- AWS CodeConnections
- GitHub Actions
- AWS CodeBuild ARM64 Runner
- Amazon ECR
- Amazon Bedrock AgentCore Runtime
- AWS Lambda

## Environment

- AWS Region: ap-southeast-2
- AWS Profile: dev
- Python: 3.12
- Container architecture: ARM64

## Deployment

Initial bootstrap is executed locally.

Subsequent application deployments are executed
by GitHub Actions using AWS CodeBuild runners.

## Security

AWS credentials must not be committed to
this repository.
