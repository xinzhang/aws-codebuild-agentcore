# Agent rules

## Repo map

- `agents/small_talker/` owns the small-talker container: Strands agent, style-guide tool, response shaping.
- `agents/coding_agent/` owns the coding-agent image, baked-in task workspaces, and its invoker (`invoker/coding_handler.py`).
- `cdk/stacks/shared/` owns `GitHubConnectionStack`, `RunnerStack`, and `AgentImageRepositoryStack`.
- `cdk/stacks/agents/small_talker/` owns `ApplicationStack`. That CloudFormation stack name stays.
- `cdk/stacks/agents/coding_agent/` owns `CodingAgentStack`.
- `evals/small_talker/` owns the dataset, metrics, and `run_eval.py`. It calls the Lambda named in `evals/small_talker/config.yaml`.
- `evals/coding_agent/` owns task fixtures, hidden tests, and `run_eval.py`.
- `lambda/` owns the small-talker invoker: validate the event, call AgentCore, return the payload. The coding-agent invoker is not in this folder.
- `.github/workflows/deploy-application.yml` builds `agents/<agent>` and deploys the app.
- `.github/workflows/deploy-infra.yml` deploys CDK stacks. First `RunnerStack` deploy is local.
- `.github/workflows/evaluate-agent.yml` runs `evals/<agent>`. Start it from this branch, not `main`.
- The invoker name is `agent.function_name` in that eval config. CDK reads it via `cdk/invoker_config.py`. Do not copy it.

## Adding a new agent

- Add `agents/<name>/` (image and tests) and `evals/<name>/` (`config.yaml`, dataset, `run_eval.py`).
- Add `cdk/stacks/agents/<name>/` and register it in `cdk/app.py` with a new construct id. Do not rename `ApplicationStack`.
- Give it a new ECR repository name. `agentcore-small-talker` stays on `AgentImageRepositoryStack`.
- Put the invoker name only in `evals/<name>/config.yaml`. `lambda/` is the small-talker invoker. A new agent's invoker stays in its own package.
- Add `<name>` to the `agent` choice on the three workflows. They already use `agents/<agent>` and `evals/<agent>`.
- Category choices and the deploy smoke test still describe small-talker. Extend them when the new agent's reply shape differs.

## Local checks

- Python 3.12.
- `ruff check agents cdk evals lambda`
- `mypy`
- `cd lambda && python -m pytest tests -q`
- `cd cdk && python -m pytest tests -q`
- `cd evals/small_talker && python -m pytest tests -q`
- `cd evals/coding_agent && python -m pytest tests -q`
- `cd agents/small_talker && python -m pytest tests -q`
- `cd agents/coding_agent && python -m pytest tests -q`
- `cdk synth` needs Docker, `CDK_DEFAULT_ACCOUNT`, and `githubOwner` in `cdk/cdk.json`.
- CDK unit tests synthesize templates without Docker.
- `ruff` and `mypy` read `pyproject.toml`.
- New and changed code must pass `ruff` and `mypy`. The deploy workflow runs them with `continue-on-error` because older code still has violations. Do not add more.

## Python

- Target 3.12. Type hints on application functions.
- `mypy` checks `agents`, `cdk`, `evals`, and `lambda`. It skips `tests/`.
- One purpose per module and function.
- Use dataclasses or Pydantic for structured data, not anonymous dicts in core logic.
- Pass boto3 clients in. Do not create them at import time.
- Validate in the Lambda handler, the agent entrypoint, and the CLI.
- Keep the code behind those boundaries free of I/O.
- Catch specific exception types.
- A boundary may catch `Exception` only to return an error response. Name it and log it.
- Use `logging`. `print` is only for the eval CLI report.
- Read config from the environment or `evals/<agent>/config.yaml`, in one place.
- No hard-coded account IDs, full ARNs, or regions.
- This project's region is `ap-southeast-2`, set once via the environment or CDK `env`.
- Tests may use the AWS example account only when a template needs an account.

## CDK

- One construct or stack per concern.
- Names that must match the eval or the agent come from `evals/<agent>/config.yaml`.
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
