"""Serum's chunk, and its patch rebuilt as Serum 2's own Serum 1 importer writes it.

The fixtures are Serum 1.3's own init patch, read headless off the installed VST3
(nothing but its factory names in it), and two Serum 1 factory presets with
Serum 2's own import of each. Test patches are the init with the measured
fields edited, so no one's sound goes into the tests.
"""

from __future__ import annotations

import math
import pathlib
import re
import struct
import sys
import zlib
from collections.abc import Callable, Mapping, Sequence
from typing import Any
from xml.etree import ElementTree as ET

import cbor2
import pytest
from conftest import serum_as, skeleton

from abletoolz.elements import get_element
from abletoolz.plugins.container.device import PluginDevice, PluginDevices
from abletoolz.plugins.conversion import as_plugin, write
from abletoolz.plugins.converters import serum as conversion
from abletoolz.plugins.identity.ids import PluginKind
from abletoolz.plugins.identity.vst3_host import plain_values as host_plain
from abletoolz.plugins.identity.vst3_host import read_parameters as host_read
from abletoolz.plugins.identity.vst3_parameters import Vst3Parameter
from abletoolz.plugins.identity.vst3_parameters import parameter as vst3_parameter
from abletoolz.plugins.state.all_plugins import CATALOG
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.xfer import SERUM_2_VST3, SERUM_FX_ID_VALUE, SerumChunk, XferJson

FIXTURES = pathlib.Path(__file__).parent / "state_fixtures"
INIT = (FIXTURES / "serum" / "serum-init.chunk").read_bytes()
A_VOL = 1  # Serum's destination id for oscillator A's level


def patch_of(chunk: bytes) -> tuple[bytearray, bytes]:
    parsed = SerumChunk.parse(chunk)
    return bytearray(parsed.patch), parsed.tables


def chunk_of(patch: bytes | bytearray, tables: bytes = b"") -> bytes:
    first = zlib.compress(patch)
    return first + (zlib.compress(tables) if tables else b"") + struct.pack("<I", len(first))


def control(name: str) -> dict[str, Any]:
    controls: list[dict[str, Any]] = conversion._data()["controls"]
    return next(c for c in controls if c["serum1"] == name)


def converted(patch: bytes | bytearray, tables: bytes = b"") -> tuple[dict[str, Any], tuple[str, ...]]:
    result = conversion.convert(chunk_of(patch, tables), lossy=True)
    return cbor2.loads(XferJson.parse(result.patch).decoded()), result.notices


def put(patch: bytearray, offset: int, value: float) -> None:
    struct.pack_into("<f", patch, offset, value)


# -- the chunk -----------------------------------------------------------------------


def test_the_init_chunk_holds_its_patch_and_one_embedded_frame_per_oscillator() -> None:
    parsed = SerumChunk.parse(INIT)
    assert len(parsed.patch) == 172736
    assert len(parsed.tables) == 2 * 2048 * 4


@pytest.mark.parametrize(
    ("chunk", "message"),
    [
        (INIT[:-1], "length"),
        (INIT[:100], "ends inside"),
        (b"not zlib at all", "zlib"),
        (chunk_of(bytes(20704)), "20704 byte Serum patch"),
        (chunk_of(bytes(1 << 20)), "inflates past any Serum patch"),
        (chunk_of(bytes(172736), bytes(16 * 1024 * 1024 + 1)), "inflates past any two tables"),
    ],
    ids=["length cut", "stream cut", "not zlib", "earliest layout", "patch too large", "tables too large"],
)
def test_a_chunk_off_the_measured_layouts_is_refused(chunk: bytes, message: str) -> None:
    with pytest.raises(StateTransformError, match=message):
        SerumChunk.parse(chunk)


def test_a_patch_version_not_measured_is_refused() -> None:
    patch, tables = patch_of(INIT)
    put(patch, conversion._data()["versions"]["offset"], 0.1700)
    with pytest.raises(StateTransformError, match="patch version 0.1700"):
        conversion.convert(chunk_of(patch, tables), lossy=True)


@pytest.mark.parametrize("cut", [8192, 8000], ids=["one oscillator's frames", "inside a frame"])
def test_embedded_frames_the_tables_cannot_hold_are_refused(cut: int) -> None:
    patch, tables = patch_of(INIT)
    with pytest.raises(StateTransformError, match="embedded frames"):
        conversion.convert(chunk_of(patch, tables[:cut]), lossy=True)


@pytest.mark.parametrize("size", [33872, 28232])
def test_a_short_patch_claiming_a_version_with_lfo_blocks_is_refused(size: int) -> None:
    patch, tables = patch_of(INIT)
    with pytest.raises(StateTransformError, match="too short for patch version 0.1631"):
        conversion.convert(chunk_of(patch[:size], tables), lossy=True)


# -- against Serum 2's own import --------------------------------------------------------

# What the importer writes that a chunk cannot tell: each library file's own frame count and rate, and the tags its
# preset browser files the patch under.
_FROM_THE_LIBRARY = re.compile(r"/(numFrames|numChannels|sampleRate|detuneFactor)$|^/tags")


def _flat(doc: Any, path: str = "") -> dict[str, Any]:
    if isinstance(doc, dict):
        return {k: v for key, value in doc.items() for k, v in _flat(value, f"{path}/{key}").items()}
    if isinstance(doc, list):
        return {k: v for i, value in enumerate(doc) for k, v in _flat(value, f"{path}[{i}]").items()}
    return {path: doc}


@pytest.mark.parametrize("preset", ["serum1-fx-uplifter", "serum1-nothing-special"])
def test_a_factory_preset_becomes_what_serum_2s_own_importer_writes(preset: str) -> None:
    chunk = (FIXTURES / "serum2" / f"{preset}.chunk").read_bytes()
    theirs = _flat(
        cbor2.loads(XferJson.parse((FIXTURES / "serum2" / f"{preset}.imported.state").read_bytes()).decoded())
    )
    ours = _flat(cbor2.loads(XferJson.parse(conversion.convert(chunk, lossy=True).patch).decoded()))
    for key in sorted(set(theirs) | set(ours)):
        if "FXHyperD/lfo" in key or _FROM_THE_LIBRARY.search(key):
            continue  # the Hyper/Dimension's LFO phases are its running state
        a, b = theirs.get(key), ours.get(key)
        if isinstance(a, float) and isinstance(b, (int, float)):
            assert b == pytest.approx(a, rel=5e-3, abs=5e-3), key
        else:
            assert b == a, key


# -- the conversion ------------------------------------------------------------------


def test_the_init_patch_becomes_serum_2s_import_of_it() -> None:
    doc, notices = converted(*patch_of(INIT))
    assert doc["Global0"]["plainParams"]["kParamS1Compatibility"] == 1.0
    assert notices[0] == conversion.UNFINISHED_NOTE
    # The init embeds one frame per oscillator, which crosses as the importer writes it.
    assert len(doc["Oscillator0"]["WTOsc0"]["embeddedWTData"]) == 2048
    assert not any(note.startswith("Not carried yet") for note in notices)


def test_a_control_lands_where_serum_2s_importer_puts_it() -> None:
    patch, tables = patch_of(INIT)
    put(patch, control("A Semi")["offset"], 17 / 24)  # Serum's +5 semitones
    doc, _ = converted(patch, tables)
    assert doc["Oscillator0"]["plainParams"]["kParamPitch"] == 5.0


def test_main_volume_follows_the_importers_law() -> None:
    # Serum's main volume is a cubic gain of its knob; the importer stores 0.8541468 x^3, not the same percentage.
    patch, tables = patch_of(INIT)
    put(patch, control("MasterVol")["offset"], 0.7)
    doc, _ = converted(patch, tables)
    assert doc["Global0"]["plainParams"]["kParamMasterVolume"] == pytest.approx(0.8541468 * 0.7**3, rel=1e-4)


def test_a_mod_envelopes_sustain_crosses_as_its_knob() -> None:
    patch, tables = patch_of(INIT)
    put(patch, control("Env2 Sus")["offset"], 0.2456)
    doc, _ = converted(patch, tables)
    assert doc["Env1"]["plainParams"]["kParamSustain"] == pytest.approx(0.2456, abs=1e-4)


def test_oscillator_a_switched_off_stays_off() -> None:
    patch, tables = patch_of(INIT)
    put(patch, control("Osc A On")["offset"], 0.0)
    doc, _ = converted(patch, tables)
    assert doc["Oscillator0"]["plainParams"]["kParamEnable"] == 0.0


def routing(doc: dict[str, Any], slot: int) -> str | None:
    value: str | None = doc.get(f"RoutingSlot{slot}", {}).get("plainParams", {}).get("kParamRoutingDest")
    return value


def test_each_source_goes_where_serums_filter_and_direct_switches_send_it() -> None:
    rules = {rule["slot"]: rule for rule in conversion._data()["routing"]}
    settings = conversion._data()["versions"]["layouts"]["0.1631"]["settings"]
    patch, tables = patch_of(INIT)
    put(patch, rules[0]["filter"], 0.0)  # A past the filter
    put(patch, rules[1]["filter"], 1.0)  # B through it
    put(patch, rules[4]["filter"], 1.0)
    put(patch, settings + rules[4]["direct"], 1.0)  # the sub straight out, whatever its filter switch says
    doc, _ = converted(patch, tables)
    assert [routing(doc, slot) for slot in (0, 1, 3, 4)] == [
        "kRoutingDestMaster",
        "kRoutingDestFilter",
        None,
        "kRoutingDestDirect",
    ]


@pytest.mark.parametrize(("version", "start"), [(0.1631, 19524), (0.1621, 19520), (0.1561, 19352)])
def test_the_settings_block_is_read_where_the_patchs_version_keeps_it(version: float, start: int) -> None:
    patch, tables = patch_of(INIT)
    put(patch, conversion._data()["versions"]["offset"], version)
    put(patch, 19544, 0.0)  # Serum's init has mono off where 0.1631 keeps it
    put(patch, start + 20, 1.0)  # mono
    put(patch, start + 24, 1.0)  # legato
    doc, _ = converted(patch, tables)
    voicing = doc["Global0"]["plainParams"]
    assert (voicing["kParamMonoToggle"], voicing["kParamLegato"], voicing["kParamVelocityLegato"]) == (1.0, 1.0, 0.0)


def test_warp_modes_cross_as_the_importer_names_them() -> None:
    patch, tables = patch_of(INIT)
    put(patch, control("WarpOscA")["offset"], 17 / 22)  # Serum's FM (from B)
    put(patch, control("WarpOscB")["offset"], 3 / 22)  # a sync window
    doc, _ = converted(patch, tables)
    assert doc["Oscillator0"]["WTOsc0"]["plainParams"]["kParamWarpMenu"] == "kPD_OSC"
    b = doc["Oscillator1"]["WTOsc1"]["plainParams"]
    assert (b["kParamWarpMenu"], b["kParamWarpVar"]) == ("kSync", 1.0)


def slot_record(patch: bytearray, slot: int, source: int, destination: int, amount: float, out: float = 1.0) -> int:
    record = conversion._slot_offset(slot)
    struct.pack_into("<2f", patch, record + conversion._SLOT_AMOUNT, amount, out)
    struct.pack_into("<IHH", patch, record + conversion._SLOT_SOURCE, source, 0, destination)
    return record


def test_a_mod_slot_crosses_from_its_own_record() -> None:
    patch, tables = patch_of(INIT)
    record = slot_record(patch, 0, 1, A_VOL, -0.5, 0.25)  # the mod wheel to oscillator A's level
    patch[record + conversion._SLOT_BIPOLAR] = 1
    patch[record + conversion._SLOT_SWITCHES] = 2  # bypassed
    patch[record + conversion._SLOT_CURVES] = 0  # the curve fully one way
    doc, _ = converted(patch, tables)
    slot = doc["ModSlot0"]
    assert slot["source"] == [conversion._data()["sources"]["1"], 0]
    assert (slot["destModuleTypeString"], slot["destModuleID"], slot["destModuleParamName"]) == (
        "Oscillator",
        0,
        "kParamVolume",
    )
    assert slot["plainParams"] == {
        "kParamAmount": -50.0,
        "kParamOut": 25.0,
        "kParamBipolar": 1.0,
        "kParamBypass": 1.0,
        "kParamCurveIn": -100.0,
    }


def test_an_aux_source_not_told_apart_is_named_with_the_routings_it_leaves() -> None:
    patch, tables = patch_of(INIT)
    record = slot_record(patch, 0, 1, A_VOL, 0.5)
    struct.pack_into("<I", patch, record + conversion._SLOT_SOURCE, 1 | 0xFFFF << 16)
    doc, notices = converted(patch, tables)
    assert doc["ModSlot0"]["source"] == [conversion._data()["sources"]["1"], 0]
    assert any("the aux source of 1 mod routing(s)" in note for note in notices)


def test_a_setting_that_is_not_a_number_is_refused() -> None:
    patch, tables = patch_of(INIT)
    slot_record(patch, 0, 1, A_VOL, math.nan)
    with pytest.raises(StateTransformError, match="not a number"):
        converted(patch, tables)


@pytest.mark.parametrize(("byte", "curve"), [(0, -100.0), (64, -50.0), (128, None), (255, 99.6078431)])
def test_a_mod_curve_byte_crosses_as_the_importer_scales_it(byte: int, curve: float | None) -> None:
    assert conversion._curve(byte) == (curve if curve is None else pytest.approx(curve))


def fx_module(name: str) -> tuple[int, dict[str, Any]]:
    modules = conversion._data()["fx"]["modules"]
    return next((k, m) for k, m in enumerate(modules) if m["serum1"] == name)


def load_fx(patch: bytearray, *names: str) -> None:
    for name in names:
        module = fx_module(name)[1]
        patch[module["present"]] = 1
        put(patch, module["enable"], 1.0)


def test_the_fx_loaded_cross_in_serums_order() -> None:
    patch, tables = patch_of(INIT)
    load_fx(patch, "Dist", "Fil")
    order = list(range(10))
    dist, fil = fx_module("Dist")[0], fx_module("Fil")[0]
    order[dist], order[fil] = order[fil], order[dist]  # Serum holds each module's position
    struct.pack_into("<10I", patch, conversion._data()["fx"]["order"], *order)
    doc, _ = converted(patch, tables)
    assert [fx["type"] for fx in doc["FXRack0"]["FX"]] == [8, 0]  # the filter, then the distortion


@pytest.mark.parametrize(
    ("order", "places"),
    [
        ([0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]),
        # Two modules at one place: the earlier one takes the place nobody holds.
        ([0, 0, 1, 2, 3, 4, 9, 6, 7, 8], [5, 0, 1, 2, 3, 4, 9, 6, 7, 8]),
        # A position past the rack, likewise.
        ([2466971648, 1, 9, 2, 5, 6, 4, 8, 7, 3], [0, 1, 9, 2, 5, 6, 4, 8, 7, 3]),
    ],
    ids=["in order", "a shared place", "past the rack"],
)
def test_fx_positions_are_repaired_as_the_importer_repairs_them(order: list[int], places: list[int]) -> None:
    assert conversion._positions(order) == places


def test_an_fx_module_serum_switched_off_crosses_switched_off() -> None:
    patch, tables = patch_of(INIT)
    load_fx(patch, "Dist")
    patch[fx_module("Dist")[1]["off"]] = 1
    doc, _ = converted(patch, tables)
    (dist,) = doc["FXRack0"]["FX"]
    assert dist["FXDistortion"]["plainParams"]["kParamEnable"] == 0.0


def test_a_mod_routing_into_an_fx_names_its_place_and_scales_its_output() -> None:
    patch, tables = patch_of(INIT)
    load_fx(patch, "Dist", "Fil")
    fx = conversion._data()["fx"]
    fil = fx_module("Fil")[0]
    destination = next(
        int(k) for k, t in fx["destinations"].items() if t["module"] == fil and t["param"] == "kParamFreq"
    )
    slot_record(patch, 0, 1, destination, 0.5)
    doc, _ = converted(patch, tables)
    slot = doc["ModSlot0"]
    assert (slot["destModuleTypeString"], slot["destModuleID"], slot["destModuleParamName"]) == (
        "FXFilter",
        1,
        "kParamFreq",
    )
    # The two filters' frequency ranges differ: the importer scales the slot's output by 160/171.
    assert slot["plainParams"]["kParamOut"] == pytest.approx(100 * 160 / 171)


def test_a_mod_routing_into_an_fx_not_loaded_still_loads_it() -> None:
    patch, tables = patch_of(INIT)
    fil = fx_module("Fil")[0]
    destination = next(int(k) for k, t in conversion._data()["fx"]["destinations"].items() if t["module"] == fil)
    slot_record(patch, 0, 1, destination, 0.5)
    doc, _ = converted(patch, tables)
    (module,) = doc["FXRack0"]["FX"]
    assert module["type"] == 8 and module["FXFilter"]["plainParams"]["kParamEnable"] == 0.0


def test_the_reverb_in_plate_mode_takes_its_decay_as_pre_delay() -> None:
    patch, tables = patch_of(INIT)
    load_fx(patch, "Rev")
    rev = fx_module("Rev")[1]
    put(patch, conversion._data()["versions"]["layouts"]["0.1631"]["settings"] + rev["mode"]["settings_at"], 0.0)
    doc, _ = converted(patch, tables)
    (module,) = doc["FXRack0"]["FX"]
    params = module["FXReverb"]["plainParams"]
    assert "kParamType" not in params and params["kParamPreDelay"] > 0


def fx_bindings(controller: bytes | None) -> dict[str, dict[str, int]]:
    assert controller is not None
    body = cbor2.loads(XferJson.parse(controller).decoded())
    assert (body["component"], body["product"]) == ("controller", "Serum2")
    return dict(body["FXRack0"]["proxyParams"])


def test_the_fx_controls_a_patch_loads_are_bound_to_fx_main_param_slots() -> None:
    patch, tables = patch_of(INIT)
    load_fx(patch, "Dist", "Cho", "Rev", "Fil")
    result = conversion.convert(chunk_of(patch, tables), lossy=True)
    doc = cbor2.loads(XferJson.parse(result.patch).decoded())
    place = {next(k for k in fx if k != "type"): n for n, fx in enumerate(doc["FXRack0"]["FX"])}
    assert fx_bindings(result.controller) == {
        "0": {"fxID": place["FXReverb"], "paramIndex": 1},
        "1": {"fxID": place["FXReverb"], "paramIndex": 3},
        "2": {"fxID": place["FXDistortion"], "paramIndex": 2},
        "3": {"fxID": place["FXChorus"], "paramIndex": 1},
        "4": {"fxID": place["FXFilter"], "paramIndex": 3},
        "5": {"fxID": place["FXFilter"], "paramIndex": 6},
    }
    assert result.controls is not None
    found = {name: result.controls(0, name) for name in ("Verb Wet", "Decay", "FX Fil Freq", "FX Fil Var")}
    assert {name: c.target_id for name, c in found.items() if c is not None} == {
        "Verb Wet": 17000000,
        "Decay": 17000001,
        "FX Fil Freq": 17000004,
        "FX Fil Var": 17000005,
    }
    fil_freq = found["FX Fil Freq"]
    assert fil_freq is not None and fil_freq.normalize is not None
    assert fil_freq.normalize(1.0) == pytest.approx(160 / 171)  # Serum 2's filter tops out lower
    assert result.controls(45, "Fil Cutoff") == conversion.serum_control(45, "Fil Cutoff")


def test_a_plate_reverbs_decay_is_not_bound_since_it_also_sets_pre_delay() -> None:
    result = conversion.convert((FIXTURES / "serum2" / "serum1-fx-uplifter.chunk").read_bytes(), lossy=True)
    assert fx_bindings(result.controller) == {"0": {"fxID": 2, "paramIndex": 1}}
    assert result.controls is not None and result.controls(0, "Decay") is None


def test_a_patch_with_no_fx_to_bind_keeps_the_plain_controller_and_map() -> None:
    result = conversion.convert(INIT, lossy=True)
    assert result.controller is None and result.controls is None


def lfo_block(k: int) -> int:
    blocks = conversion._data()["lfo_switches"]["blocks"]
    return int(blocks["first"]) + k * int(blocks["stride"])


def test_a_free_running_lfo_crosses_in_hz_and_seconds() -> None:
    blocks = conversion._data()["lfo_switches"]["blocks"]
    patch, tables = patch_of(INIT)
    patch[lfo_block(2) + blocks["free"]] = 1
    put(patch, control("LFO3 Rate")["offset"], 0.5)
    put(patch, control("LFO3 Delay")["offset"], 0.25)
    doc, _ = converted(patch, tables)
    lfo = doc["LFO2"]["plainParams"]
    # Serum shows 6.2 Hz and 1.0 s there.
    assert (lfo["kParamBeatSync"], lfo["kParamRate"], lfo["kParamDelay"]) == (0.0, pytest.approx(6.25), 1.0)
    assert "kParamBeatSync" not in doc["LFO0"]["plainParams"]  # each LFO keeps its own switch


def test_an_lfos_mode_and_shape_cross_from_its_block() -> None:
    blocks = conversion._data()["lfo_switches"]["blocks"]
    patch, tables = patch_of(INIT)
    at = lfo_block(0)
    patch[at + blocks["trig"]] = patch[at + blocks["env"]] = 1
    struct.pack_into("<i", patch, at + blocks["points"], 3)
    struct.pack_into("<4d", patch, at + blocks["x"], 0.0, 0.25, 1.0, 1.0)
    struct.pack_into("<4d", patch, at + blocks["y"], 1.0, 0.0, 0.5, 1.0)
    doc, _ = converted(patch, tables)
    lfo = doc["LFO0"]
    assert lfo["plainParams"]["kParamMode"] == "Envelope"
    assert (lfo["curveData"]["numPoints"], lfo["curveData"]["xVals"], lfo["curveData"]["yVals"]) == (
        3,
        [0.0, 0.25, 1.0, 1.0],
        [1.0, 0.0, 0.5, 1.0],
    )


def test_an_earlier_version_s_lfos_cross_from_its_flags_and_shared_arrays() -> None:
    flags = conversion._data()["lfo_switches"]["flags"]
    patch, tables = patch_of(INIT)
    put(patch, conversion._data()["versions"]["offset"], 0.1561)
    patch[flags["trig"]] = patch[flags["env"]] = 1  # LFO 1 an envelope
    patch[flags["points"]] = 2
    struct.pack_into("<3d", patch, flags["x"], 0.0, 0.5, 1.0)
    struct.pack_into("<3d", patch, flags["y"], 1.0, 0.0, 1.0)
    patch[flags["free"] + 1], patch[flags["trig"] + 1], patch[flags["env"] + 1] = 1, 0, 0  # LFO 2 free running
    put(patch, control("LFO2 Rate")["offset"], 0.5)
    doc, notices = converted(patch, tables)
    first, second = doc["LFO0"], doc["LFO1"]["plainParams"]
    assert first["plainParams"]["kParamMode"] == "Envelope"
    assert (first["curveData"]["numPoints"], first["curveData"]["xVals"], first["curveData"]["yVals"]) == (
        2,
        [0.0, 0.5, 1.0],
        [1.0, 0.0, 1.0],
    )
    assert (second["kParamBeatSync"], second["kParamRate"]) == (0.0, pytest.approx(6.25))
    assert any("LFO rise and delay, LFOs 5-8" in note for note in notices)


def test_wavetables_and_noise_cross_by_their_library_path() -> None:
    patch, tables = patch_of(INIT)
    layout = conversion._data()["wavetables"]
    patch[layout["a"] : layout["a"] + 40] = b"\\Analog\\Basic Shapes.wav".ljust(40, b"\0")
    patch[layout["noise"] : layout["noise"] + 40] = b"Organics\\Air Can.wav".ljust(40, b"\0")
    struct.pack_into("<2i", patch, conversion._EMBEDDED_SIZES, 0, 2048 * 4)  # only B's frame embedded now
    doc, _ = converted(patch, tables[2048 * 4 :])
    a = doc["Oscillator0"]["WTOsc0"]
    assert a["relativePathToWT"] == "/Analog/Basic Shapes.wav" and "embeddedWTData" not in a
    assert len(doc["Oscillator1"]["WTOsc1"]["embeddedWTData"]) == 2048
    assert doc["Oscillator3"]["NoiseOsc3"]["relativePathToNoiseSample"] == "Organics/Air Can.wav"


def test_what_is_not_carried_yet_is_named() -> None:
    patch, tables = patch_of(INIT)
    patch[conversion._data()["tuning"]] = 1
    put(patch, control("A Octave")["offset"], 0.55)  # between two of Serum's octave steps
    slot_record(patch, 0, 1, 9999, 0.5)  # a destination no Serum 2 control was joined to
    _, notices = converted(patch, tables)
    (not_carried,) = [note for note in notices if note.startswith("Not carried yet")]
    assert "the custom tuning" in not_carried
    assert "octave or semitone set between steps" in not_carried
    assert "1 mod routing(s) into a control not carried" in not_carried


def test_called_strictly_what_is_not_carried_is_refused() -> None:
    patch, tables = patch_of(INIT)
    patch[conversion._data()["tuning"]] = 1
    with pytest.raises(StateTransformError, match="Not carried yet"):
        conversion.convert(chunk_of(patch, tables))


def test_a_plan_reaches_serum_2_through_the_converter() -> None:
    found = CATALOG.converter("xfer.serum", "xfer.serum-2")
    assert found is not None and found.measured.annotation == "state: re-encode (hosted 2026-10-29)"


# -- Serum 1 -> Serum 2 automation, clip envelopes and mappings ----------------------


_S2_PARAMS = (
    Vst3Parameter(0, "Main Vol", 0, frozenset({"can_automate"}), 0.0, 1.0, 0.5),
    Vst3Parameter(7, "Pitch Bend", 0, frozenset({"can_automate"}), 0.0, 1.0, 0.5),
    Vst3Parameter(1000024, "A Unison", 15, frozenset({"can_automate"}), 1.0, 16.0, 1.0),
    Vst3Parameter(1000028, "A Uni Width", 0, frozenset({"can_automate"}), -100.0, 100.0, 100.0),
    Vst3Parameter(1001006, "B Coarse Pitch", 0, frozenset({"can_automate"}), -64.0, 64.0, 0.0),
    Vst3Parameter(2000000, "Filter 1 On", 1, frozenset({"can_automate"}), 0.0, 1.0, 0.0),
    Vst3Parameter(2000002, "Filter 1 Type", 107, frozenset({"can_automate"}), 0.0, 107.0, 0.0),
    Vst3Parameter(2000003, "Filter 1 Freq", 0, frozenset({"can_automate"}), 8.175798915643707, 22050.0, 425.012),
    Vst3Parameter(3000000, "Env 1 Attack", 0, frozenset({"can_automate"}), 0.0, 32.0, 0.0005),
    Vst3Parameter(4000000, "LFO 1 Rate", 0, frozenset({"can_automate"}), 0.0, 100.0, 6.25),
    Vst3Parameter(4008000, "LFO 9 Rate", 0, frozenset({"can_automate"}), 0.0, 100.0, 1.0),
    Vst3Parameter(6001000, "Mod 2 Amount", 0, frozenset({"can_automate"}), -100.0, 100.0, 0.0),
    Vst3Parameter(7000000, "Macro 1", 0, frozenset({"can_automate"}), 0.0, 100.0, 0.0),
    Vst3Parameter(17000000, "FX Main Param 1", 0, frozenset({"can_automate"}), 0.0, 1.0, 0.0),
)


def _s2_parameters(uid_fields: tuple[int, int, int, int]) -> tuple[Vst3Parameter, ...]:
    return _S2_PARAMS


def _s2_plain(uid_fields: tuple[int, int, int, int], asked: Mapping[int, Sequence[float]]) -> dict[int, list[float]]:
    """Measured Serum 2 normalizedParamToPlain curves for the fixture parameters above."""
    curves: dict[int, Callable[[float], float]] = {
        0: lambda u: u,
        7: lambda u: u,
        1000024: lambda u: round(u * 15) + 1.0,
        1000028: lambda u: u * 200.0 - 100.0,
        1001006: lambda u: u * 128.0 - 64.0,
        2000000: lambda u: 1.0 if u >= 0.5 else 0.0,
        2000002: lambda u: float(round(u * 107)),
        2000003: lambda u: 8.175798915643707 * math.pow(22050.0 / 8.175798915643707, u),
        3000000: lambda u: 32.0 * math.pow(u, 5),
        4000000: lambda u: 100.0 * math.pow(u, 4),
        4008000: lambda u: 100.0 * math.pow(u, 4),
        6001000: lambda u: u * 200.0 - 100.0,
        7000000: lambda u: u * 100.0,
        17000000: lambda u: u,
    }
    return {pid: [curves[pid](v) for v in vals] for pid, vals in asked.items()}


def _serum_device(
    assigned: Sequence[tuple[int, int, str, float]],
    *,
    envelopes: Mapping[int, Sequence[float]] | None = None,
    modulations: Mapping[int, Sequence[float]] | None = None,
    midi_slots: Sequence[int] = (),
    chunk: bytes = INIT,
) -> tuple[ET.Element, PluginDevice, dict[int, str], dict[int, str]]:
    """A Serum 1 VST2 device in a Live 11.3 set with configured slots, envelopes, modulations and MIDI mappings."""
    root = skeleton("11.3.42")
    device = serum_as(root, "Serum", SERUM_FX_ID_VALUE, chunk)
    assert device.owner is not None and device.ordinal is not None
    plist = list(get_element(device.owner, "ParameterList"))
    auto_targets: dict[int, str] = {}
    mod_targets: dict[int, str] = {}
    for pos, param_id, name, manual in assigned:
        slot = plist[pos]
        get_element(slot, "ParameterId").set("Value", str(param_id))
        get_element(slot, "VisualIndex").set("Value", str(pos))
        get_element(slot, "ParameterName").set("Value", name)
        get_element(slot, "ParameterValue.Manual").set("Value", str(manual))
    for pos, vals in (envelopes or {}).items():
        target = get_element(plist[pos], "ParameterValue.AutomationTarget").attrib["Id"]
        auto_targets[pos] = target
        env = ET.SubElement(ET.SubElement(root, "Envelopes"), "AutomationEnvelope")
        ET.SubElement(ET.SubElement(env, "EnvelopeTarget"), "PointeeId", Value=target)
        evs = ET.SubElement(ET.SubElement(env, "Automation"), "Events")
        for t, v in enumerate(vals):
            ET.SubElement(evs, "FloatEvent", Time=str(t), Value=str(v))
    for pos, vals in (modulations or {}).items():
        target = get_element(plist[pos], "ParameterValue.ModulationTarget").attrib["Id"]
        mod_targets[pos] = target
        env = ET.SubElement(ET.SubElement(root, "Envelopes"), "ClipEnvelope")
        ET.SubElement(ET.SubElement(env, "EnvelopeTarget"), "PointeeId", Value=target)
        evs = ET.SubElement(ET.SubElement(env, "Automation"), "Events")
        for t, v in enumerate(vals):
            ET.SubElement(evs, "FloatEvent", Time=str(t), Value=str(v))
    for pos in midi_slots:
        ET.SubElement(get_element(plist[pos], "ParameterValue"), "KeyMidi")
    return root, PluginDevices(root)[device.ordinal], auto_targets, mod_targets


def _events(root: ET.Element, target: str) -> list[float]:
    return [
        float(ev.get("Value", ""))
        for env in root.iter()
        if env.tag in ("AutomationEnvelope", "ClipEnvelope")
        and get_element(env, "EnvelopeTarget.PointeeId", attribute="Value") == target
        for ev in env.iter("FloatEvent")
    ]


def _upgrade(device: PluginDevice) -> Any:
    source = CATALOG.by_map_id("xfer.serum")
    target = CATALOG.by_map_id("xfer.serum-2")
    conv = CATALOG.converter("xfer.serum", "xfer.serum-2")
    assert source is not None and target is not None and conv is not None
    return as_plugin(device, conv, source, target, PluginKind.VST3, parameters=_s2_parameters, plain_values=_s2_plain)


def test_serum_to_serum_2_keeps_automation_mappings_and_renamed_macro_1() -> None:
    root, device, auto, _ = _serum_device(
        [
            (0, 45, "Fil Cutoff", 0.5),
            (1, 35, "Env1 Atk", 0.5),
            (2, 61, "LFO1 Rate", 0.5),
            (3, 182, "Mod 2 amt", 0.75),
            (4, 218, "BP FILTER", 0.25),
            (5, 227, "Pitch Bend", 0.5),
        ],
        envelopes={0: (0.0, 0.5, 1.0), 3: (0.0, 0.5, 1.0), 4: (0.0, 0.75, 1.0)},
        midi_slots=[4],
    )
    answer = _upgrade(device)
    assert not any("removed" in w for w in answer.warnings)
    write(device, answer)

    assert device.owner is not None
    plist = list(get_element(device.owner, "ParameterList"))
    assert get_element(plist[0], "ParameterId", attribute="Value") == "2000003"
    assert get_element(plist[0], "ParameterName", attribute="Value") == "Filter 1 Freq"
    assert _events(root, auto[0]) == pytest.approx([8.175798915643707, 424.589644, 22050.0], rel=1e-4)

    assert get_element(plist[1], "ParameterId", attribute="Value") == "3000000"
    assert float(get_element(plist[1], "ParameterValue.Manual", attribute="Value")) == pytest.approx(1.0)

    assert get_element(plist[2], "ParameterId", attribute="Value") == "4000000"
    assert float(get_element(plist[2], "ParameterValue.Manual", attribute="Value")) == pytest.approx(6.25)

    assert get_element(plist[3], "ParameterId", attribute="Value") == "6001000"
    assert _events(root, auto[3]) == pytest.approx([-100.0, 0.0, 100.0])

    # Renamed Macro 1 ("BP FILTER" at Serum 1 id 218) maps to Serum 2 Macro 1 and keeps its KeyMidi mapping.
    assert get_element(plist[4], "ParameterId", attribute="Value") == "7000000"
    assert plist[4].find("ParameterValue/KeyMidi") is not None
    assert _events(root, auto[4]) == pytest.approx([0.0, 75.0, 100.0])

    assert get_element(plist[5], "ParameterId", attribute="Value") == "7"


def test_serum_to_serum_2_applies_non_identity_normalized_curves() -> None:
    root, device, auto, _ = _serum_device(
        [
            (0, 0, "MasterVol", 0.5),
            (1, 21, "A Uni LR", 0.0),
            (2, 216, "Filter On", 0.25),
            (3, 44, "Fil Type", 1.0),
            (4, 15, "A Unison", 0.75),
            (5, 199, "Chaos1 Rate", 0.5),
        ],
        envelopes={0: (0.0, 0.5, 1.0), 1: (0.0, 0.5, 1.0), 5: (0.0, 0.5, 1.0)},
    )
    answer = _upgrade(device)
    write(device, answer)

    assert device.owner is not None
    plist = list(get_element(device.owner, "ParameterList"))
    assert _events(root, auto[0]) == pytest.approx([0.0, 0.9242007 * (0.5**1.5), 0.9242007], rel=1e-5)
    assert _events(root, auto[1]) == pytest.approx([0.0, 50.0, 100.0])
    assert float(get_element(plist[2], "ParameterValue.Manual", attribute="Value")) == 0.0
    assert float(get_element(plist[3], "ParameterValue.Manual", attribute="Value")) == 95.0
    assert float(get_element(plist[4], "ParameterValue.Manual", attribute="Value")) == 12.0
    assert _events(root, auto[5]) == pytest.approx([0.0, 100.0 * (0.5**5), 100.0], rel=1e-5)


def test_serum_to_serum_2_clip_modulation_and_unmapped_fx_controls() -> None:
    root, device, _, mod = _serum_device(
        [
            (0, 23, "B CoarsePit", 0.5),
            (1, 45, "Fil Cutoff", 0.5),
            (2, 21, "A Uni LR", 0.5),
            (3, 81, "Verb Wet", 0.3),
        ],
        envelopes={3: (0.2, 0.8)},
        modulations={0: (-0.5, 0.25), 1: (0.5,), 2: (0.5,)},
    )
    answer = _upgrade(device)
    assert any("Verb Wet removed: no mapped control in the target VST3" in w for w in answer.warnings)
    assert any(
        "Filter 1 Freq, A Uni Width removed: the target does not scale it as the original did" in w
        for w in answer.warnings
    )
    write(device, answer)

    # Linear full-range B CoarsePit keeps its clip modulation verbatim; curved Filter 1 Freq
    # and half-range A Uni Width drop it.
    assert _events(root, mod[0]) == pytest.approx([-0.5, 0.25])
    pointees = {pt.get("Value") for pt in root.iter("PointeeId")}
    assert mod[1] not in pointees and mod[2] not in pointees


def test_serum_to_serum_2_keeps_a_loaded_reverbs_automation_on_its_fx_slot() -> None:
    patch, tables = patch_of(INIT)
    load_fx(patch, "Rev")
    root, device, auto, _ = _serum_device(
        [(0, 81, "Verb Wet", 0.3)], envelopes={0: (0.2, 0.8)}, chunk=chunk_of(patch, tables)
    )
    answer = _upgrade(device)
    assert not any("Verb Wet" in w for w in answer.warnings)
    write(device, answer)

    assert device.owner is not None
    (slot, *_) = get_element(device.owner, "ParameterList")
    assert get_element(slot, "ParameterId", attribute="Value") == "17000000"
    assert _events(root, auto[0]) == pytest.approx([0.2, 0.8])
    assert fx_bindings(device.saved_state.controller) == {
        "0": {"fxID": 0, "paramIndex": 1},
        "1": {"fxID": 0, "paramIndex": 3},  # a hall reverb binds its decay too
    }


@pytest.mark.skipif(
    sys.platform != "darwin" or not pathlib.Path("/Library/Audio/Plug-Ins/VST3/Serum2.vst3").exists(),
    reason="requires Serum2.vst3 installed on macOS",
)
def test_serum_to_serum_2_against_installed_serum_2_vst3() -> None:
    module = pathlib.Path("/Library/Audio/Plug-Ins/VST3/Serum2.vst3")
    raw = host_read(module, SERUM_2_VST3.uid_fields)
    installed = tuple(map(vst3_parameter, raw))

    def params(uid_fields: tuple[int, int, int, int]) -> tuple[Vst3Parameter, ...]:
        return installed

    def plain(uid_fields: tuple[int, int, int, int], asked: Mapping[int, Sequence[float]]) -> dict[int, list[float]]:
        return host_plain(module, uid_fields, {k: list(v) for k, v in asked.items()})

    root, device, auto, _ = _serum_device(
        [(0, 45, "Fil Cutoff", 0.5), (1, 218, "BP FILTER", 0.75), (2, 182, "Mod 2 amt", 0.75)],
        envelopes={0: (0.5,), 1: (0.75,), 2: (0.75,)},
    )
    source = CATALOG.by_map_id("xfer.serum")
    target = CATALOG.by_map_id("xfer.serum-2")
    conv = CATALOG.converter("xfer.serum", "xfer.serum-2")
    assert source is not None and target is not None and conv is not None
    answer = as_plugin(device, conv, source, target, PluginKind.VST3, parameters=params, plain_values=plain)
    write(device, answer)

    assert _events(root, auto[0]) == pytest.approx([425.011985], rel=1e-4)
    assert _events(root, auto[1]) == pytest.approx([75.0])
    assert _events(root, auto[2]) == pytest.approx([50.0])
