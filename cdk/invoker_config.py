"""Invoker Lambda name shared by CDK and the eval.

evals/<agent>/config.yaml is the only place the name is written.
ApplicationStack, RunnerStack, and the deploy workflow read it from there.
"""

from pathlib import Path


def invoker_function_name(agent: str = "small_talker") -> str:
    config = Path(__file__).resolve().parents[1] / "evals" / agent / "config.yaml"
    name = _function_name(config.read_text(encoding="utf-8"))
    if not name:
        raise ValueError(f"{config} is missing agent.function_name")
    return name


def _function_name(text: str) -> str:
    in_agent = False
    for line in text.splitlines():
        if line.startswith("agent:"):
            in_agent = True
            continue
        if in_agent and line and not line.startswith(" "):
            break
        stripped = line.strip()
        if in_agent and stripped.startswith("function_name:"):
            return stripped.split(":", 1)[1].strip().strip("'\"")
    return ""
