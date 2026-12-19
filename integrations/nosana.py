"""Nosana: serve an open-weight Qwen model on decentralised GPUs (SKELETON, UNTESTED).

Plan: post a Nosana job that runs vLLM's OpenAI-compatible server with an
open-weight Qwen vision model. vLLM speaks the same chat-completions protocol
as QwenCloud, so ``calorie_range.qwen_backend.QwenBackend`` works unchanged:
point ``QWEN_BASE_URL`` at the deployment and pass the served model name.

    python -m integrations.nosana job > nosana-qwen-job.json   # job definition to post
    QWEN_BASE_URL=https://<deployment>/v1 python arena.py snack.jpg --local \
        --models Qwen/Qwen2.5-VL-7B-Instruct

Status: not deployed or tested at the event. The job-definition shape below
follows Nosana's container job format as we understood it; check it against
Nosana's current docs before posting. Credits were claimed, not spent.
"""
from __future__ import annotations

import json
import os
import sys

# An open-weight Qwen vision model small enough for one consumer GPU.
DEFAULT_MODEL = "Qwen/Qwen2.5-VL-7B-Instruct"
PORT = 8000


def job_definition(model: str = DEFAULT_MODEL, port: int = PORT) -> dict:
    """A Nosana container job running vLLM's OpenAI-compatible server for ``model``."""
    return {
        "version": "0.1",
        "type": "container",
        "meta": {"trigger": "cli", "system_requirements": {"required_vram": 24}},
        "ops": [
            {
                "type": "container/run",
                "id": "qwen-vllm",
                "args": {
                    "image": "docker.io/vllm/vllm-openai:latest",
                    "cmd": ["--model", model, "--port", str(port), "--max-model-len", "8192"],
                    "gpu": True,
                    "expose": port,
                },
            }
        ],
    }


def backend_for(deployment_url: str, model: str = DEFAULT_MODEL):
    """A Qwen backend pointed at a Nosana deployment instead of QwenCloud."""
    from calorie_range.qwen_backend import QwenBackend

    os.environ["QWEN_BASE_URL"] = deployment_url.rstrip("/") + "/v1"
    os.environ.setdefault("DASHSCOPE_API_KEY", "nosana-vllm-needs-no-key")
    return QwenBackend(model=model)


if __name__ == "__main__":
    if sys.argv[1:2] == ["job"]:
        print(json.dumps(job_definition(*(sys.argv[2:3] or [])), indent=2))
    else:
        print(__doc__)
