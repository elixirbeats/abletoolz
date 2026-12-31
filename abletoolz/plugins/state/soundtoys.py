"""Soundtoys' plugins.

The VST2 chunk is the plugin's text patch, and the VST3 saves the same text inside a one-program ``VstW``
bank. A plugin only seen as VST2, or not seen at all, doesn't swap into VST3.
"""

from __future__ import annotations

import dataclasses
import functools

from abletoolz.plugins.container.controller import NO_CONTROLLER_STATE
from abletoolz.plugins.identity.ids import Vst2Id, Vst3Id
from abletoolz.plugins.state.catalog import register
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.framings import VERBATIM, Unseen, vstw_chunk, vstw_wrap
from abletoolz.plugins.state.measured import IDENTITY_ONLY, STRUCTURAL_REFRAME, STRUCTURAL_VERBATIM, UNMEASURED
from abletoolz.plugins.state.plugin_map import PluginFormat, PluginMap


@dataclasses.dataclass(frozen=True, slots=True)
class SoundtoysVstw:
    """A Soundtoys VST3: the VST2 text as the chunk of a one-program ``VstW`` bank, fxVersion 1, bank version 2."""

    fx_id: int

    def lift(self, state: bytes) -> bytes:
        chunk = vstw_chunk(state)
        if chunk is None:
            raise StateTransformError("A Soundtoys VST3 state is a VstW bank, and this one is not")
        return chunk

    def lower(self, patch: bytes) -> bytes:
        return vstw_wrap(patch, self.fx_id, 1, program_count=1)


# Each row: the VST3's name, the VST2's name, its UniqueId, the VST3 class id, and
# whether the sets hold the VST3's state ("vst3"), only the VST2's ("vst2") or neither.
_PLUGINS: tuple[tuple[str, str, int, tuple[int, int, int, int], str], ...] = (
    ("Crystallizer", "Crystallizer", 1400128338, (1448301651, 1950569059, 1920562036, 1634495593), "vst3"),
    ("Decapitator", "Decapitator", 1400128611, (1448301651, 1950638948, 1701011824, 1769234804), "vst3"),
    ("Devil-Loc", "DevilLoc", 1146506272, (1448301636, 1447829604, 1702259052, 1819239168), ""),
    ("Devil-Loc Deluxe", "DevilLocDeluxe", 1145848864, (1448301636, 1279533156, 1702259052, 1819239268), "vst2"),
    ("EchoBoy", "EchoBoy", 1400128834, (1448301651, 1950696037, 1667788642, 1870200832), "vst2"),
    ("EchoBoy Jr", "EchoBoyJr", 1400128857, (1448301651, 1950701925, 1667788642, 1870228082), "vst3"),
    ("EffectRack", "EffectRack", 1400129144, (1448301651, 1950775397, 1717986659, 1953653091), "vst2"),
    ("FilterFreak1", "FilterFreak1", 1400129073, (1448301651, 1950757222, 1768715365, 1919316581), "vst3"),
    ("FilterFreak2", "FilterFreak2", 1400129074, (1448301651, 1950757478, 1768715365, 1919316581), "vst3"),
    ("Little AlterBoy", "LittleAlterBoy", 1400130657, (1448301651, 1951162732, 1769239660, 1700883572), ""),
    ("Little MicroShift", "LittleMicroShift", 1400130669, (1448301651, 1951165804, 1769239660, 1701669219), ""),
    ("Little Plate", "LittlePlate", 1280330808, (1448301644, 1347172460, 1769239660, 1701866593), "vst3"),
    ("Little PrimalTap", "LittlePrimalTap", 1400130672, (1448301651, 1951166572, 1769239660, 1701868137), "vst2"),
    ("Little Radiator", "LittleRadiator", 1400130674, (1448301651, 1951167084, 1769239660, 1701994852), "vst2"),
    ("MicroShift", "MicroShift", 1400130931, (1448301651, 1951232877, 1768125039, 1936222566), "vst3"),
    ("PanMan", "PanMan", 1400131694, (1448301651, 1951428208, 1634626913, 1845493760), ""),
    ("PhaseMistress", "PhaseMistress", 1400131661, (1448301651, 1951419760, 1751216997, 1835627380), "vst3"),
    ("PrimalTap", "PrimalTap", 1400131700, (1448301651, 1951429744, 1919511905, 1819566448), "vst2"),
    ("Radiator", "Radiator", 1400132196, (1448301651, 1951556722, 1633970529, 1953460736), "vst2"),
    ("Sie-Q", "SieQ", 1400132465, (1448301651, 1951625587, 1768255744, 0), "vst2"),
    ("Tremolator", "Tremolator", 1400132717, (1448301651, 1951690100, 1919249775, 1818326127), "vst3"),
)

_SCOPES = {
    "vst3": "VST2 text and VST3 VstW bank, read off saved states of builds 4.1.8 to 5.4.1",
    "vst2": "VST2 text read off saved states; no VST3 state measured",
    "": IDENTITY_ONLY,
}


def _soundtoys(name: str, vst2_name: str, vst2_id: int, vst3_id: tuple[int, int, int, int], seen: str) -> PluginMap:
    slug = name.lower().replace(" ", "-")
    plan = "soundtoys_" + slug.replace("-", "_")
    measured = seen == "vst3"
    return PluginMap(
        id=f"soundtoys.{slug}",
        name=name,
        version=None,
        scope=_SCOPES[seen],
        vendor="Soundtoys",
        vst2=PluginFormat(
            Vst2Id(vst2_id),
            vst2_name,
            VERBATIM,
            STRUCTURAL_VERBATIM if measured else UNMEASURED,
            plan_name=f"{plan}_vst2",
        ),
        vst3=PluginFormat(
            Vst3Id(vst3_id),
            name,
            SoundtoysVstw(vst2_id) if measured else Unseen(name),
            STRUCTURAL_REFRAME if measured else UNMEASURED,
            NO_CONTROLLER_STATE,
            plan_name=f"{plan}_vst3",
        ),
    )


for _row in _PLUGINS:
    register(functools.partial(_soundtoys, *_row))
