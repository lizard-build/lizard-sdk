"""Lizard Sandboxes as a sandbox provider for the OpenAI Agents SDK.

Install with ``pip install "lizard-sdk[openai-agents]"`` and pass the client to
``SandboxRunConfig``::

    from agents import RunConfig
    from agents.sandbox import SandboxRunConfig
    from lizard.openai_agents import LizardSandboxClient, LizardSandboxClientOptions

    run_config = RunConfig(
        sandbox=SandboxRunConfig(
            client=LizardSandboxClient(),
            options=LizardSandboxClientOptions(template="base", size="small"),
        ),
    )

Importing this module registers the ``lizard`` options and session state types
with the Agents SDK, so import it in every process that resumes a saved run.
The core ``lizard`` package never imports ``agents``.
"""

try:
    import agents.sandbox  # noqa: F401
except ImportError as e:  # pragma: no cover - depends on the environment
    raise ImportError(
        "lizard.openai_agents needs the OpenAI Agents SDK. "
        'Install it with: pip install "lizard-sdk[openai-agents]"'
    ) from e

from .sandbox import (
    LizardSandboxClient,
    LizardSandboxClientOptions,
    LizardSandboxSession,
    LizardSandboxSessionState,
)

__all__ = [
    "LizardSandboxClient",
    "LizardSandboxClientOptions",
    "LizardSandboxSession",
    "LizardSandboxSessionState",
]
