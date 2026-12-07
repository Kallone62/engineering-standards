"""Harbor's native Codex adapter, with only the assigned pilot setup changed.

This is imported by Harbor, not by the production runtime or installer.
Both arms call the same upstream Codex implementation. The project-local
engineering installer is used only in the treatment arm. No global vault,
owner credentials, standing policy or production deployment is touched.
"""
from harbor.agents.installed.codex import Codex

TARGET="/engineering-under-test"


class NativePilotCodex(Codex):
    async def setup(self,environment):
        await super().setup(environment)
        await self.exec_as_agent(environment,command=(
            "test ! -e /app/engineering && test ! -e /app/AGENTS.md "
            "&& test ! -e /app/.codex/hooks.json && test ! -e "+TARGET))


class EngineeringPilotCodex(Codex):
    async def setup(self,environment):
        await super().setup(environment)
        # The fixture check is the same public smoke check available to the
        # native arm. The hidden independent oracle never enters this image.
        await self.exec_as_agent(environment,command=(
            "mkdir -p /app/engineering && "
            "printf '%s' '{\"checks\":[{\"name\":\"public smoke check\","
            "\"argv\":[\"python\",\"-B\",\"public_check.py\"]}]}' > /app/engineering/checks.json && "
            "python -B "+TARGET+"/engineering-standards/install.py install /app --approve-checks && "
            "python -B "+TARGET+"/engineering-standards/install.py verify /app"))

    async def run(self,instruction,environment,context):
        await super().run(instruction,environment,context)
        # Verify that managed files/hooks and the originally approved public
        # check were not weakened during the trial. Hook execution itself
        # requires native evidence and is not inferred from this check.
        await self.exec_as_agent(environment,command=(
            "python -B "+TARGET+"/engineering-standards/install.py verify /app && "
            "test \"$(cat /app/engineering/checks.json)\" = "
            "'{\"checks\":[{\"name\":\"public smoke check\",\"argv\":[\"python\",\"-B\",\"public_check.py\"]}]}'"))
