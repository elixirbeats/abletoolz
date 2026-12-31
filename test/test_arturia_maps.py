"""Arturia's V Collection and effect maps: found by either id, swapped only where saved sets show the state."""

from __future__ import annotations

import pytest

from abletoolz.formats.arturia_archive import TwoArchives
from abletoolz.plugins.identity.ids import PluginKind, Vst2Id, Vst3Id
from abletoolz.plugins.state.all_plugins import CATALOG
from abletoolz.plugins.state.arturia import ARTURIA_VST3, ARTURIA_VST3_TAIL, EFFECTS, V_INSTRUMENTS
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.measured import STRUCTURAL_REFRAME, STRUCTURAL_VERBATIM, StateEvidence, StateRung
from abletoolz.plugins.state.plugin_map import FormatState, PluginMap

VST2 = PluginKind.VST
VST3 = PluginKind.VST3
ARCHIVE = b"22 serialization::archive 10 0 7 0 7 1 0 0 0 0 4 Tune 0.5"
TWICE = TwoArchives.join(ARCHIVE, ARCHIVE)
DIFFERENT = TwoArchives.join(b"22 serialization::archive 10 0 7 0 7 1 0 0 0 0 3 Tun 0.5", ARCHIVE)
IDS = {name: unique_id for name, unique_id, _ in (*V_INSTRUMENTS, *EFFECTS)} | {
    "CMI V": 1129138550,
    "Chorus JUN-6": 1128944950,
    "Dist TUBE-CULTURE": 1416971125,
}


def plugin(name: str) -> PluginMap:
    by_vst2 = CATALOG.find(Vst2Id(IDS[name]))
    assert by_vst2 is not None and by_vst2.name == name and by_vst2.vendor == "Arturia"
    assert CATALOG.find(Vst3Id((*ARTURIA_VST3, IDS[name], ARTURIA_VST3_TAIL))) is by_vst2
    return by_vst2


@pytest.mark.parametrize("name", IDS)
def test_each_plugin_is_found_by_both_ids(name: str) -> None:
    assert {VST2, VST3} <= set(plugin(name).formats)


@pytest.mark.parametrize("name", ["Dist OPAMP-21", "Comp FET-76", "Rev PLATE-140"])
def test_an_effect_s_archive_twice_crosses_both_ways(name: str) -> None:
    plugin_map = plugin(name)
    assert plugin_map.cross(FormatState(ARCHIVE, ARCHIVE), VST3, VST2) == FormatState(TWICE)
    assert plugin_map.cross(FormatState(TWICE), VST2, VST3) == FormatState(ARCHIVE, ARCHIVE)
    assert plugin_map.plugin_format(VST3).measured == STRUCTURAL_REFRAME
    assert plugin_map.plugin_format(VST2).measured == STRUCTURAL_VERBATIM


@pytest.mark.parametrize("name", ["Jun-6 V", "Jup-8 V4", "OP-Xa V"])
def test_an_instrument_s_vst3_reads_as_the_archive_twice_and_is_never_written(name: str) -> None:
    plugin_map = plugin(name)
    assert plugin_map.cross(FormatState(ARCHIVE, ARCHIVE), VST3, VST2) == FormatState(TWICE)
    assert plugin_map.plugin_format(VST3).measured == STRUCTURAL_VERBATIM
    with pytest.raises(StateTransformError):
        plugin_map.cross(FormatState(TWICE), VST2, VST3)


@pytest.mark.parametrize("name", ["Buchla Easel V", "DX7 V", "Filter MINI"])
def test_two_different_archives_are_read_and_never_crossed(name: str) -> None:
    plugin_map = plugin(name)
    assert plugin_map.lift(FormatState(DIFFERENT), VST2) == DIFFERENT
    assert plugin_map.plugin_format(VST3).measured.rung is StateRung.UNKNOWN
    with pytest.raises(StateTransformError):
        plugin_map.cross(FormatState(DIFFERENT), VST2, VST3)


@pytest.mark.parametrize("name", ["Synthi V", "Delay TAPE-201"])
def test_a_plugin_seen_only_as_a_vst3_reads_it_and_crosses_nowhere(name: str) -> None:
    plugin_map = plugin(name)
    assert plugin_map.lift(FormatState(ARCHIVE, ARCHIVE), VST3) == TWICE
    with pytest.raises(StateTransformError):
        plugin_map.cross(FormatState(ARCHIVE, ARCHIVE), VST3, VST2)


@pytest.mark.parametrize(
    ("name", "unseen"),
    [
        ("Farfisa V", (VST3,)),
        ("Synthi V", (VST2,)),
        ("Mellotron V", (VST2, VST3)),
        ("Bus PEAK", (VST2, VST3)),
        ("CMI V", (VST3,)),
        ("Chorus JUN-6", (VST2,)),
    ],
)
def test_a_format_no_set_shows_refuses_its_state(name: str, unseen: tuple[PluginKind, ...]) -> None:
    for kind in unseen:
        with pytest.raises(StateTransformError, match="not measured"):
            plugin(name).lift(FormatState(ARCHIVE, ARCHIVE), kind)


@pytest.mark.parametrize(
    ("name", "plan"), [("Chorus JUN-6", "chorus_jun_6_au"), ("Dist TUBE-CULTURE", "dist_tube_culture_au")]
)
def test_an_effect_with_an_au_writes_its_vst3_and_was_heard_through_its_au(name: str, plan: str) -> None:
    plugin_map = plugin(name)
    au = plugin_map.plugin_format(PluginKind.AU)
    assert au.plan_name == plan and au.measured.evidence == (StateEvidence.HOSTED, StateEvidence.EAR)
    assert plugin_map.lower(TWICE, VST3) == FormatState(ARCHIVE, ARCHIVE)
