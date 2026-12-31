"""FabFilter's newer maps: Pro-Q 4, Pro-R 2, Twin 3, the FabF products with no table, the mono builds."""

from __future__ import annotations

import pytest

from abletoolz.plugins.identity.ids import Vst2Id, Vst3Id
from abletoolz.plugins.state.all_plugins import CATALOG
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.fabfilter import (
    EDITOR_STATE_VERSION,
    FABFILTER_CONSTANT_CONTROLLER,
    FABFILTER_CONTROLLER_TRAILER,
    FABFILTER_PROCESSOR_TRAILER,
    NO_INSTANCE,
    PRO_Q4_EDITOR_MAGIC,
    PRO_R_2_EDITOR_MAGIC,
    TWIN_3_EDITOR_MAGIC,
    EditorState,
    FfbsState,
)
from abletoolz.plugins.state.fxbk import LegacyBank
from abletoolz.plugins.state.measured import UNMEASURED, StateRung
from abletoolz.plugins.state.plugin_map import PluginMap

_MAPS = [
    ("fabfilter.pro-q-4", 1179726960, (-313016974, 1549813374, -1504849164, 7703407)),
    ("fabfilter.pro-r-2", 1179791984, (1617987388, -2144711929, -1883215179, 1167152361)),
    ("fabfilter.twin-3", 1179923305, (-1850793586, 286934219, -1409353781, 106950999)),
    ("fabfilter.pro-r", 1179669106, (57586992, 710480354, -1568575481, 1653108891)),
    ("fabfilter.one", 1179004977, (-1841234880, 281888160, -1210396982, -574428806)),
    ("fabfilter.simplon", 1179871597, (857207920, 1441286116, -1989453374, 461651886)),
    ("fabfilter.micro", 1179478371, (1964702772, 356732092, -1435277526, 278651135)),
]

_MONO = [
    ("fabfilter.micro-mono", 1179478322),
    ("fabfilter.pro-c-2-mono", 1178808882),
    ("fabfilter.pro-ds-mono", 1179669298),
    ("fabfilter.pro-g-mono", 1179666226),
    ("fabfilter.pro-mb-mono", 1179667762),
    ("fabfilter.pro-r-mono", 1179669042),
]


@pytest.mark.parametrize(("key", "unique_id", "uid_fields"), _MAPS)
def test_both_formats_find_the_map(key: str, unique_id: int, uid_fields: tuple[int, int, int, int]) -> None:
    by_vst2 = CATALOG.find(Vst2Id(unique_id))
    by_vst3 = CATALOG.find(Vst3Id(uid_fields))
    assert by_vst2 is not None and by_vst2.id == key
    assert by_vst3 is by_vst2


@pytest.mark.parametrize(("key", "unique_id"), _MONO)
def test_a_mono_build_is_its_own_vst2_plugin_with_nothing_measured(key: str, unique_id: int) -> None:
    found = CATALOG.find(Vst2Id(unique_id))
    assert found is not None and found.id == key
    assert found.vst3 is None and found.vst2 is not None
    assert found.vst2.measured == UNMEASURED


def _map(key: str) -> PluginMap:
    found = CATALOG.by_map_id(key)
    assert found is not None
    return found


def _chunk(magic: bytes, floats: int) -> tuple[bytes, bytes]:
    """A VST2 chunk of ``floats`` parameters and the editor half it ends with."""
    editor = EditorState(
        magic=magic,
        version=EDITOR_STATE_VERSION,
        preset_name="Lead",
        instance_index=NO_INSTANCE,
        label="",
        controllers=(("AUTHOR", "nobody"),),
    ).encode()
    parameters = tuple(float(i) / 4 for i in range(floats))
    return FfbsState(version=1, parameters=parameters, tail=editor).encode(), editor


@pytest.mark.parametrize(
    ("key", "magic", "floats"),
    [
        ("fabfilter.pro-q-4", PRO_Q4_EDITOR_MAGIC, 600),
        ("fabfilter.pro-r-2", PRO_R_2_EDITOR_MAGIC, 136),
        ("fabfilter.twin-3", TWIN_3_EDITOR_MAGIC, 1288),
    ],
)
def test_an_ffbs_chunk_splits_into_the_two_vst3_halves(key: str, magic: bytes, floats: int) -> None:
    chunk, editor = _chunk(magic, floats)
    plugin = _map(key)
    assert plugin.vst3 is not None and plugin.vst3.controller is not None
    processor = plugin.vst3.framing.lower(chunk)
    assert processor == chunk[: len(chunk) - len(editor)] + FABFILTER_PROCESSOR_TRAILER
    assert plugin.vst3.controller.build(chunk) == editor + FABFILTER_CONTROLLER_TRAILER
    assert plugin.vst3.measured.rung is StateRung.REFRAME


@pytest.mark.parametrize(
    ("key", "banks"),
    [("fabfilter.pro-r", (85,)), ("fabfilter.one", (31,)), ("fabfilter.simplon", (19,)), ("fabfilter.micro", (8, 9))],
)
def test_a_fabf_product_without_a_table_knows_its_banks_and_crosses_nothing(key: str, banks: tuple[int, ...]) -> None:
    plugin = _map(key)
    assert plugin.vst3 is not None
    for count in banks:
        bank = LegacyBank("Init", tuple(0.5 for _ in range(count))).encode()
        assert any(layout.matches(bank) for layout in plugin.layouts)
        with pytest.raises(StateTransformError, match="not measured"):
            plugin.vst3.framing.lower(bank)
    assert not any(layout.matches(LegacyBank("Init", (0.5,) * (max(banks) + 1)).encode()) for layout in plugin.layouts)
    with pytest.raises(StateTransformError, match="not measured"):
        plugin.vst3.framing.lift(b"FabF")
    assert plugin.vst3.measured == UNMEASURED


def test_pro_r_s_vst3_writes_the_constant_controller() -> None:
    plugin = _map("fabfilter.pro-r")
    assert plugin.vst3 is not None and plugin.vst3.controller is FABFILTER_CONSTANT_CONTROLLER
