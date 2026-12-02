"""Live: the OpenAI Agents SDK provider against real Lizard Sandboxes.

Skipped unless LIZARD_API_KEY and LIZARD_PROJECT are set. Needs no OpenAI key:
the agent runs on the SDK's ScriptedModel. Each test starts one Small sandbox
at a time and checks that it is deleted afterwards.
"""
import asyncio
import io
import os
import tarfile

import pytest

pytest.importorskip("agents.sandbox")

if not (os.environ.get("LIZARD_API_KEY") and os.environ.get("LIZARD_PROJECT")):
    pytest.skip("LIZARD_API_KEY and LIZARD_PROJECT are not set", allow_module_level=True)

from agents import RunConfig, Runner  # noqa: E402
from agents.sandbox import Manifest, SandboxAgent, SandboxRunConfig  # noqa: E402
from agents.sandbox.capabilities import Shell  # noqa: E402
from agents.testing import ScriptedModel, assistant_message, function_call  # noqa: E402

from lizard import NotFoundError, Sandbox  # noqa: E402
from lizard.openai_agents import LizardSandboxClient, LizardSandboxClientOptions  # noqa: E402

OPTIONS = LizardSandboxClientOptions(template="base", size="small", timeout=600)
ROOT = "/tmp/openai-agents-live"


class RecordingClient(LizardSandboxClient):
    """Remembers every sandbox it starts, so the test can check each one is gone."""

    def __init__(self):
        super().__init__()
        self.sandbox_ids: list[str] = []

    def _create_sandbox(self, **kw):
        sandbox = super()._create_sandbox(**kw)
        self.sandbox_ids.append(sandbox.sandbox_id)
        return sandbox


def assert_deleted(sandbox_ids):
    assert sandbox_ids
    for sandbox_id in sandbox_ids:
        with pytest.raises(NotFoundError):
            Sandbox.connect(sandbox_id)


def test_sandbox_agent_writes_a_file_and_runs_a_command():
    client = RecordingClient()
    model = ScriptedModel([
        [function_call(
            "exec_command",
            {"cmd": "printf 'hello from lizard\\n' > hello.txt && cat hello.txt && pwd && uname -s"},
            call_id="write-and-run",
        )],
        [assistant_message("Done.")],
    ])
    agent = SandboxAgent(
        name="Lizard live test",
        model=model,
        capabilities=[Shell()],
        default_manifest=Manifest(root=ROOT),
    )
    try:
        result = asyncio.run(Runner.run(agent, "Write the file and run the command.", run_config=RunConfig(
            tracing_disabled=True,
            sandbox=SandboxRunConfig(client=client, options=OPTIONS),
        )))
    finally:
        for sandbox_id in client.sandbox_ids:
            try:
                Sandbox.connect(sandbox_id).kill()
            except NotFoundError:
                pass

    model.assert_complete()
    outputs = [str(i.output) for i in result.new_items if i.type == "tool_call_output_item"]
    print("\n".join(outputs))
    assert any("hello from lizard" in o and ROOT in o and "Linux" in o for o in outputs), outputs
    assert_deleted(client.sandbox_ids)


def test_files_and_workspace_tar_round_trip():
    client = RecordingClient()
    # Over the 15 MiB single-read limit, so reads and the archive move in slices.
    blob = os.urandom(20 * 1024 * 1024)

    async def go():
        first = await client.create(manifest=Manifest(root=ROOT), options=OPTIONS)
        async with first:
            await first.write("data/blob.bin", io.BytesIO(blob))
            await first.write("notes.txt", io.BytesIO(b"keep me\n"))
            first._inner.register_persist_workspace_skip_path("cache")
            await first.write("cache/skip.txt", io.BytesIO(b"skip\n"))
            listed = await first.exec("ls -R . && sha256sum data/blob.bin")
            archive = (await first.persist_workspace()).read()
        await client.delete(first)

        second = await client.create(manifest=Manifest(root=ROOT), options=OPTIONS)
        async with second:
            await second.hydrate_workspace(io.BytesIO(archive))
            back = (await second.read("data/blob.bin")).read()
            notes = (await second.exec("cat notes.txt; test -e cache/skip.txt; echo cache=$?")).stdout
        await client.delete(second)
        return listed, archive, back, notes

    try:
        listed, archive, back, notes = asyncio.run(go())
    finally:
        for sandbox_id in client.sandbox_ids:
            try:
                Sandbox.connect(sandbox_id).kill()
            except NotFoundError:
                pass

    assert listed.ok()
    names = set(tarfile.open(fileobj=io.BytesIO(archive)).getnames())
    assert {"./data/blob.bin", "./notes.txt"} <= names
    assert not any(n.startswith("./cache") for n in names)
    assert back == blob
    assert notes == b"keep me\ncache=1\n"
    assert_deleted(client.sandbox_ids)


def test_saved_state_resumes_the_same_sandbox():
    client = RecordingClient()

    async def go():
        first = await client.create(manifest=Manifest(root=ROOT), options=OPTIONS)
        await first.start()
        await first.write("state.txt", io.BytesIO(b"still here\n"))
        payload = client.serialize_session_state(first._inner.state)

        # A new process: a fresh client, and the state parsed back from JSON.
        other = LizardSandboxClient()
        resumed = await other.resume(other.deserialize_session_state(payload))
        async with resumed:
            same = resumed._inner.state.sandbox_id == first._inner.state.sandbox_id
            text = (await resumed.read("state.txt")).read()
        await other.delete(resumed)
        return payload, same, text

    try:
        payload, same, text = asyncio.run(go())
    finally:
        for sandbox_id in client.sandbox_ids:
            try:
                Sandbox.connect(sandbox_id).kill()
            except NotFoundError:
                pass

    assert os.environ["LIZARD_API_KEY"] not in str(payload)
    assert same and text == b"still here\n"
    assert_deleted(client.sandbox_ids)
