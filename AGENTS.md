# Agent rules

## Repo map

- `agent/` owns the small-talker container: Strands agent, style-guide tool, response shaping.
- `cdk/` owns Python CDK: `GitHubConnectionStack`, `RunnerStack`, `AgentImageRepositoryStack`, `ApplicationStack`.
- `eval/` owns the dataset, metrics, and `run_eval.py`. It calls the Lambda named in `eval/config.yaml`.
- `lambda/` owns the invoker: validate the event, call AgentCore, return the payload.
- `.github/workflows/deploy-application.yml` builds the image and deploys the app.
- `.github/workflows/deploy-infra.yml` deploys CDK stacks. First `RunnerStack` deploy is local.
- `.github/workflows/evaluate-agent.yml` runs the dataset. Start it from this branch, not `main`.
- The invoker name is `agent.function_name` in `eval/config.yaml`. CDK reads it via `cdk/invoker_config.py`. Do not copy it.

## Local checks

- Python 3.12.
- `ruff check agent cdk eval lambda`
- `mypy`
- `cd lambda && python -m pytest tests -q`
- `cd cdk && python -m pytest tests -q`
- `cd eval && python -m pytest tests -q`
- `cd agent && python -m pytest tests -q`
- `cdk synth` needs Docker, `CDK_DEFAULT_ACCOUNT`, and `githubOwner` in `cdk/cdk.json`.
- CDK unit tests synthesize templates without Docker.
- `ruff` and `mypy` read `pyproject.toml`.
- New and changed code must pass `ruff` and `mypy`. The deploy workflow runs them with `continue-on-error` because older code still has violations. Do not add more.

## Python

- Target 3.12. Type hints on application functions.
- `mypy` checks `agent`, `cdk`, `eval`, and `lambda`. It skips `tests/`.
- One purpose per module and function.
- Use dataclasses or Pydantic for structured data, not anonymous dicts in core logic.
- Pass boto3 clients in. Do not create them at import time.
- Validate in the Lambda handler, the agent entrypoint, and the CLI.
- Keep the code behind those boundaries free of I/O.
- Catch specific exception types.
- A boundary may catch `Exception` only to return an error response. Name it and log it.
- Use `logging`. `print` is only for the eval CLI report.
- Read config from the environment or `eval/config.yaml`, in one place.
- No hard-coded account IDs, full ARNs, or regions.
- This project's region is `ap-southeast-2`, set once via the environment or CDK `env`.
- Tests may use the AWS example account only when a template needs an account.

## CDK

- One construct or stack per concern.
- Names that must match the eval or the agent come from `eval/config.yaml`.
- Least-privilege IAM, scoped to resource ARNs.
- `ecr:GetAuthorizationToken` and other actions that cannot be scoped are the exception. Say why.
- Test every new resource property.
- Note service limits the CloudFormation docs omit. Evaluator `maxTokens` must be greater than 400.

## Testing

- pytest. Test behaviour, not private call order.
- Mock AWS with botocore `Stubber` or moto. Do not call AWS from unit tests.
- Every bug fix adds a regression test.

## Workflows

- Document `workflow_dispatch` inputs in the workflow file and the README.
- Do not print secrets, credentials, or account IDs.

## Commits and pull requests

- Small commits. Say what and why.
- Never commit client names, account IDs, or secrets.
- Do not add docs about a client.
