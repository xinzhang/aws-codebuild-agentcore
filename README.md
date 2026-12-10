# AWS CodeBuild AgentCore

Small-talker is a container-based Amazon Bedrock AgentCore Runtime agent.
It tells a one-line joke or a short ice-breaker, deployed with Python CDK
and CodeBuild-hosted GitHub Actions runners.

## Layout

- `agents/small_talker/` — agent image and tests
- `agents/coding_agent/` — coding-agent image, invoker, and tests
- `evals/small_talker/` — dataset, judge, and `run_eval.py`
- `evals/coding_agent/` — task fixtures, hidden tests, and `run_eval.py`
- `lambda/` — small-talker invoker
- `cdk/stacks/shared/` — `GitHubConnectionStack`, `RunnerStack`, `AgentImageRepositoryStack`
- `cdk/stacks/agents/small_talker/` — `ApplicationStack` (this CloudFormation stack name stays)
- `cdk/stacks/agents/coding_agent/` — `CodingAgentStack`
- Workflows take an `agent` input (default `small_talker`) and use `agents/<agent>` and `evals/<agent>`

## What small-talker does

The caller sends a `prompt` and a `category`.

Joke categories (`kind` is `joke`, one line): `pun`, `dad`, `tech`, `wordplay`, `absurd`.

Ice-breaker categories (`kind` is `ice-breaker`, one or two lines): `meeting-opener`, `team-standup`, `networking`, `first-day`.

Anything else is rejected. The Lambda returns `400 InvalidCategory`. A direct
runtime call returns a JSON error that names the valid categories.

A successful body looks like:

```json
{
  "status": "success",
  "agent": "small-talker",
  "category": "pun",
  "kind": "joke",
  "text": "I used to be a banker, but I lost interest."
}
```

The agent is a [Strands](https://strandsagents.com/) agent. Before it writes,
it calls a `category_style_guide` tool so the trace contains a tool span.
Strands writes OpenTelemetry spans on the provider that
`opentelemetry-instrument` registers. The process does not create a second
tracer provider.

## Architecture

- AWS CDK v2 with Python
- AWS CodeConnections
- GitHub Actions
- AWS CodeBuild ARM64 Runner
- Amazon ECR
- Amazon Bedrock AgentCore Runtime (`small_talker`)
- AWS Lambda (`agentcore-small-talker-invoker`)
- Amazon Bedrock (Nova Micro) for the agent and the eval judge

Runtime names cannot contain hyphens, so the runtime is `small_talker`.
The OpenTelemetry service name is `small-talker`.

## Environment

- AWS Region: ap-southeast-2
- AWS Profile: dev
- Python: 3.12
- Container architecture: ARM64
- Deployment environment label: `dev`

## Model

The agent and both judges call Amazon Nova Micro on demand:

`amazon.nova-micro-v1:0`

That is the foundation model ID, not a geo inference profile. The
[Nova Micro model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-micro.html)
lists Sydney as an in-region endpoint and only publishes `us.` and `eu.`
geo profiles. Prompt optimization and batch-inference support also list
`amazon.nova-micro-v1:0` as a single-region model in `ap-southeast-2`.
It is the cheapest Nova text model and it supports the Converse API, including tool use.

Override the agent model with the runtime environment variable
`BEDROCK_MODEL_ID`. The execution role only allows this model ID. Change
the IAM statements in `cdk/stacks/agents/small_talker/application_stack.py` and
`cdk/stacks/shared/runner_stack.py` if you point the variable at a different model.
The offline judge model is `judge.model_id` in `evals/small_talker/config.yaml`.

**Bedrock model access for Amazon Nova Micro must be enabled** in
`ap-southeast-2` before deploy or evaluation. In the Bedrock console, open
Model access and enable Nova Micro. Without it, invoke calls fail with an
access error.

## Observability

AgentCore exports traces. The runtime environment sets:

- `OTEL_SERVICE_NAME=small-talker`
- `OTEL_RESOURCE_ATTRIBUTES=deployment.environment.name=dev`
- `AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT=true` (keep prompt, response, and tool text on spans)
- `UNIFIED_TRACES_DESTINATION_ENABLED=true` (spans go to this runtime's log group)

It does not set `AGENT_OBSERVABILITY_ENABLED`, `OTEL_TRACES_EXPORTER`, or an
OTLP endpoint. AgentCore injects those.

### Enable Transaction Search

Once per account and region, then wait about 10 minutes. Traces sent before
this are not searchable.

```bash
aws xray update-trace-segment-destination \
  --destination CloudWatchLogs \
  --region ap-southeast-2
```

### Where to look in CloudWatch Omni

Open the Omni space for this account and region.

- **Agent overview**: service `small-talker`, environment `dev`.
- **Agent traces**: one trace per invocation. A healthy trace has the agent
  span, a model span, and a `category_style_guide` tool span, with the prompt
  and the line filled in.
- **Evaluations**: the online config `small_talker_online` scores sampled
  traces from 1 to 5. See below.

## Online evaluation

The application stack creates both of these, which CloudFormation supports:

- Evaluator `small_talker_funniness` (trace level, LLM-as-a-judge, Nova Micro, scale 1–5).
- Online evaluation `small_talker_online`, enabled, 100% sampling, service name `small-talker`, log group prefix `/aws/bedrock-agentcore/runtimes/`.

The instruction uses `{context}` and `{assistant_turn}`. Jokes are scored for
funniness. Ice-breakers are scored for how engaging and appropriate they are.
Scores show on the trace and in the Omni evaluation views after Transaction
Search is on and you have invoked the agent.

To change the wording later without CloudFormation, open CloudWatch Omni or
the Bedrock AgentCore console, Evaluations, and edit a copy of the custom
evaluator. A running online evaluation locks the evaluator it uses.

## Deploy

Do this in order.

1. Enable Nova Micro model access in `ap-southeast-2` (see Model above).
2. Enable Transaction Search and wait about 10 minutes (command above).
3. Deploy the CodeBuild runner once from a machine that is not that runner.
   The infra workflow runs on the project `RunnerStack` creates, so it
   cannot create that project the first time. From a checkout of this
   repo, with the CDK bootstrap already in `ap-southeast-2`:

   ```bash
   cd cdk
   cdk deploy GitHubConnectionStack
   cdk deploy RunnerStack
   ```

   Finish the GitHub connection in the AWS console when the first connection
   stack deploy prints a pending connection. Later updates of `RunnerStack`,
   `GitHubConnectionStack`, or `ApplicationStack` can use **Deploy CDK
   infrastructure** (`.github/workflows/deploy-infra.yml`) after that file
   is on `main`. The runner role does not deploy as itself. `cdk deploy`
   assumes the bootstrap roles `cdk-hnb659fds-deploy-role`,
   `file-publishing`, `image-publishing`, and `lookup`. CloudFormation's
   bootstrap execution role applies the change, including an update of the
   runner role. The role trust stays `codebuild.amazonaws.com`, and the
   `sts:AssumeRole` permission on those bootstrap roles stays in the stack,
   so the next run can still start. Do not remove either of those.

   ```bash
   gh workflow run deploy-infra.yml --repo xinzhang/aws-codebuild-agentcore --ref main -f agent=small_talker -f stack=RunnerStack -f dry_run=false
   ```

   `stack` is `RunnerStack` (the default), `GitHubConnectionStack`,
   `ApplicationStack`, or `all`. `all` also deploys
   `AgentImageRepositoryStack`. `dry_run=true` prints `cdk diff` and does
   not deploy. `ApplicationStack` with an empty `agent_image_uri` makes CDK
   build the ARM64 image. Prefer **Deploy AgentCore Application** for a
   normal application release.

   After the runner exists, application deploys are two jobs:

   1. **Build and push agent image.** Deploy `AgentImageRepositoryStack`
      (creates the ECR repository on the first run), `docker build` the
      `agents/<agent>/` image for `linux/arm64` on the ARM64 runner, tag it with the
      git SHA, and push it.
   2. **Deploy AgentCore and Lambda.** `cdk deploy ApplicationStack` with
      `-c agentImageUri=<uri>`. CDK uses that image and does not build one.
      The job then smoke-tests one category.

   A push to `main` that touches `agents/small_talker/`, `lambda/`, `cdk/`, or this
   workflow starts both jobs for `small_talker`. You can also run **Deploy AgentCore Application**
   by hand from any branch:

   ```bash
   gh workflow run deploy-application.yml --ref <branch> -f agent=small_talker -f smoke_category=tech
   ```

   Local `cdk deploy ApplicationStack` with no `agentImageUri` still builds
   the ARM64 image itself.

4. Invoke a few categories (below).
5. In Omni, open Agent overview and Agent traces for service `small-talker`
   and environment `dev`.

A manual deploy from a branch updates the shared dev stack.

The offline dataset lives in `evals/small_talker/` and runs from **Evaluate AgentCore Agent**.
See `evals/small_talker/README.md`. The judge's pass bar is `judge.pass_threshold` in
`evals/small_talker/config.yaml` (default 3).

```bash
gh workflow run evaluate-agent.yml --ref <branch> -f agent=small_talker -f category=all
```

### Invoke

```bash
aws lambda invoke \
  --function-name agentcore-small-talker-invoker \
  --region ap-southeast-2 \
  --cli-binary-format raw-in-base64-out \
  --payload '{"prompt":"a coffee machine","category":"pun"}' \
  /tmp/pun.json

aws lambda invoke \
  --function-name agentcore-small-talker-invoker \
  --region ap-southeast-2 \
  --cli-binary-format raw-in-base64-out \
  --payload '{"prompt":"a design review","category":"meeting-opener"}' \
  /tmp/meeting.json

aws lambda invoke \
  --function-name agentcore-small-talker-invoker \
  --region ap-southeast-2 \
  --cli-binary-format raw-in-base64-out \
  --payload '{"prompt":"hello","category":"limerick"}' \
  /tmp/bad.json
```

The first two should be `statusCode` 200 with `kind` `joke` and `ice-breaker`.
The third should be `400` and `errorType` `InvalidCategory`.

## Coding agent

`coding_agent` is a second AgentCore runtime. It runs Claude Code headless against a small Python workspace and returns the git diff. There is no Anthropic API key. Claude Code calls Amazon Bedrock with the runtime role.

```mermaid
flowchart LR
  eval[Eval harness] --> lambda[Invoker Lambda]
  lambda --> runtime[AgentCore runtime]
  runtime --> claude[Claude Code CLI]
  claude --> bedrock[Bedrock Claude]
  eval --> pytest[Hidden pytest and ruff]
  eval --> judge[Nova Micro judge]
```

The image bakes each task's starting files under `/opt/tasks/<id>/workspace`. Hidden tests stay in `evals/coding_agent/tasks/<id>/hidden_tests` and are not copied into the image. A caller can also pass `snapshot_s3_uri` (`s3://bucket/key.zip`) instead of `task_id`. That S3 read is off until you deploy with `-c codingAgentSnapshotBucket=<name>`.

### Model

Default `ANTHROPIC_MODEL`:

`au.anthropic.claude-sonnet-4-6`

That is the Australia geo inference profile for Claude Sonnet 4.6. From `ap-southeast-2` it can run in Sydney or Melbourne. This model has no in-region foundation-model endpoint. The model card is [Claude Sonnet 4.6](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-4-6.html).

Override it at deploy time:

```bash
cdk deploy CodingAgentStack -c codingAgentModelId=au.anthropic.claude-sonnet-4-6
```

A profile that does not start with `au.` also needs `-c codingAgentModelRegions=region-a,region-b`, because the execution role only allows the destination foundation models you list. The `au.` default allows `ap-southeast-2` and `ap-southeast-4`.

**Model access must be enabled** before the first invoke. In the Bedrock console, open the model catalog, select Claude Sonnet 4.6, and submit the Anthropic use case form. Access is granted when the form is submitted. The model is billed through AWS Marketplace. The runtime role may call `aws-marketplace:Subscribe` only when Bedrock is the caller.

Do not point `ANTHROPIC_MODEL` at an Opus alias. The role cannot invoke it, and an unpinned Claude Code session is billed at the Opus rate. The stack sets `ANTHROPIC_MODEL` and `ANTHROPIC_DEFAULT_SONNET_MODEL` to the same profile. The id is not suffixed with `[1m]`, so the call stays on the standard context window.

### Deploy

`CodingAgentStack` creates the ECR repository `agentcore-coding-agent`, the runtime, and `agentcore-coding-agent-invoker`. It does not change `ApplicationStack`, `RunnerStack`, or `AgentImageRepositoryStack`. It does attach an extra policy to the existing runner role so that role can push this image and invoke this function.

There is no AgentCore online evaluation for this agent. Code-based evaluators exist, but a running online config would score traces continuously, and the hidden pytest suite is not on the trace. The CI harness is the gate.

After this workflow file is on `main`:

```bash
gh workflow run deploy-infra.yml --repo xinzhang/aws-codebuild-agentcore --ref main \
  -f agent=coding_agent -f stack=CodingAgentStack -f dry_run=true

gh workflow run deploy-infra.yml --repo xinzhang/aws-codebuild-agentcore --ref main \
  -f agent=coding_agent -f stack=CodingAgentStack -f dry_run=false

gh workflow run deploy-application.yml --repo xinzhang/aws-codebuild-agentcore --ref main \
  -f agent=coding_agent

gh workflow run evaluate-agent.yml --repo xinzhang/aws-codebuild-agentcore --ref main \
  -f agent=coding_agent -f category=all
```

The first infra deploy builds the ARM64 image inside CDK if `agent_image_uri` is empty. Later application deploys push `agentcore-coding-agent:<git sha>` and update the runtime. Deploy the stack once before `deploy-application`, or the push has no repository.

A push to `main` that only touches `agents/coding_agent/` or `evals/coding_agent/` deploys `coding_agent`. A push that also touches `agents/small_talker/`, `lambda/`, or shared `cdk/` deploys small-talker as well.

### Eval

`evals/coding_agent/run_eval.py` invokes the Lambda once per task, applies the returned diff to a clean copy of the fixture, and runs the hidden pytest file plus ruff. The gate in `config.yaml` is mean `tests_pass_rate` >= 0.8. It also records lint errors, diff size, and duration. A Nova Micro judge scores each diff from 1 to 5 for correctness, minimality, and readability. A failed judge call is left out of the mean and does not fail the run. The runner role can already call Nova Micro, so the judge does not need a new IAM change.

```bash
cd evals/coding_agent
python -m pytest tests -q
python run_eval.py --publish-cloudwatch
```

### Cost

Each task is a multi-turn Claude Code session (at most 20 turns, 10 minutes) on Sonnet 4.6, which costs much more than the Nova Micro small-talker. One eval is about ten of those sessions plus ten short Nova Micro judge calls. Nothing scores traces while the agent is idle, because there is no online evaluation.

## Security

AWS credentials must not be committed to this repository.
