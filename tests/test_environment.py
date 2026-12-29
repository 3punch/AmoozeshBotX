from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def test_script_loads_dotenv_before_importing_model_modules() -> None:
    root = Path(__file__).resolve().parents[1]
    script = """
import os
import dotenv

os.environ.pop("BALE_BOT_TOKEN", None)
calls = []

def fake_load(path=None):
    calls.append(path)
    os.environ["BALE_BOT_TOKEN"] = "from-dotenv"
    os.environ["MODEL_NAME"] = "dotenv-model"

dotenv.load_dotenv = fake_load
import EntekhabVahedBot as bot

assert calls
assert bot.BALE_BOT_TOKEN == "from-dotenv"
assert bot.llm.MODEL_NAME == "dotenv-model"
"""
    env = os.environ.copy()
    env.pop("BALE_BOT_TOKEN", None)
    env["PYTHONPATH"] = os.pathsep.join((str(root / "src"), str(root)))

    result = subprocess.run(  # noqa: S603 - fixed interpreter and test-only script
        [sys.executable, "-c", script],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode == 0, result.stderr
