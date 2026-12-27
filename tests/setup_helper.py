"""A run setup with the given extensions."""

from pathlib import Path

from evalharness.run_setup import Agent, Endpoint, Model, Setup


def make_setup(extensions: list[Path], features: dict[str, bool] | None = None) -> Setup:
    return Setup(
        name="t",
        dataset="deepswe",
        split="dev",
        repetitions=1,
        concurrency=1,
        endpoint=Endpoint(base_url="https://llm.example/v1", api="openai-completions", api_key_env="E_KEY"),
        model=Model(id="glm-5.3-flash", context_window=1000000, max_tokens=64000, thinking="high"),
        agent=Agent(extensions=tuple(extensions), features=features or {}),
    )
