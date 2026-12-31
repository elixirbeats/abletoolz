"""Native Instruments plugin maps: identity in each format, and how a state crosses between them."""

from __future__ import annotations

import struct

import pytest

from abletoolz.plugins.identity.ids import PluginKind, Vst2Id, Vst3Id
from abletoolz.plugins.state import ni_container
from abletoolz.plugins.state.all_plugins import CATALOG
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.measured import StateEvidence, StateRung
from abletoolz.plugins.state.native_instruments import EnsemblePaths
from abletoolz.plugins.state.plugin_map import FormatState

# map id, VST2 UniqueId (None: no VST2), VST3 uid fields (None: no VST3)
MAPS = [
    ("driver", 1315513405, (1448301646, 1763982692, 1919514213, 1912602624)),
    ("replika", 1315513410, (1448301646, 1763983986, 1701866601, 1801519104)),
    ("solid-bus-comp", 1315513398, (1448301646, 1763980915, 1869375844, 543323507)),
    ("solid-dynamics", 1315513399, (1448301646, 1763981171, 1869375844, 543455598)),
    ("solid-eq", 1315513400, (1448301646, 1763981427, 1869375844, 543518976)),
    ("supercharger", 1315513408, (1448301646, 1763983475, 1970300274, 1667785074)),
    ("transient-master", 1315513397, (1448301646, 1763980660, 1918987891, 1768255092)),
    ("fm8", 1315530296, (1448301646, 1768306790, 1832386560, 0)),
    ("fm8-fx", 1315538488, (1448301646, 1770403942, 1832394854, 2013265920)),
    ("maschine-2", 1315523890, (1448301646, 1766666861, 1634952040, 1768842528)),
    ("reaktor-6", 1315525174, (1448301646, 1766995570, 1700883316, 1869750326)),
    ("reaktor-6-fx", 1314010730, (1448301646, 1379297906, 1700883316, 1869750326)),
    ("guitar-rig-5", 1315522357, None),
    ("absynth-5-stereo", 1131179320, None),
    ("absynth-5-fx", 1131179318, None),
    ("absynth-5-fx-surround", 1131179319, None),
    ("kontakt-5-8out", 1315524406, None),
    ("kontakt-8", None, (1448301646, 1766537323, 1869509729, 1802772536)),
]
SAME_STATE = ["driver", "replika", "solid-bus-comp", "solid-dynamics", "solid-eq", "supercharger", "transient-master"]
IDENTITY_ONLY = ["fm8-fx", "reaktor-6-fx", "absynth-5-fx", "absynth-5-fx-surround", "kontakt-5-8out"]


@pytest.mark.parametrize(("map_id", "vst2", "vst3"), MAPS)
def test_each_format_finds_its_map(map_id: str, vst2: int | None, vst3: tuple[int, int, int, int] | None) -> None:
    plugin_map = CATALOG.by_map_id(f"native-instruments.{map_id}")
    assert plugin_map is not None
    if vst2 is None:
        assert plugin_map.vst2 is None
    else:
        assert CATALOG.find(Vst2Id(vst2)) is plugin_map
    if vst3 is None:
        assert plugin_map.vst3 is None
    else:
        assert CATALOG.find(Vst3Id(vst3)) is plugin_map


@pytest.mark.parametrize("map_id", IDENTITY_ONLY)
def test_a_plugin_no_set_holds_is_identity_only(map_id: str) -> None:
    plugin_map = CATALOG.by_map_id(f"native-instruments.{map_id}")
    assert plugin_map is not None
    for plugin_format in plugin_map.formats.values():
        assert plugin_format.measured.rung is StateRung.UNKNOWN
    assert not plugin_map.can_write(PluginKind.VST3)


def _item(body: bytes) -> bytes:
    """A synthesized NI item: its size, a version word, the magic, then a body."""
    head = struct.pack("<QI", 0, 1) + ni_container.ITEM_MAGIC
    whole = head + body
    return struct.pack("<Q", len(whole)) + whole[8:]


def _effect_state(product: int) -> bytes:
    """An NI effect's state: "<c>$iN", u32 1, u32 2, then an item container."""
    return bytes([product]) + b"$iN" + struct.pack("<II", 1, 2) + _item(bytes(range(40)))


@pytest.mark.parametrize("map_id", SAME_STATE)
def test_an_effect_state_crosses_unchanged_with_an_empty_controller(map_id: str) -> None:
    plugin_map = CATALOG.by_map_id(f"native-instruments.{map_id}")
    assert plugin_map is not None
    state = _effect_state(0x35)
    crossed = plugin_map.cross(FormatState(state), PluginKind.VST, PluginKind.VST3)
    assert crossed == FormatState(state, b"")
    assert plugin_map.cross(crossed, PluginKind.VST3, PluginKind.VST) == FormatState(state)
    assert plugin_map.plugin_format(PluginKind.VST3).measured.evidence == (StateEvidence.HOSTED,)


def test_an_fm8_container_crosses_unchanged() -> None:
    fm8 = CATALOG.by_map_id("native-instruments.fm8")
    assert fm8 is not None
    state = _item(b"DSIN" + bytes(60))
    assert ni_container.is_container(state)
    assert fm8.cross(FormatState(state), PluginKind.VST, PluginKind.VST3) == FormatState(state, b"")


def test_a_reaktor_snapshot_crossed_to_vst3_still_names_its_ensemble() -> None:
    reaktor = CATALOG.by_map_id("native-instruments.reaktor-6")
    assert reaktor is not None
    path = b"C:/Ensembles/Synthetic.ens"
    # The CSAR 6 head: "\x01 4RIN", a version, a zero, "\x01 CSAR", a version, a zero, form 0, then the path.
    head = b"\x014RIN" + bytes([0x11, 0, 0, 0, 0]) + b"\x01CSAR" + bytes([6, 0, 0, 0, 0]) + struct.pack("<I", 0)
    snapshot = head + struct.pack("<I", len(path)) + path + bytes(16)
    crossed = reaktor.cross(FormatState(snapshot), PluginKind.VST, PluginKind.VST3)
    assert crossed.controller == b""
    assert [ref.path for ref in EnsemblePaths().read(crossed.state)] == ["C:/Ensembles/Synthetic.ens"]


def test_kontakt_8_is_written_with_an_empty_controller_but_stays_an_experiment() -> None:
    kontakt_8 = CATALOG.by_map_id("native-instruments.kontakt-8")
    assert kontakt_8 is not None
    assert kontakt_8.lower(_item(bytes(40)), PluginKind.VST3).controller == b""
    assert not kontakt_8.plugin_format(PluginKind.VST3).measured.predictable
    assert kontakt_8.plugin_format(PluginKind.VST3).measured.rung is StateRung.UNKNOWN


def test_massive_vst3_stays_unwritten() -> None:
    massive = CATALOG.by_map_id("native-instruments.massive")
    assert massive is not None
    with pytest.raises(StateTransformError):
        massive.lower(_item(bytes(40)), PluginKind.VST3)
