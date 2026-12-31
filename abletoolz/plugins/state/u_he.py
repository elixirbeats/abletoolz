"""u-he Podolski, Diva and Satin: a VST2 patch is u-he's preset text, and the VST3 holds it after a byte count.

The VST3 also saves that text as its controller half. Each VST3 loads its VST2 patches with every sound
setting kept. Each VST3 class id ends in the VST2 UniqueId.
"""

from __future__ import annotations

import datetime
import functools

from abletoolz.plugins.container.controller import SameAsProcessor
from abletoolz.plugins.identity.ids import Vst2Id, Vst3Id
from abletoolz.plugins.state.catalog import register
from abletoolz.plugins.state.framings import LENGTH_PREFIXED, VERBATIM
from abletoolz.plugins.state.measured import HOSTED_REFRAME, MeasuredState, StateEvidence, StateRung
from abletoolz.plugins.state.plugin_map import Layout, PluginFormat, PluginMap

# Each row: name, the VST2's name, its UniqueId, version, what is known, and how far into the patch its
# "#AM=" marker is looked for. Diva's metadata comment can push the marker past the first 256 bytes.
_PLUGINS: tuple[tuple[str, str, int, str | None, MeasuredState, int | None], ...] = (
    (
        "Podolski",
        "Podolski",
        1349477487,
        "1",
        MeasuredState(StateRung.REFRAME, (StateEvidence.HOSTED,), datetime.date(2026, 11, 2)),
        256,
    ),
    ("Diva", "Diva(x64)", 1147754081, None, HOSTED_REFRAME, None),
    ("Satin", "Satin(x64)", 1969771348, None, HOSTED_REFRAME, None),
)


def _u_he(
    name: str, vst2_name: str, vst2_id: int, version: str | None, measured: MeasuredState, head: int | None
) -> PluginMap:
    marker = f"\n#AM={name}\n".encode()
    plan = name.lower()
    return PluginMap(
        id=f"u-he.{plan}",
        name=name,
        version=version,
        scope="u-he preset text; VST2 patches read back by the VST3 build",
        vendor="u-he",
        vst2=PluginFormat(Vst2Id(vst2_id), vst2_name, VERBATIM, measured, plan_name=f"{plan}_vst2"),
        vst3=PluginFormat(
            Vst3Id((-744662167, -693157126, 305419896, vst2_id)),
            name,
            LENGTH_PREFIXED,
            measured,
            SameAsProcessor(LENGTH_PREFIXED.lower),
            plan_name=f"{plan}_vst3",
        ),
        layouts=(Layout("u-he preset text", lambda patch: marker in patch[:head]),),
    )


for _row in _PLUGINS:
    register(functools.partial(_u_he, *_row))
