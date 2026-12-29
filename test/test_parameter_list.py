"""Live's own list of a plugin's parameters: recognising it, and rebuilding it for the VST3 a device becomes."""

from __future__ import annotations

import struct
from collections.abc import Mapping, Sequence
from xml.etree import ElementTree as ET

import pytest
from conftest import serum_as, skeleton

from abletoolz.elements import get_element
from abletoolz.formats import hex_text
from abletoolz.plugins.container.device import PluginDevice, PluginDevices
from abletoolz.plugins.container.parameter_list import UNASSIGNED_VISUAL_INDEX
from abletoolz.plugins.container.rewritable import control_losses
from abletoolz.plugins.conversion import as_format, write
from abletoolz.plugins.identity.ids import PluginKind
from abletoolz.plugins.identity.vst3_host import class_id
from abletoolz.plugins.identity.vst3_parameters import (
    ParameterSource,
    Vst3Parameter,
    live_list,
    no_parameters,
    no_plain_values,
)
from abletoolz.plugins.state.all_plugins import CATALOG
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.fxbk import LegacyBank
from abletoolz.plugins.state.plugin_map import PluginMap

PRO_C_2_ID = 1178808944
PRO_C_2_PARAMETERS = 46


def parameter(index: int, title: str, *flags: str, low: float = 0.0, high: float = 1.0) -> Vst3Parameter:
    return Vst3Parameter(index, title, 0, frozenset(flags), low, high, low)


def test_live_lists_no_more_parameters_than_a_device_has_slots() -> None:
    parameters = tuple(parameter(index, f"p{index}", "can_automate") for index in range(200))
    assert len(live_list(parameters)) == 128


def test_a_set_class_id_is_the_factorys_class_id() -> None:
    """Pro-C 2's factory names e315f479...; its devices store these four fields."""
    assert class_id((2046039523, -924366841, -1386372145, 1881470488)).hex() == "e315f479e7c80748ad5da3cf7024f618"


# -- a real device out of a skeleton set ---------------------------------------


def pro_c_2_device(listed: int, *, visual_offset: int = 0) -> tuple[ET.Element, PluginDevice]:
    """The skeleton's VST2 device made a Pro-C 2, its first ``listed`` slots naming parameters 0 on."""
    root = skeleton("11.3.42")
    bank = LegacyBank("Glue", tuple(0.5 for _ in range(PRO_C_2_PARAMETERS))).encode()
    device = serum_as(root, "FabFilter Pro-C 2", PRO_C_2_ID, bank)
    assert device.owner is not None and device.ordinal is not None
    for position, slot in enumerate(get_element(device.owner, "ParameterList")):
        if position < listed:
            get_element(slot, "ParameterId").set("Value", str(position))
            get_element(slot, "VisualIndex").set("Value", str(position + visual_offset))
            get_element(slot, "ParameterName").set("Value", f"VST2 parameter {position}")
    # Read again: a document's controls are read once, and the slots just changed.
    return root, PluginDevices(root)[device.ordinal]


def slots(device: PluginDevice) -> list[ET.Element]:
    assert device.owner is not None
    return list(get_element(device.owner, "ParameterList"))


def pro_c_2() -> PluginMap:
    (plugin_map,) = CATALOG.named("FabFilter Pro-C 2")
    return plugin_map


def as_pro_c_2_vst3(device: PluginDevice, parameters: ParameterSource) -> None:
    """Rewrite ``device`` as Pro-C 2's VST3, the way a plan's format target does."""
    write(device, as_format(device, pro_c_2(), PluginKind.VST3, parameters=parameters))


@pytest.mark.parametrize(
    ("listed", "visual_offset", "losses"),
    [
        pytest.param(PRO_C_2_PARAMETERS, 0, (), id="live's own list"),
        pytest.param(3, 1, ("the list of its controls arranged in Live was replaced",), id="a list someone arranged"),
        pytest.param(0, 0, (), id="no list at all"),
    ],
)
def test_only_a_list_someone_arranged_is_a_loss(listed: int, visual_offset: int, losses: tuple[str, ...]) -> None:
    """Slot ``i`` naming parameter ``i`` at position ``i`` is the list nobody chose; anything else is a choice."""
    _root, device = pro_c_2_device(listed, visual_offset=visual_offset)
    assert control_losses(device) == losses


VST3_LIST = (
    parameter(0, "Style", "can_automate", high=7.0),
    parameter(1, "Threshold", "can_automate", low=-60.0, high=0.0),
    parameter(9, "Oversampling"),
    parameter(42, "Lookahead Enabled", "can_automate"),
    parameter(1073741824, "Host Bypass", "can_automate", "bypass"),
    parameter(1073741959, "MIDI CC", "can_automate", "program_change"),
)


def installed(uid_fields: tuple[int, int, int, int]) -> tuple[Vst3Parameter, ...]:
    """This machine's Pro-C 2 VST3, as the plugin would describe its parameters."""
    return VST3_LIST


def test_a_device_with_live_s_list_crosses_with_the_list_live_makes_for_the_vst3() -> None:
    """Live lists the automatable parameters without the bypass, in the plugin's order.

    Measured on Pro-C 2, Pro-L 2 and Pro-G: Pro-L 2's Style (not automatable) is
    left out, and so is Host Bypass. Every slot past the list names nothing.
    """
    _root, device = pro_c_2_device(PRO_C_2_PARAMETERS)
    owner = device.owner
    assert owner is not None
    targets_before = [get_element(slot, "ParameterValue.AutomationTarget").attrib["Id"] for slot in slots(device)]
    as_pro_c_2_vst3(device, installed)

    assert owner.find("PluginDesc/Vst3PluginInfo") is not None
    after = list(get_element(owner, "ParameterList"))
    named = [
        (get_element(slot, "ParameterId", attribute="Value"), get_element(slot, "ParameterName", attribute="Value"))
        for slot in after[:4]
    ]
    assert named == [("0", "Style"), ("1", "Threshold"), ("42", "Lookahead Enabled"), ("1073741959", "MIDI CC")]
    assert get_element(after[1], "ParameterValue.MidiControllerRange.Min", attribute="Value") == "-60"
    assert get_element(after[0], "LastUserRange.Last", attribute="Value") == "7"
    assert all(get_element(slot, "ParameterId", attribute="Value") == "-1" for slot in after[4:])
    unassigned = str(UNASSIGNED_VISUAL_INDEX)
    assert all(get_element(slot, "VisualIndex", attribute="Value") == unassigned for slot in after[4:])
    # Each slot keeps its own target ids, so nothing elsewhere in the set changes meaning.
    assert [get_element(slot, "ParameterValue.AutomationTarget").attrib["Id"] for slot in after] == targets_before


def test_a_device_whose_vst3_cannot_be_read_converts_with_its_list_left_empty() -> None:
    _root, device = pro_c_2_device(PRO_C_2_PARAMETERS)
    answer = as_format(device, pro_c_2(), PluginKind.VST3, parameters=no_parameters)
    assert answer.warnings == ("its list of controls in Live was left empty: the VST3 could not be read here",)
    write(device, answer)
    assert all(get_element(slot, "ParameterId", attribute="Value") == "-1" for slot in slots(device))


def test_a_bank_still_has_to_be_the_plugins_own() -> None:
    """The list is rebuilt only after the patch itself crosses; a bank of the wrong size refuses first."""
    _root, device = pro_c_2_device(PRO_C_2_PARAMETERS)
    preset = get_element(device.info, "Preset.VstPreset")
    get_element(preset, "Buffer").text = hex_text.encode(b"Glue".ljust(28, b"\x00") + struct.pack("<9f", *[0.5] * 9), 1)
    with pytest.raises(StateTransformError, match="no recorded layout"):
        as_pro_c_2_vst3(device, installed)


def test_slots_without_a_last_user_range_still_take_the_list() -> None:
    """Most Live 10 and 11 slots have no LastUserRange; Live 12's do."""
    _root, device = pro_c_2_device(PRO_C_2_PARAMETERS)
    owner = device.owner
    assert owner is not None
    for slot in slots(device):
        last = slot.find("LastUserRange")
        if last is not None:
            slot.remove(last)
    as_pro_c_2_vst3(device, installed)
    assert get_element(get_element(owner, "ParameterList")[1], "ParameterId", attribute="Value") == "1"


def test_slots_live_9_0_wrote_without_a_name_take_the_list_named_first() -> None:
    """Live 9.0 sometimes writes a slot with no ParameterName; every later Live writes it as the slot's first member."""
    _root, device = pro_c_2_device(PRO_C_2_PARAMETERS)
    owner = device.owner
    assert owner is not None
    for slot in slots(device):
        slot.remove(get_element(slot, "ParameterName"))
    as_pro_c_2_vst3(device, installed)
    first = get_element(owner, "ParameterList")[1]
    assert first[0].tag == "ParameterName" and first[0].get("Value")
    assert get_element(first, "ParameterId", attribute="Value") == "1"


def test_a_slot_missing_what_live_always_writes_leaves_the_device_untouched() -> None:
    _root, device = pro_c_2_device(PRO_C_2_PARAMETERS)
    value = get_element(slots(device)[0], "ParameterValue")
    value.remove(get_element(value, "MidiControllerRange"))
    assert device.owner is not None
    before = ET.tostring(device.owner)
    with pytest.raises(StateTransformError, match="no slot layout"):
        as_pro_c_2_vst3(device, installed)
    assert ET.tostring(device.owner) == before


# -- keeping the controls something uses --------------------------------------


def automate(
    root: ET.Element, device: PluginDevice, position: int, values: Sequence[float], *, modulation: bool = False
) -> str:
    """An arrangement envelope over slot ``position`` with ``values``, or a clip's modulation envelope; answers
    the slot's target id it points at."""
    kind = "ModulationTarget" if modulation else "AutomationTarget"
    target = get_element(slots(device)[position], f"ParameterValue.{kind}").attrib["Id"]
    envelope = ET.SubElement(ET.SubElement(root, "Envelopes"), "ClipEnvelope" if modulation else "AutomationEnvelope")
    ET.SubElement(ET.SubElement(envelope, "EnvelopeTarget"), "PointeeId", Value=target)
    events = ET.SubElement(ET.SubElement(envelope, "Automation"), "Events")
    for time, value in enumerate(values):
        ET.SubElement(events, "FloatEvent", Time=str(time), Value=str(value))
    return target


def named(device: PluginDevice, names: Mapping[int, str]) -> PluginDevice:
    """``device`` with these slots renamed, read again so its controls read as they are now."""
    for position, name in names.items():
        get_element(slots(device)[position], "ParameterName").set("Value", name)
    assert device.document is not None and device.ordinal is not None
    return PluginDevices(device.document.root)[device.ordinal]


def in_decibels(uid_fields: tuple[int, int, int, int], values: Mapping[int, Sequence[float]]) -> dict[int, list[float]]:
    """A VST3 that works in -60 to 0, as the plugin would convert from 0 to 1."""
    return {parameter: [value * 60 - 60 for value in listed] for parameter, listed in values.items()}


def events(root: ET.Element, target: str) -> list[str]:
    return [
        event.get("Value", "")
        for envelope in root.iter()
        if envelope.tag in ("AutomationEnvelope", "ClipEnvelope")
        and get_element(envelope, "EnvelopeTarget.PointeeId", attribute="Value") == target
        for event in envelope.iter("FloatEvent")
    ]


def test_automation_moves_with_its_control_into_the_list_live_makes_converted_by_the_plugin() -> None:
    """The VST3 lists Threshold second; slot 6 named it, so slot 2 takes its target, its mapping and its values."""
    root, device = pro_c_2_device(PRO_C_2_PARAMETERS)
    target = automate(root, device, 5, (0.0, 0.5, 1.0))
    ET.SubElement(get_element(slots(device)[5], "ParameterValue"), "KeyMidi")
    device = named(device, {5: "Threshold"})
    ids_before = sorted(get_element(slot, "ParameterValue.AutomationTarget").attrib["Id"] for slot in slots(device))

    answer = as_format(device, pro_c_2(), PluginKind.VST3, parameters=installed, plain_values=in_decibels)
    assert answer.warnings == ()
    write(device, answer)

    after = slots(device)
    assert get_element(after[1], "ParameterValue.AutomationTarget").attrib["Id"] == target
    assert get_element(after[1], "ParameterName", attribute="Value") == "Threshold"
    assert after[1].find("ParameterValue/KeyMidi") is not None
    assert [
        get_element(after[1], f"ParameterValue.MidiControllerRange.{end}", attribute="Value") for end in ("Min", "Max")
    ] == ["-60", "0"]
    assert events(root, target) == ["-60", "-30", "0"]
    assert sorted(get_element(slot, "ParameterValue.AutomationTarget").attrib["Id"] for slot in after) == ids_before


def test_automation_of_a_control_the_vst3_neither_names_nor_numbers_is_removed_and_said() -> None:
    root, device = pro_c_2_device(PRO_C_2_PARAMETERS)
    target = automate(root, device, 3, (0.5,))
    device = named(device, {})

    answer = as_format(device, pro_c_2(), PluginKind.VST3, parameters=installed, plain_values=in_decibels)
    assert answer.warnings == (
        "the automation and mappings of VST2 parameter 3 removed: the VST3 has no one control of that name",
    )
    write(device, answer)
    assert target not in {pointee.get("Value") for pointee in root.iter("PointeeId")}


def test_a_device_with_nothing_to_compare_goes_by_how_its_plugin_is_measured_to_number_controls() -> None:
    """No slot names a VST3 parameter, so Pro-C 2's measured numbering finds slot 1 as Threshold."""
    root, device = pro_c_2_device(PRO_C_2_PARAMETERS)
    target = automate(root, device, 1, (0.5,))
    device = named(device, {})

    answer = as_format(device, pro_c_2(), PluginKind.VST3, parameters=installed, plain_values=in_decibels)
    assert answer.warnings == ()
    write(device, answer)
    assert events(root, target) == ["-30"]


def test_a_list_arranged_in_live_keeps_its_order_and_loses_only_what_the_vst3_does_not_name() -> None:
    _root, device = pro_c_2_device(3, visual_offset=1)
    device = named(device, {0: "Threshold", 2: "Style"})

    answer = as_format(device, pro_c_2(), PluginKind.VST3, parameters=installed, plain_values=in_decibels)
    assert answer.warnings == (
        "VST2 parameter 1 left the list of its controls arranged in Live: the VST3 has no one control so named",
    )
    write(device, answer)
    after = slots(device)
    kept = [
        (get_element(slot, "ParameterId", attribute="Value"), get_element(slot, "VisualIndex", attribute="Value"))
        for slot in after[:3]
    ]
    assert kept == [("1", "1"), ("-1", str(UNASSIGNED_VISUAL_INDEX)), ("0", "3")]
    assert get_element(after[0], "ParameterValue.MidiControllerRange.Min", attribute="Value") == "-60"


def test_values_the_plugin_will_not_convert_leave_the_device_untouched() -> None:
    root, device = pro_c_2_device(PRO_C_2_PARAMETERS)
    automate(root, device, 1, (0.5,))
    device = named(device, {1: "Threshold"})
    answer = as_format(device, pro_c_2(), PluginKind.VST3, parameters=installed, plain_values=no_plain_values)
    before = ET.tostring(root)
    with pytest.raises(ValueError, match="convert automation values"):
        write(device, answer)
    assert ET.tostring(root) == before


def test_clip_modulation_stays_unchanged_on_a_control_the_vst3_scales_evenly() -> None:
    """Live stores modulation as a fraction of the control's range, which an even scale leaves meaning the same."""
    root, device = pro_c_2_device(PRO_C_2_PARAMETERS)
    target = automate(root, device, 5, (-0.5, 0.25), modulation=True)
    device = named(device, {5: "Threshold"})

    answer = as_format(device, pro_c_2(), PluginKind.VST3, parameters=installed, plain_values=in_decibels)
    assert answer.warnings == ()
    write(device, answer)
    assert get_element(slots(device)[1], "ParameterValue.ModulationTarget").attrib["Id"] == target
    assert events(root, target) == ["-0.5", "0.25"]


def in_hertz(uid_fields: tuple[int, int, int, int], values: Mapping[int, Sequence[float]]) -> dict[int, list[float]]:
    """A VST3 whose cutoff rises from 20 Hz to 20 kHz along a curve."""
    return {parameter: [20 * 1000**value for value in listed] for parameter, listed in values.items()}


def test_clip_modulation_on_a_control_the_vst3_scales_along_a_curve_is_removed_and_said() -> None:
    root, device = pro_c_2_device(PRO_C_2_PARAMETERS)
    target = automate(root, device, 5, (0.5,), modulation=True)
    device = named(device, {5: "Threshold"})

    answer = as_format(device, pro_c_2(), PluginKind.VST3, parameters=installed, plain_values=in_hertz)
    assert answer.warnings == ("the clip modulation of Threshold removed: the VST3 does not scale it evenly",)
    write(device, answer)
    assert target not in {pointee.get("Value") for pointee in root.iter("PointeeId")}


def test_a_control_renamed_in_the_patch_is_found_by_its_number_when_the_device_numbers_as_the_vst3_does() -> None:
    """Threshold sits at its VST3 id, so slot 1 renamed BP FILTER, as a Serum macro is, is still parameter 0."""
    root, device = pro_c_2_device(PRO_C_2_PARAMETERS)
    target = automate(root, device, 0, (0.5,))
    device = named(device, {0: "BP FILTER", 1: "Threshold"})

    answer = as_format(device, pro_c_2(), PluginKind.VST3, parameters=installed, plain_values=in_decibels)
    assert answer.warnings == ()
    write(device, answer)
    (slot,) = [
        slot for slot in slots(device) if get_element(slot, "ParameterValue.AutomationTarget").attrib["Id"] == target
    ]
    assert get_element(slot, "ParameterName", attribute="Value") == "Style"


def test_a_renamed_control_is_removed_when_the_device_numbers_its_controls_unlike_the_vst3() -> None:
    root, device = pro_c_2_device(PRO_C_2_PARAMETERS)
    automate(root, device, 0, (0.5,))
    device = named(device, {0: "BP FILTER", 5: "Threshold"})

    answer = as_format(device, pro_c_2(), PluginKind.VST3, parameters=installed, plain_values=in_decibels)
    assert answer.warnings == (
        "the automation and mappings of BP FILTER removed: the VST3 has no one control of that name",
    )


def test_a_slot_naming_nothing_says_nothing_about_how_the_device_numbers_its_controls() -> None:
    """Live leaves an unassigned slot its last name; only slots naming a parameter count as evidence."""
    root, device = pro_c_2_device(1, visual_offset=1)
    target = automate(root, device, 0, (0.5,))
    get_element(slots(device)[0], "ParameterId").set("Value", "1")
    device = named(device, {0: "BP FILTER", 5: "Threshold"})

    answer = as_format(device, pro_c_2(), PluginKind.VST3, parameters=installed, plain_values=in_decibels)
    assert answer.warnings == ()
    write(device, answer)
    assert events(root, target) == ["-30"]
