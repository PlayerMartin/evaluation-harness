from pathlib import Path

import pytest
from fake_benchmark import FakeBenchmark, LockedFakeBenchmark


@pytest.fixture
def benchmarks():
    return {b.name: b for b in [FakeBenchmark, LockedFakeBenchmark]}


@pytest.fixture
def profile_dir(tmp_path: Path) -> Path:
    ext_dir = tmp_path / "extensions"
    (ext_dir / "multi").mkdir(parents=True)
    (ext_dir / "plan-first").mkdir()
    (ext_dir / "plan-first" / "plan-first.ts").write_text("export default function () {}\n")
    (ext_dir / "multi" / "index.ts").write_text("export default function () {}\n")
    (tmp_path / "profile.yaml").write_text(
        """
name: test-profile
model: anthropic/claude-sonnet-5-5
api_key_env: TEST_API_KEY
pi_version: 0.85.1
thinking: medium
max_turns: 50
extensions:
  - ./extensions/plan-first/
  - ./extensions/multi/
  - source: ./extensions/plan-first
    name: budget
    env: { BUDGET_USD: "2.00" }
""",
        encoding="utf-8",
    )
    return tmp_path
