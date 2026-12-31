"""Kilohearts' plugins.

Every Kilohearts plugin's VST2 chunk is its payload, a zip holding its ``state.json`` or, in older
products, a flat form; its VST3 holds the same payload behind two little-endian words, ``(1, length)``.
None writes a VST3 controller half. kHs Distortion, Filter and Stereo were heard; the rest of the kHs
range carry the structural evidence of a survey of their VST3s, which labels them as needing a listen.
Disperser hung on a pushed VST2 patch, so its VST2 side is bytes only.

The ids are what saved sets and Live's plugin database store, and the two agree for every plugin both hold.
"""

from __future__ import annotations

import datetime
import functools

from abletoolz.plugins.container.controller import NO_CONTROLLER_STATE
from abletoolz.plugins.identity.ids import Vst2Id, Vst3Id
from abletoolz.plugins.state.catalog import register
from abletoolz.plugins.state.framings import VERBATIM, WordThenLength
from abletoolz.plugins.state.measured import (
    HOSTED_REFRAME,
    STRUCTURAL_REFRAME,
    UNMEASURED,
    MeasuredState,
    StateEvidence,
    StateRung,
)
from abletoolz.plugins.state.plugin_map import PluginFormat, PluginMap

_HEARD_EARLY = MeasuredState(StateRung.REFRAME, (StateEvidence.EAR,), datetime.date(2026, 8, 10))
_HEARD_LATER = MeasuredState(StateRung.REFRAME, (StateEvidence.EAR,), datetime.date(2026, 8, 15))
_SURVEYED = MeasuredState(StateRung.REFRAME, (StateEvidence.STRUCTURAL,))

# Each row: name, VST2 id, VST3 id, and what is known of both formats.
_PLUGINS: tuple[tuple[str, int, tuple[int, int, int, int], MeasuredState], ...] = (
    ("kHs 3-Band EQ", 1802727781, (-694766222, 3359932, 7521461, 10558482), _SURVEYED),
    ("kHs Bitcrush", 1802723939, (1912498557, 12601455, 4795924, 5368217), _SURVEYED),
    ("kHs Channel Mixer", 1802724205, (-1203053380, 4277667, 1950508, 1750242), _SURVEYED),
    ("kHs Chorus", 1802724200, (344807275, 1984018, 4780697, 5974798), _SURVEYED),
    ("kHs Clipper", 1801677936, (-2042449466, 3621737, 3134669, 10730883), _SURVEYED),
    ("kHs Comb Filter", 1802724198, (1543289216, 81964, 12040936, 3817390), _SURVEYED),
    ("kHs Compactor", 1802724195, (-1732840348, 10175121, 11477019, 12307647), _SURVEYED),
    ("kHs Compressor", 1802724208, (883669104, 6440993, 4006517, 12940371), _SURVEYED),
    ("kHs Convolver", 1802724207, (-522825550, 10240212, 11463663, 6446811), _SURVEYED),
    ("kHs Delay", 1802724460, (1569784016, 9061824, 12922386, 12294591), _SURVEYED),
    ("kHs Distortion", 1802724468, (-209286662, 4410480, 16003238, 13171824), _HEARD_EARLY),
    ("kHs Dual Delay", 1802724452, (15545650, 11093335, 2622330, 1530382), _SURVEYED),
    ("kHs Dynamics", 1802727284, (-797046631, 2179884, 8516472, 12254846), _SURVEYED),
    ("kHs Ensemble", 1802728814, (-281941871, 16730712, 2351001, 4140397), _SURVEYED),
    ("kHs Filter", 1802724969, (2034193867, 5261734, 12553643, 11857824), _HEARD_EARLY),
    ("kHs Flanger", 1802724972, (1800651355, 12863136, 6113730, 6862169), _SURVEYED),
    ("kHs Formant Filter", 1802729062, (1168195342, 2837374, 13980174, 12611695), _SURVEYED),
    ("kHs Frequency Shifter", 1802724979, (153373496, 11225137, 15786774, 12701300), _SURVEYED),
    ("kHs Gain", 1802725230, (-1481959855, 7488716, 14899853, 7635833), _SURVEYED),
    ("kHs Gate", 1802725236, (3851411, 3886112, 6022332, 26116), _SURVEYED),
    ("kHs Haas", 1802725473, (1962102844, 11685198, 683057, 13989269), _SURVEYED),
    ("kHs Ladder Filter", 1802726497, (-1605258123, 1786056, 4719525, 4286487), _SURVEYED),
    ("kHs Limiter", 1802726516, (-310285317, 6373674, 1840336, 15227668), _SURVEYED),
    ("kHs Nonlinear Filter", 1802724454, (351369588, 1591489, 3542236, 7953958), _SURVEYED),
    ("kHs Phase Distortion", 1802727524, (1841041440, 10766429, 4083350, 15534865), _SURVEYED),
    ("kHs Phaser", 1802727528, (951207379, 4278610, 11315647, 8701992), _SURVEYED),
    ("kHs Pitch Shifter", 1802727539, (71069735, 7292768, 16303554, 3603799), _SURVEYED),
    ("kHs Resonator", 1802728037, (-2088718863, 7422503, 11789685, 14115248), _SURVEYED),
    ("kHs Reverb", 1802728054, (1472643199, 6636054, 12535850, 3865210), _SURVEYED),
    ("kHs Reverser", 1802728050, (-340309580, 16401996, 2073598, 16384869), _SURVEYED),
    ("kHs Ring Mod", 1802728045, (-472182897, 4604537, 9784478, 13833432), _SURVEYED),
    ("kHs Shaper", 1802728306, (-1441646888, 16534903, 10808450, 8941447), _SURVEYED),
    ("kHs Stereo", 1802728308, (715028626, 1853894, 3494560, 15867113), _HEARD_LATER),
    ("kHs Tape Stop", 1802728563, (908448062, 6441371, 525339, 10573682), _SURVEYED),
    ("kHs Trance Gate", 1802728551, (-183266600, 9520690, 1991633, 9467344), _SURVEYED),
    ("kHs Transient Shaper", 1802728562, (954499243, 12207330, 135165, 15573623), _SURVEYED),
    ("Phase Plant", 1802528880, (-290184549, 3295186, 7612914, 7187282), HOSTED_REFRAME),
    ("Slice EQ", 1802528113, (-2037844764, 344985, 2401591, 3651951), HOSTED_REFRAME),
    ("Snap Heap", 1802332515, (-1266221476, 1392734, 1165888, 977805), STRUCTURAL_REFRAME),
    ("Multipass", 1802335600, (553601175, 11880032, 16087179, 15899000), STRUCTURAL_REFRAME),
    ("Faturator", 1801871732, (1204172504, 13190068, 5058914, 2938069), STRUCTURAL_REFRAME),
    ("Disperser", 1801745264, (1099841763, 3297225, 2092358, 11962096), STRUCTURAL_REFRAME),
    ("Carve EQ", 1802725221, (901671668, 9257876, 6106412, 8589108), UNMEASURED),
)


def _map(name: str, vst2_id: int, vst3_id: tuple[int, int, int, int], measured: MeasuredState) -> PluginMap:
    plan = name.lower().replace(" ", "_").replace("-", "_")
    return PluginMap(
        id=f"kilohearts.{name.lower().removeprefix('khs ').replace(' ', '-')}",
        name=name,
        version=None,
        scope="VST2 zip and VST3 header",
        vendor="Kilohearts",
        vst2=PluginFormat(Vst2Id(vst2_id), name, VERBATIM, measured, plan_name=f"{plan}_vst2"),
        vst3=PluginFormat(
            Vst3Id(vst3_id), name, WordThenLength(1), measured, NO_CONTROLLER_STATE, plan_name=f"{plan}_vst3"
        ),
    )


for _row in _PLUGINS:
    register(functools.partial(_map, *_row))
