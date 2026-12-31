"""Toontrack's Superior Drummer 3.

The VST2 chunk is Superior Drummer's own text. The VST3 is a JUCE build that wraps the same text with JUCE's
trailer in a ``VstW`` bank, and it loads older VST2 patches, updating them to its own format. VST2 and VST3
automation don't line up by name or number.
"""

from __future__ import annotations

from abletoolz.plugins.container.controller import NO_CONTROLLER_STATE
from abletoolz.plugins.identity.ids import Vst2Id, Vst3Id
from abletoolz.plugins.state.catalog import register
from abletoolz.plugins.state.framings import VERBATIM, JuceVstw
from abletoolz.plugins.state.measured import HOSTED_REFRAME, HOSTED_VERBATIM
from abletoolz.plugins.state.plugin_map import Layout, PluginFormat, PluginMap


@register
def superior_drummer_3() -> PluginMap:
    return PluginMap(
        id="toontrack.superior-drummer-3",
        name="Superior Drummer 3",
        version="3",
        scope="3.4.1 VST3 reads 3.3.6 VST2 text and the older layout with no PlugVersion line",
        vendor="Toontrack",
        vst2=PluginFormat(
            Vst2Id(1396978529), "Superior Drummer 3", VERBATIM, HOSTED_VERBATIM, plan_name="superior_drummer_3_vst2"
        ),
        vst3=PluginFormat(
            Vst3Id((1448301651, 1144217971, 1970300274, 1768911392)),
            "Superior Drummer 3",
            # The VST2 UniqueId, and the installed build's version code, which a VST3 state written here carries.
            JuceVstw(1396978529, 197633),
            HOSTED_REFRAME,
            NO_CONTROLLER_STATE,
            plan_name="superior_drummer_3_vst3",
        ),
        layouts=(
            Layout(
                "Superior Drummer text",
                lambda patch: patch.startswith((b"SAMPLER {", b"PlugVersion ")) and patch.endswith(b"\x00"),
            ),
        ),
    )
