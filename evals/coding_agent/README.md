# Coding agent evaluation

Runs the task fixtures against the deployed coding agent through
`agentcore-coding-agent-invoker`, applies the returned diff to a clean copy
of the fixture, and scores hidden pytest plus ruff.

Hidden tests live in `tasks/<id>/hidden_tests` and are not copied into the
agent image. The image only has `tasks/<id>/workspace`.

```bash
cd evals/coding_agent
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest tests -q
AWS_PROFILE=dev .venv/bin/python run_eval.py
AWS_PROFILE=dev .venv/bin/python run_eval.py --publish-cloudwatch
```

Exit code is 1 when `gates` in `config.yaml` miss. The gate is mean
`tests_pass_rate` >= 0.8. `mean_judge_score` omits tasks whose judge call
failed.

The judge uses Nova Micro (`judge.model_id`). The CodeBuild runner role
already allows that model. Claude Sonnet model access must be enabled before
the agent itself can run. See the coding-agent section of the repository README.

```bash
gh workflow run evaluate-agent.yml --ref <branch> -f agent=coding_agent -f category=all
```

`category` is ignored for this agent. GitHub only accepts `agent=coding_agent`
after this workflow file is on the default branch.
