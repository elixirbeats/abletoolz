"""Pigments and Emulator II V sample paths: read in either format, never relinked."""

from __future__ import annotations

import pathlib
import struct

import pytest

from abletoolz.plugins.identity.ids import PluginKind, Vst2Id, Vst3Id
from abletoolz.plugins.state.all_plugins import CATALOG
from abletoolz.plugins.state.arturia import ARTURIA_VST3, ARTURIA_VST3_TAIL
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.plugin_map import FileRef, FormatState, PluginMap

PIGMENTS = 1264677937
EMULATOR = 1164801329
HEAD = b"\x01\x16serialization::archive\x01\x0a\x00\x00\x00"
USER = "E:\\Samples\\Field\\creek.wav"
FACTORY = "Factory/Natural/Dusty Guitar.wav"
ZONE = "Factory/12 Voices/G2  Voice.eiiwav"
LOOSE = "D:/Library/zone.eiiwav"


def sample_object(name: str, path: str) -> bytes:
    data = path.encode()
    length = bytes([1, len(data)]) if data else b"\x00"
    blob = HEAD + data.ljust(256, b"\x00") + length + b"\x00\x00"
    return f" 1 {name} {len(blob)} ".encode() + blob


def archive(*objects: tuple[str, str]) -> bytes:
    return b"22 serialization::archive 10 0 7 0 7" + b"".join(sample_object(n, p) for n, p in objects) + b" 0"


def vst2(first: bytes, second: bytes | None = None) -> bytes:
    second = first if second is None else second
    return struct.pack("<QQ", len(first), len(second)) + first + second


def plugin(unique_id: int) -> PluginMap:
    plugin_map = CATALOG.find(Vst2Id(unique_id))
    assert plugin_map is not None and plugin_map.file_paths is not None
    assert CATALOG.find(Vst3Id((*ARTURIA_VST3, unique_id, ARTURIA_VST3_TAIL))) is plugin_map
    return plugin_map


def read(plugin_map: PluginMap, state: bytes, kind: PluginKind) -> tuple[FileRef, ...]:
    assert plugin_map.file_paths is not None
    return plugin_map.file_paths.read(plugin_map.lift(FormatState(state), kind))


PIGMENTS_PATCH = archive(
    ("Engine1_AudioSampleObject", FACTORY),
    ("Engine1_GranularAudioSampleObject2", USER),
    ("Engine2_Modal_NoiseAudioSampleObject", "Factory/__ModalNoises/Noises/Pink.wav"),
    ("Noise1_AudioSampleObject", ""),
)
EMULATOR_PATCH = archive(("KeyboardZone1_AudioSampleObject", ZONE), ("KeyboardZone2_AudioSampleObject", LOOSE))


@pytest.mark.parametrize("kind", [PluginKind.VST, PluginKind.VST3])
def test_pigments_names_a_sample_loaded_from_outside_its_library_and_not_its_factory_ones(kind: PluginKind) -> None:
    # A VST2 whose two archives differ is read whole: the loaded sample is only in the second.
    state = (
        vst2(archive(("Engine1_AudioSampleObject", FACTORY)), PIGMENTS_PATCH)
        if kind is PluginKind.VST
        else PIGMENTS_PATCH
    )
    assert read(plugin(PIGMENTS), state, kind) == (FileRef(USER),)


@pytest.mark.parametrize("kind", [PluginKind.VST, PluginKind.VST3])
def test_emulator_ii_v_names_its_own_eiiwav_files_too(kind: PluginKind) -> None:
    state = vst2(EMULATOR_PATCH) if kind is PluginKind.VST else EMULATOR_PATCH
    assert read(plugin(EMULATOR), state, kind) == (FileRef(LOOSE),)


@pytest.mark.parametrize("unique_id", [PIGMENTS, EMULATOR])
def test_a_patch_of_only_library_samples_names_nothing(unique_id: int) -> None:
    patch = archive(("KeyboardZone1_AudioSampleObject", ZONE), ("Engine1_AudioSampleObject", FACTORY))
    assert read(plugin(unique_id), vst2(patch), PluginKind.VST) == ()


@pytest.mark.parametrize("unique_id", [PIGMENTS, EMULATOR])
def test_neither_is_relinked_nor_written_as_a_vst3(unique_id: int) -> None:
    plugin_map = plugin(unique_id)
    assert plugin_map.file_paths is not None and not plugin_map.file_paths.rewrites
    with pytest.raises(StateTransformError, match="not measured"):
        plugin_map.file_paths.rewrite(vst2(PIGMENTS_PATCH), FileRef(USER), pathlib.Path("F:/creek.wav"))
    assert not plugin_map.can_write(PluginKind.VST3)


def test_the_sample_database_indexes_emulator_ii_v_s_own_files() -> None:
    assert ".eiiwav" in CATALOG.file_suffixes()
