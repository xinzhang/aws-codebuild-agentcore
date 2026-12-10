from invoker_config import invoker_function_name


def test_invoker_name_comes_from_eval_config():
    """ApplicationStack, RunnerStack, and the eval all use this string."""

    assert invoker_function_name() == "agentcore-small-talker-invoker"


def test_coding_agent_invoker_name_comes_from_its_eval_config():
    assert invoker_function_name("coding_agent") == "agentcore-coding-agent-invoker"
