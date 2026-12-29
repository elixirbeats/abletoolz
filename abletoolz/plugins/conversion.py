"""What a plugin device becomes, and writing it.

A device becomes something in one of two ways, and never a third (ADR 0001).
Within its format it is edited in place: an :class:`Edit` names the fields of
its info element that change -- the file it points at, its name, its unique id,
its program counts -- and nothing else is touched. Across formats it is rebuilt:
a :class:`Rebuild` is everything the device is and holds afterwards -- the
format, the identity, the saved state, and Live's list of its parameters when
it carries one. Whatever decides what a device becomes -- a plan's routes, a
recovery route -- answers a refusal or one of the two (:data:`Answer`), and
:func:`write` writes it.

A device whose plugin abletoolz has mapped needs no rule: its plugin map knows
its identity in every format and how its patch crosses, and :func:`as_format`
works out the rebuild that uses it. Turning it into another mapped plugin is
:func:`as_plugin`: the source plugin's map lifts its patch, the converter
converts it, and the target plugin's map writes it. Both work the result out
without touching the device.

Another format or plugin numbers its controls differently, so a rebuilt device
keeps no link to them: every automation and clip envelope pointing at its
controls is removed, and its list of controls -- with the MIDI and macro
mappings it holds -- becomes the list Live would make for an installed target
VST3, or an empty one. Each of these costs is a warning on the answer
(:func:`~abletoolz.plugins.container.rewritable.control_losses`), and nothing
is removed until everything that could fail has been worked out.

The one exception is a VST2 device becoming the same plugin's installed VST3
(:func:`as_format`). Each control something uses -- automation, a clip
envelope, a MIDI mapping -- is found in the VST3 by its name and keeps its
links: the slot naming it keeps its target ids and mappings, and every value
the set holds for it is converted by the plugin itself, from the VST2's 0 to 1
into the VST3's own units, which is how Live stores a VST3's. A list arranged
in Live keeps its arrangement, control by control. Measured 2026-11-03 for
every mapped plugin installed here in both formats, read off what each format
displays for the same normalized values: Arturia's V collection, FabFilter,
Kilohearts, Tupe 3, Texture, Serato Sample, Battery 4 and Serum mean the same
setting by the same value. Valhalla's VST3 displays no value, so it is unmeasured.
Clip modulation is no value of the control but a fraction of its range, -1 to
1, whatever its units (measured 2026-11-04 on Live's own Arpeggiator Gate, in
percent); it stays unchanged on a control the VST3 scales evenly and is
removed from one it scales along a curve.
"""

from __future__ import annotations

import collections
import copy
import dataclasses
import functools
import pathlib
from collections.abc import Callable, Mapping, Sequence
from xml.etree import ElementTree as ET

from abletoolz.elements import drop_envelopes, get_element, remove_children
from abletoolz.live_set.xml_edit import number_value
from abletoolz.plugins.container.device import PluginDevice, PluginDevices, SavedState
from abletoolz.plugins.container.parameter_list import (
    UNASSIGNED,
    UNASSIGNED_VISUAL_INDEX,
    as_vst_slots,
    fill_slot,
    is_automatic,
    set_target_ids,
    target_ids,
    unassign,
    write_live_list,
)
from abletoolz.plugins.container.rewritable import control_losses, refuse_stub
from abletoolz.plugins.identity.ids import AuId, Identity, PluginKind, Vst2Id, Vst3Id, stored_id
from abletoolz.plugins.identity.vst2_records import Vst2Source, no_vst2_records
from abletoolz.plugins.identity.vst3_parameters import (
    ParameterSource,
    PlainValues,
    Vst3Parameter,
    live_list,
    no_plain_values,
)
from abletoolz.plugins.state.catalog import ControlMap, Converter
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.plugin_map import FormatState, PluginMap
from abletoolz.schema import Attr, Tag, path


@dataclasses.dataclass(frozen=True, slots=True)
class Edit:
    """A device's own info element, changed field by field in its own format.

    ``path`` and ``name`` are the plugin file the device points at and the
    name it shows. ``unique_id`` and ``programs``, when given, go in both the
    host's record and the saved state's own record of the plugin. ``forget_controls``
    says the file is another plugin, so links to the device's controls go as
    for a :class:`Rebuild`; ``warnings`` says what that costs.
    """

    path: pathlib.Path
    name: str
    unique_id: int | None = None
    programs: int | None = None
    forget_controls: bool = False
    warnings: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True, slots=True)
class Kept:
    """A control that keeps its links: the slot naming it, the slot it ends up in, its VST3 parameter, whether its
    clip modulation stays too, and an optional source-to-target normalized value curve."""

    source: int
    position: int
    parameter: Vst3Parameter
    modulation: bool = False
    normalize: Callable[[float], float] | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class Keeping:
    """Which controls in use keep their links, whether the list stays as arranged, and what converts the values.

    ``plain_values`` turns normalized values of the target VST3's parameters into its own units.
    """

    kept: tuple[Kept, ...]
    in_place: bool
    plain_values: Callable[[Mapping[int, Sequence[float]]], dict[int, list[float]]]


@dataclasses.dataclass(frozen=True, slots=True)
class Rebuild:
    """A device rebuilt as another format: what it is and holds afterwards.

    ``live_list`` is the device's list of controls afterwards: the one Live
    would make for the target VST3, or empty. ``keeping``, when given, says
    which controls keep their links. ``warnings`` says what the rebuild costs,
    each in a sentence.
    """

    kind: PluginKind
    identity: Identity
    saved_state: SavedState
    live_list: tuple[Vst3Parameter, ...] = ()
    warnings: tuple[str, ...] = ()
    keeping: Keeping | None = None


# Why a device cannot become a target, or what it becomes.
type Answer = str | Edit | Rebuild


def write(device: PluginDevice, answer: Edit | Rebuild) -> None:
    """Write what ``device`` becomes: an edit of its own element, or its rebuild as another format."""
    if isinstance(answer, Edit):
        # Worked out before the first edit, while the device's controls still read as they were saved.
        forgetting = _forgetting(device, ()) if answer.forget_controls else None
        if answer.programs is not None:
            device.set_layout(programs=answer.programs)
            device.set_saved_state_record(programs=answer.programs)
        if answer.unique_id is not None:
            device.set_unique_id(answer.unique_id)
            device.set_saved_state_record(unique_id=answer.unique_id)
        device.set_reference(answer.path)
        device.set_name(answer.name)
        if forgetting is not None:
            forgetting.apply()
        return
    refuse_stub(device)
    device.move_document_for(answer.kind)  # the controls are forgotten in the shape the document ends up in
    leaves_au = device.kind is PluginKind.AU and answer.kind is not PluginKind.AU
    if answer.keeping is not None:
        forgetting = _keeping(device, answer.live_list, answer.keeping)
    else:
        forgetting = _forgetting(device, answer.live_list, leaves_au=leaves_au)
    device.rewrite(answer.kind, answer.identity, answer.saved_state)
    if forgetting is not None:
        forgetting.apply()


@dataclasses.dataclass(frozen=True, slots=True)
class _Forgetting:
    """Everything that drops a device's links to its controls, worked out before the device changes."""

    document: PluginDevices
    targets: frozenset[str]
    current: ET.Element | None
    rebuilt: ET.Element | None
    values: tuple[tuple[ET.Element, str], ...] = ()

    def apply(self) -> None:
        """Remove every envelope pointing at the controls let go, convert the kept ones' values and swap in the
        rebuilt list; nothing here can fail."""
        if not self.targets.isdisjoint(self.document.referenced_ids):  # most devices are automated by nothing
            drop_envelopes(self.document.root, self.targets)
        for event, value in self.values:
            event.set(Attr.VALUE, value)
        if self.current is not None and self.rebuilt is not None:
            self.current[:] = list(self.rebuilt)
        self.document.changed()


def _forgetting(
    device: PluginDevice, listed: tuple[Vst3Parameter, ...], *, leaves_au: bool = False
) -> _Forgetting | None:
    """What forgetting the device's controls takes; None for a device read outside a document, which has none known.

    The list is filled on a copy, so a slot it cannot fill raises with the
    device as it was. Without ``listed`` every slot is left naming nothing.
    An AU device leaving for a VST (``leaves_au``) gets the slots a VST device holds first.
    """
    document = device.document
    if document is None:
        return None
    owner = device.owner
    current = None if owner is None else owner.find(Tag.PARAMETER_LIST)
    rebuilt = None if current is None else copy.deepcopy(current)
    if rebuilt is not None:
        if leaves_au:
            as_vst_slots(rebuilt, document.root)
        if listed:
            write_live_list(rebuilt, listed)
        else:
            _unassign(rebuilt)
        for holder in list(rebuilt.iter()):
            if mappings := holder.findall(Tag.KEY_MIDI):
                remove_children(holder, mappings)
    return _Forgetting(document, device.controls.targets, current, rebuilt)


_SETTINGS = (Tag.MANUAL, path(Tag.MIDI_CONTROLLER_RANGE, Tag.RANGE_MIN), path(Tag.MIDI_CONTROLLER_RANGE, Tag.RANGE_MAX))


def _keeping(device: PluginDevice, listed: tuple[Vst3Parameter, ...], keeping: Keeping) -> _Forgetting:
    """What keeping ``keeping.kept`` takes, and forgetting the rest; raises before anything changes.

    In the list Live makes for the VST3 (``listed``) each kept control's slot
    takes the target ids and mappings of the slot that named it; every other
    slot takes one of the ids left over, so each id stays the device's own. A
    list kept in place keeps its order and drops the controls it lost.
    """
    document = device.document
    owner = device.owner
    current = None if owner is None else owner.find(Tag.PARAMETER_LIST)
    if document is None or current is None:
        raise ValueError("a device keeps its controls only inside the document it was planned in")
    source = list(current)
    rebuilt = copy.deepcopy(current)
    ids = [target_ids(slot) for slot in source]
    at = {kept.position: kept for kept in keeping.kept}
    if keeping.in_place:
        for position, slot in enumerate(rebuilt):
            if position not in at:
                unassign(slot)
    else:
        write_live_list(rebuilt, listed)
        moved = {kept.source for kept in keeping.kept}
        leftover = iter([pair for position, pair in enumerate(ids) if position not in moved])
        for position, slot in enumerate(rebuilt):
            set_target_ids(slot, ids[at[position].source] if position in at else next(leftover))
    for holder in list(rebuilt.iter()):
        if mappings := holder.findall(Tag.KEY_MIDI):
            remove_children(holder, mappings)

    automation = {ids[kept.source][0]: kept for kept in keeping.kept}
    events: dict[str, list[ET.Element]] = collections.defaultdict(list)
    if not automation.keys().isdisjoint(document.referenced_ids):  # most kept controls are only mapped
        for envelope in document.root.iter():
            if envelope.tag not in (Tag.AUTOMATION_ENVELOPE, Tag.CLIP_ENVELOPE):
                continue
            target = envelope.find(path(Tag.ENVELOPE_TARGET, Tag.POINTEE_ID))
            if target is not None and (pointee := target.get(Attr.VALUE, "")) in automation:
                events[pointee].extend(envelope.iter(Tag.FLOAT_EVENT))
    asked: dict[int, list[float]] = {}
    for automated, kept in automation.items():
        control = source[kept.source]
        values = [float(get_element(control, path(Tag.PARAMETER_VALUE, s), attribute=Attr.VALUE)) for s in _SETTINGS]
        values += [float(event.get(Attr.VALUE, "")) for event in events[automated]]
        asked[kept.parameter.id] = values if kept.normalize is None else [kept.normalize(v) for v in values]
    plain = keeping.plain_values(asked) if asked else {}

    converted: list[tuple[ET.Element, str]] = []
    for automated, kept in automation.items():
        manual, low, high, *rest = plain[kept.parameter.id]
        slot = rebuilt[kept.position]
        fill_slot(slot, kept.parameter, manual, low, high)
        value = slot.find(Tag.PARAMETER_VALUE)
        mappings = source[kept.source].findall(path(Tag.PARAMETER_VALUE, Tag.KEY_MIDI))
        if value is not None and mappings:
            value[1:1] = copy.deepcopy(mappings)  # right after LomId, where Live writes them
        converted.extend((event, number_value(number)) for event, number in zip(events[automated], rest, strict=True))
    modulated = {ids[kept.source][1] for kept in keeping.kept if kept.modulation}
    let_go = device.controls.targets - automation.keys() - modulated
    return _Forgetting(document, let_go, current, rebuilt, tuple(converted))


def _unassign(parameters: ET.Element) -> None:
    """Leave every slot naming no parameter, whatever layout its Live wrote."""
    for slot in parameters:
        for tag, value in ((Tag.PARAMETER_ID, UNASSIGNED), (Tag.VISUAL_INDEX, UNASSIGNED_VISUAL_INDEX)):
            element = slot.find(tag)
            if element is not None:
                element.set(Attr.VALUE, str(value))


def _saved_patch(device: PluginDevice, plugin_map: PluginMap) -> FormatState | None:
    """What ``device``, a device of ``plugin_map``'s plugin, saved; None when it saved no patch."""
    identity, saved = device.identity, device.saved_state
    if stored_id(identity) != plugin_map.plugin_format(device.kind).id:
        raise ValueError(f"{identity.name} is not {plugin_map.name}: its stored id is another plugin's")
    return FormatState(saved.state, saved.controller) if saved.state else None


def _live_list(
    device: PluginDevice, plugin_map: PluginMap, to_format: PluginKind, parameters: ParameterSource
) -> tuple[tuple[Vst3Parameter, ...], tuple[str, ...]]:
    """The device's list of controls as ``plugin_map``'s plugin in ``to_format``, and what it costs.

    It is the list Live would make for the target VST3, read through
    ``parameters`` from the installed plugin; for another format, or a VST3
    that cannot be read here, it is empty, which a device that listed
    controls hears about.
    """
    target = plugin_map.plugin_format(to_format).id
    found = parameters(target.uid_fields) if isinstance(target, Vst3Id) else None
    if found is not None:
        return live_list(found), ()
    if device.document is None or not device.controls.configured:
        return (), ()
    why = "it can only be built for a VST3" if to_format is not PluginKind.VST3 else "the VST3 could not be read here"
    return (), (f"its list of controls in Live was left empty: {why}",)


def _rebuild(
    device: PluginDevice,
    plugin_map: PluginMap,
    to_format: PluginKind,
    written: FormatState | None,
    parameters: ParameterSource,
    records: Vst2Source,
    notices: tuple[str, ...] = (),
    losses: tuple[str, ...] | None = None,
) -> Rebuild:
    """``device`` as ``plugin_map``'s plugin in ``to_format``, holding ``written``, or no patch for None.

    ``losses`` says what the device's controls lose, when not all of them (:func:`control_losses`).
    """
    target = plugin_map.plugin_format(to_format)
    record = None
    if isinstance(target.id, Vst2Id):
        record = records(target.id.unique_id)
        if record is None:
            raise ValueError(f"{target.name}'s VST2 is not installed here, and a VST2 device names its file")
    identity = dataclasses.replace(
        device.identity,
        kind=to_format,
        name=target.name,
        uid_fields=target.id.uid_fields if isinstance(target.id, Vst3Id) else None,
        au=target.id.identifier if isinstance(target.id, AuId) else None,
    )
    if record is not None:
        identity = dataclasses.replace(
            identity,
            unique_id=record.unique_id,
            parameter_count=record.parameters,
            program_count=record.programs,
            flags=record.flags,
            vst2=record,
        )
    if target.registration is not None:
        identity = dataclasses.replace(
            identity, manufacturer=target.registration.manufacturer, flags=target.registration.flags
        )
    if written is None:
        written = FormatState(b"")
    saved = dataclasses.replace(device.saved_state, state=written.state, controller=written.controller)
    listed, list_warnings = _live_list(device, plugin_map, to_format, parameters)
    warnings = notices
    if device.document is not None:
        warnings = (*notices, *(control_losses(device) if losses is None else losses), *list_warnings)
    return Rebuild(to_format, identity, saved, listed, warnings)


def as_format(
    device: PluginDevice,
    plugin_map: PluginMap,
    to_format: PluginKind,
    *,
    parameters: ParameterSource,
    records: Vst2Source = no_vst2_records,
    plain_values: PlainValues = no_plain_values,
) -> Rebuild:
    """``device`` as the same plugin in ``to_format``, its patch carried by the plugin's map.

    A device saved without a patch stays without one. Raises when the map
    cannot carry this patch, or when Live's list for the target cannot be read
    through ``parameters``. A VST2 device becoming an installed VST3 keeps the
    controls it uses that the VST3 names alike, their values converted through
    ``plain_values`` when the device is written.
    """
    saved = _saved_patch(device, plugin_map)
    written = None if saved is None else plugin_map.cross(saved, device.kind, to_format)
    target = plugin_map.plugin_format(to_format).id
    found = parameters(target.uid_fields) if isinstance(target, Vst3Id) else None
    if device.kind is not PluginKind.VST or not isinstance(target, Vst3Id) or found is None:
        return _rebuild(device, plugin_map, to_format, written, parameters, records)
    convert = functools.partial(plain_values, target.uid_fields)
    if (keeping := _kept(device, found, convert, numbered_alike=plugin_map.name in NUMBERED_ALIKE)) is None:
        return _rebuild(device, plugin_map, to_format, written, parameters, records)
    kept, in_place, losses = keeping
    rebuild = _rebuild(device, plugin_map, to_format, written, parameters, records, losses=losses)
    return dataclasses.replace(rebuild, keeping=Keeping(kept, in_place, convert))


def _kept(
    device: PluginDevice,
    found: tuple[Vst3Parameter, ...],
    convert: Callable[[Mapping[int, Sequence[float]]], dict[int, list[float]]],
    *,
    numbered_alike: bool = False,
    controls_map: ControlMap | None = None,
) -> tuple[tuple[Kept, ...], bool, tuple[str, ...]] | None:
    """Which of ``device``'s controls keep their links in the VST3 with parameters ``found``, whether its list
    stays as arranged, and what the rest costs; None for a device whose controls cannot be read.

    Without ``controls_map`` (same-plugin VST2 to VST3), a control is found by
    its name, which the VST3 must give one parameter only, or else by its
    number when the two formats number their controls alike (:func:`_by_number`):
    a Serum macro renamed in the patch is still Macro 1. With ``controls_map``
    (a converter between two plugins), the map names each source control's
    target VST3 parameter id and optional normalized curve. A list Live made by
    itself becomes the one it makes for the VST3, and only the controls
    something uses move into it; a list arranged in Live keeps every control it
    can, where it was. Clip modulation stays on the controls whose normalized
    scale is unchanged and ``convert`` shows the VST3 scales evenly (:func:`_even`).
    """
    if device.document is None:
        return None
    controls = device.controls
    owner = device.owner
    current = None if owner is None else owner.find(Tag.PARAMETER_LIST)
    if current is None or controls.malformed:
        return None
    try:
        ids = [target_ids(slot) for slot in current]
    except StateTransformError:  # a layout no Live is known to write: forget the controls as any conversion does
        return None
    by_id = {parameter.id: parameter for parameter in found}
    titles = collections.Counter(parameter.title for parameter in found)
    by_name = {parameter.title: parameter for parameter in found if titles[parameter.title] == 1}
    listed = live_list(found)
    listed_at = {parameter.id: position for position, parameter in enumerate(listed)}
    in_place = bool(controls.configured) and not is_automatic(current)
    by_number = {} if controls_map is not None else _by_number(current, by_name, found, numbered_alike=numbered_alike)
    pointees = device.document.pointees
    kept: list[Kept] = []
    taken: set[int] = set()
    lost: list[str] = []
    dropped: list[str] = []
    for position, (slot, (automation, modulation)) in enumerate(zip(current, ids, strict=True)):
        number = int(get_element(slot, Tag.PARAMETER_ID, attribute=Attr.VALUE))
        named = number != UNASSIGNED
        used = bool(
            pointees[automation]
            or pointees[modulation]
            or slot.find(path(Tag.PARAMETER_VALUE, Tag.KEY_MIDI)) is not None
        )
        if not used and not (named and in_place):
            continue
        name_element = slot.find(Tag.PARAMETER_NAME)
        name = "" if name_element is None else name_element.get(Attr.VALUE, "")
        normalize: Callable[[float], float] | None = None
        if not named:
            parameter = None
        elif controls_map is not None:
            mapped = controls_map(number, name)
            parameter = None if mapped is None else by_id.get(mapped.target_id)
            normalize = None if mapped is None else mapped.normalize
        else:
            parameter = by_name.get(name) or by_number.get(number)
        moved_to = None if parameter is None else (position if in_place else listed_at.get(parameter.id))
        if parameter is None or moved_to is None or parameter.id in taken:
            (lost if used else dropped).append(name or f"slot {position + 1}")
            continue
        taken.add(parameter.id)
        kept.append(Kept(position, moved_to, parameter, modulation=bool(pointees[modulation]), normalize=normalize))
    # Modulation is a fraction of the control's range: it stays only where the value crosses unchanged onto
    # a VST3 control that scales evenly.
    unchanged = [keep.parameter.id for keep in kept if keep.modulation and keep.normalize is None]
    even = _even(convert, unchanged) if unchanged else frozenset()
    modulated = [keep.parameter.title for keep in kept if keep.modulation and keep.parameter.id not in even]
    kept = [dataclasses.replace(keep, modulation=keep.modulation and keep.parameter.id in even) for keep in kept]
    if controls_map is None:
        missing, unlisted = "the VST3 has no one control of that name", "the VST3 has no one control so named"
        unscaled = "the VST3 does not scale it evenly"
    else:
        missing = unlisted = "no mapped control in the target VST3"
        unscaled = "the target does not scale it as the original did"
    losses: list[str] = []
    if lost:
        losses.append(f"the automation and mappings of {_names(lost)} removed: {missing}")
    if modulated:
        losses.append(f"the clip modulation of {_names(modulated)} removed: {unscaled}")
    if dropped:
        losses.append(f"{_names(dropped)} left the list of its controls arranged in Live: {unlisted}")
    if device.saved_state.has_parameter_settings:
        losses.append("its saved per-control settings were dropped")
    return tuple(kept), in_place, tuple(losses)


NUMBERED_ALIKE = frozenset({"Serum", "FabFilter Pro-C 2", "FabFilter Pro-G", "FabFilter Pro-L 2", "Mini V3"})
"""Plugins whose VST2 numbers every control by its VST3 id. Measured 2026-11-04 over the library's VST2 devices:
every slot found by name holds its VST3 parameter's id (Serum 78 of 78, Pro-C 2 322, Pro-G 2,450, Pro-L 2 184,
Mini V3 30); Tupe 3, Texture, Stutter Edit 2 and Valhalla number differently, and kHs effects mostly alike."""


def _by_number(
    slots: ET.Element,
    by_name: Mapping[str, Vst3Parameter],
    found: tuple[Vst3Parameter, ...],
    *,
    numbered_alike: bool,
) -> dict[int, Vst3Parameter]:
    """The VST3's parameters by id, when the device's VST2 numbers its controls by them; otherwise none.

    The device says so when every slot found by name holds its parameter's id
    as its number. One with no slot found by name, such as a list holding only
    a renamed Serum macro, goes by what the plugin is measured to do.
    """
    found_by_name = []
    for slot in slots:
        number = int(get_element(slot, Tag.PARAMETER_ID, attribute=Attr.VALUE))
        name = slot.find(Tag.PARAMETER_NAME)
        parameter = None if name is None else by_name.get(name.get(Attr.VALUE, ""))
        if parameter is not None and number != UNASSIGNED:  # a slot naming nothing keeps the name it last had
            found_by_name.append((number, parameter))
    if any(number != parameter.id for number, parameter in found_by_name) or not (found_by_name or numbered_alike):
        return {}
    return {parameter.id: parameter for parameter in found}


_PROBES = (0.0, 0.25, 0.5, 0.75, 1.0)


def _even(
    convert: Callable[[Mapping[int, Sequence[float]]], dict[int, list[float]]], parameter_ids: list[int]
) -> frozenset[int]:
    """Which of these VST3 parameters rise in a straight line from their lowest setting to their highest.

    Live stores clip modulation as a fraction of the control's range, -1 to 1,
    whatever its units. On such a parameter that fraction moves the plugin the
    same distance in either format, so the modulation stays as it is.
    """
    try:
        plain = convert({parameter: _PROBES for parameter in parameter_ids})
    except ValueError:  # writing the device raises the same and says so; planning keeps no modulation
        return frozenset()
    even = set()
    for parameter, values in plain.items():
        low, high = values[0], values[-1]
        span = high - low
        line = (low + span * at for at in _PROBES)
        if span > 0 and all(abs(value - on) <= 1e-4 * span for value, on in zip(values, line, strict=True)):
            even.add(parameter)
    return frozenset(even)


def _names(names: list[str]) -> str:
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


def as_plugin(
    device: PluginDevice,
    converter: Converter,
    source: PluginMap,
    target: PluginMap,
    to_format: PluginKind,
    *,
    parameters: ParameterSource,
    records: Vst2Source = no_vst2_records,
    plain_values: PlainValues = no_plain_values,
) -> Rebuild:
    """``device``, a device of ``source``'s plugin, as ``target``'s plugin in ``to_format``.

    The converter gets the bank program the device has selected. A device
    saved without a patch stays without one. Raises when any step cannot carry
    this patch; ``parameters`` and ``plain_values`` are as for :func:`as_format`.
    When ``converter`` supplies a measured control map into an installed target
    VST3, each mapped control keeps its links and converted values.
    """
    if (converter.source, converter.target) != (source.id, target.id):
        raise ValueError(f"That converter is not from {source.name} into {target.name}")
    saved = _saved_patch(device, source)
    written: FormatState | None = None
    notices: tuple[str, ...] = ()
    controls_map = converter.controls
    if saved is not None:
        converted = converter.convert(source.lift(saved, device.kind), device.saved_state.program_number)
        written, notices = target.lower(converted.patch, to_format), converted.notices
        if converted.controller is not None and to_format is PluginKind.VST3:
            written = dataclasses.replace(written, controller=converted.controller)
        controls_map = converted.controls or controls_map
    target_id = target.plugin_format(to_format).id
    found = parameters(target_id.uid_fields) if isinstance(target_id, Vst3Id) else None
    if (
        controls_map is None
        or device.kind not in (PluginKind.VST, PluginKind.VST3)
        or not isinstance(target_id, Vst3Id)
        or found is None
    ):
        return _rebuild(device, target, to_format, written, parameters, records, tuple(notices))
    convert = functools.partial(plain_values, target_id.uid_fields)
    if (keeping := _kept(device, found, convert, controls_map=controls_map)) is None:
        return _rebuild(device, target, to_format, written, parameters, records, tuple(notices))
    kept, in_place, losses = keeping
    rebuild = _rebuild(device, target, to_format, written, parameters, records, tuple(notices), losses=losses)
    return dataclasses.replace(rebuild, keeping=Keeping(kept, in_place, convert))
