"""The table-built iZotope maps: found by either format's id, and Neutron 3's wrapper crossing on synthesized bytes."""

from __future__ import annotations

import struct
import zlib

import pytest

from abletoolz.plugins.identity.ids import PluginKind, Vst2Id, Vst3Id
from abletoolz.plugins.state.all_plugins import CATALOG
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.izotope import _INSTALLED
from abletoolz.plugins.state.measured import StateRung
from abletoolz.plugins.state.plugin_map import FormatState, PluginMap

VST2 = PluginKind.VST
VST3 = PluginKind.VST3

NEUTRON_3 = Vst2Id(1515081267)
TRANSIENT_SHAPER = Vst2Id(1515082803)
DDLY = Vst2Id(1767523396)


def plugin(stored: Vst2Id | Vst3Id) -> PluginMap:
    found = CATALOG.find(stored)
    assert found is not None, stored
    return found


@pytest.mark.parametrize("row", _INSTALLED, ids=[row[0] for row in _INSTALLED])
def test_each_installed_plugin_is_found_by_both_formats(
    row: tuple[str, str | None, int | None, tuple[int, int, int, int]],
) -> None:
    name, _, vst2_id, vst3_id = row
    found = plugin(Vst3Id(vst3_id))
    assert found.name == name and found.vendor == "iZotope"
    if vst2_id is not None:
        assert plugin(Vst2Id(vst2_id)) is found


def _document(product: int, body: bytes) -> bytes:
    """Ozone's document shape: product, format, the length after the third word, the raw length, zlib."""
    packed = zlib.compress(body)
    return struct.pack("<4I", product, 0, 4 + len(packed), len(body)) + packed


def _chunk(state: bytes, name: bytes = b"Default") -> bytes:
    return struct.pack("<I", len(state)) + state + struct.pack("<I", len(name)) + name


@pytest.mark.parametrize("stored", [NEUTRON_3, TRANSIENT_SHAPER], ids=["Neutron 3", "Transient Shaper"])
def test_a_neutron_chunk_crosses_to_vst3_with_the_processor_state_as_its_controller_half(stored: Vst2Id) -> None:
    state = _document(0x80FB81, b'{\n   "Context State" : {}\n}\n')
    neutron = plugin(stored)
    assert neutron.plugin_format(VST2).measured.rung is StateRung.REFRAME
    crossed = neutron.cross(FormatState(_chunk(state)), VST2, VST3)
    assert crossed == FormatState(state, state)
    with pytest.raises(StateTransformError, match="no recorded layout"):
        neutron.cross(FormatState(state), VST2, VST3)


def test_a_plugin_saved_in_one_format_only_is_unmeasured_and_its_vst3_not_written() -> None:
    ddly = plugin(DDLY)
    assert ddly.plugin_format(VST2).measured.rung is StateRung.UNKNOWN
    assert not ddly.can_write(VST3)
    assert ddly.lift(FormatState(_chunk(b"inner")), VST2) == _chunk(b"inner")
