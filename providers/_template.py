"""Copy to add a provider. Fill NAME, NEEDS_KEY, DEFAULT_MODEL and run()."""
NAME = "my_provider"
NEEDS_KEY = True
DEFAULT_MODEL = "whatever"


def run(prompt, *, model="", api_key="", system_prompt="", timeout=30.0, config=None):
    raise NotImplementedError
