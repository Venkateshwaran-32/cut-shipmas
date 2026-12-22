"""Backend factories for the eval harness: the laptop model and OpenAI.

Use with:  python -m eval.run --backend eval.local_factory:Local ...
The harness passes model, effort and max_tokens; effort is not used by these backends.
"""
from calorie_range.openai_backend import OpenAIBackend


def Local(model, effort=None, max_tokens=None):
    """A model served on this laptop by LM Studio. Output is capped to fit a 4096-token context."""
    return OpenAIBackend(model=model, base_url="http://localhost:1234/v1", max_tokens=1500, local=True)


def OpenAI(model, effort=None, max_tokens=None):
    """An OpenAI model, using OPENAI_API_KEY."""
    return OpenAIBackend(model=model, max_tokens=4000)
