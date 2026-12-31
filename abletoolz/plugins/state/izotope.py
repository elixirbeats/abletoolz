"""iZotope's plugins, and the VST2 wrapper they share.

An iZotope VST2 chunk is the VST3 processor state with a length in front of it
and a preset name behind it. Measured 2026-08-13 on Trash 2 and Ozone 9 devices
a set stores both ways. The VST2 chunk is the plugin's own patch, because it is
the one that holds everything, name included; the VST3 holds it without the
name. Reading the nesting is
:func:`~abletoolz.plugins.state.framings.izotope_unwrap`; what is iZotope's
own, and lives here, is the framing a plugin map names and the refusal for a
chunk that is not that shape.

Neither plugin's VST3 controller half is measured, and Trash 2 is known to
revert to its defaults without one, so neither VST3 can be written from here
yet. Trash 2's map, with its codec, is in
:mod:`abletoolz.plugins.state.izotope_trash2`.

Stutter Edit 2 is a JUCE build and has none of that wrapper: see
:func:`stutter_edit_2`.

The other installed iZotope plugins (Neutron 3, the Ozone 9 modules, Nectar 3,
RX 7, DDLY and the rest) are mapped from one table at the end. Neutron 3 and
its Transient Shaper cross by the same wrapper, and their VST3 controller half
is the processor state again; the rest are identity only until a set holds them.
"""

from __future__ import annotations

import dataclasses
import datetime
import functools
import pathlib
import re

from abletoolz.plugins.container.controller import NO_CONTROLLER_STATE, SameAsProcessor
from abletoolz.plugins.identity.ids import Vst2Id, Vst3Id
from abletoolz.plugins.state.catalog import CATALOG, register
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.framings import VERBATIM, JuceTrailer, izotope_unwrap
from abletoolz.plugins.state.measured import (
    MIGRATION_REFUSED,
    STRUCTURAL_REFRAME,
    UNMEASURED,
    MeasuredState,
    StateEvidence,
    StateRung,
)
from abletoolz.plugins.state.plugin_map import AUDIO_SUFFIXES, FileRef, Layout, PluginFormat, PluginMap, refused

# The day the host rig read the wrapper off Trash 2 and Ozone 9 devices.
NESTING_MEASURED = MeasuredState(StateRung.REFRAME, (StateEvidence.HOSTED,), datetime.date(2026, 8, 13))


# The one shape of patch measured: a VST2 chunk the nesting accounts for.
WRAPPED = Layout("VST2 wrapper", lambda patch: izotope_unwrap(patch) is not None)


@dataclasses.dataclass(frozen=True, slots=True)
class IzotopeVst3:
    """An iZotope VST3 processor state: the VST2 chunk with its length and preset name taken off.

    Only the way out of the chunk is measured. Rebuilding the chunk needs the
    preset name, which the VST3 state does not hold.
    """

    @refused
    def lift(self, state: bytes) -> bytes:
        raise StateTransformError("Rebuilding an iZotope VST2 chunk needs its preset name, which is not measured")

    def lower(self, patch: bytes) -> bytes:
        state = izotope_unwrap(patch)
        if state is None:
            raise StateTransformError(
                f"A {len(patch)} byte chunk is not an iZotope VST2 wrapper: its leading length and its "
                "trailing preset name do not account for it."
            )
        return state


@register
def ozone_9_exciter() -> PluginMap:
    return PluginMap(
        id="izotope.ozone-9-exciter",
        name="Ozone 9 Exciter",
        version="9",
        scope="VST2 wrapper around the VST3 processor state; controller half not measured",
        vendor="iZotope",
        vst2=PluginFormat(
            Vst2Id(1515141464), "Ozone 9 Exciter", VERBATIM, NESTING_MEASURED, plan_name="ozone_9_exciter_vst2"
        ),
        vst3=PluginFormat(
            Vst3Id((1448301658, 1329158223, 2054123109, 540614725)),
            "Ozone 9 Exciter",
            IzotopeVst3(),
            NESTING_MEASURED,
            plan_name="ozone_9_exciter_vst3",
        ),
        layouts=(WRAPPED,),
    )


# -- Stutter Edit 2 ------------------------------------------------------------------
#
# A JUCE build. Its patch is a ValueTree named PluginState (a version string, the selected gesture,
# then the bank); the VST2 chunk is that tree and the VST3 state is the same tree followed by JUCE's
# private-data trailer, the long form with a Bypass tree, and an empty ControllerState. The VST3 reads
# a VST2 2.0.0b34 tree and saves it back unchanged but for the version string, which it restamps with
# its own (2.1.0b2): in a pedalboard host for every distinct VST2 chunk, and in Live, which saved
# VST3 devices holding VST2 patches the same way.

STUTTER_EDIT_2_MEASURED = MeasuredState(StateRung.REFRAME, (StateEvidence.HOSTED,), datetime.date(2026, 10, 31))
PLUGIN_STATE_TREE = Layout("JUCE PluginState tree", lambda patch: patch.startswith(b"PluginState\x00"))


@register
def stutter_edit_2() -> PluginMap:
    return PluginMap(
        id="izotope.stutter-edit-2",
        name="Stutter Edit 2",
        version="2",
        scope="JUCE PluginState tree; VST2 2.0.0b34 patches read back by the VST3 2.1.0b2, restamped only",
        vendor="iZotope",
        vst2=PluginFormat(
            Vst2Id(1400128818), "Stutter Edit 2", VERBATIM, STUTTER_EDIT_2_MEASURED, plan_name="stutter_edit_2_vst2"
        ),
        vst3=PluginFormat(
            Vst3Id((-1412567295, -1853687061, 1767535728, 1400128818)),
            "Stutter Edit 2",
            JuceTrailer(own_bypass=False),
            STUTTER_EDIT_2_MEASURED,
            NO_CONTROLLER_STATE,
            plan_name="stutter_edit_2_vst3",
        ),
        layouts=(PLUGIN_STATE_TREE,),
    )


# -- Iris: the samples its layers play -------------------------------------------------
#
# Iris names each layer's sample by its absolute path, as a u32 byte count and that many bytes of UTF-8,
# inside the VST2 wrapper and among lengths of Iris's own; its library's .irss files sit in the user's
# Documents, so a new machine or user name loses them. Measured 2026-10-24 on the one Iris state in the
# user's sets: four sample paths, all in this form. Iris is not installed here, so nothing is rewritten.

IRIS_SUFFIXES = frozenset({".irss"}) | AUDIO_SUFFIXES
"""Iris's own sample files, and audio a user loaded into a layer."""

_ABSOLUTE_START = re.compile(rb"[A-Za-z]:[\\/]|/")
_MAX_PATH_BYTES = 4096


@dataclasses.dataclass(frozen=True, slots=True)
class IrisSamplePaths:
    """The samples an Iris patch's layers play; read only until a rewrite is measured."""

    rewrites: bool = False
    when_empty: str | None = None
    suffixes: frozenset[str] = IRIS_SUFFIXES

    def read(self, patch: bytes) -> tuple[FileRef, ...]:
        found: dict[str, FileRef] = {}
        for match in _ABSOLUTE_START.finditer(patch):
            start = match.start()
            size = int.from_bytes(patch[start - 4 : start], "little") if start >= 4 else 0
            if not 4 <= size <= _MAX_PATH_BYTES or start + size > len(patch):
                continue
            try:
                path = patch[start : start + size].decode("utf-8")
            except UnicodeDecodeError:
                continue
            if pathlib.PurePath(path.replace("\\", "/")).suffix.lower() in self.suffixes:
                found.setdefault(path, FileRef(path))
        return tuple(found.values())

    def rewrite(self, patch: bytes, ref: FileRef, path: pathlib.Path) -> bytes:
        raise StateTransformError("Iris samples are not relinked from here yet. Repoint them in Iris.")


@register
def iris() -> PluginMap:
    return PluginMap(
        id="izotope.iris",
        name="iZotope Iris",
        version="1",
        scope="VST2 wrapper; each layer's sample named by absolute path",
        vendor="iZotope",
        vst2=PluginFormat(
            Vst2Id(1767524691),
            "iZotope Iris",
            VERBATIM,
            MeasuredState(StateRung.VERBATIM, (StateEvidence.STRUCTURAL,)),
            plan_name="iris_vst2",
        ),
        file_paths=IrisSamplePaths(),
    )


# -- the rest of the installed iZotope plugins ------------------------------------------
#
# Their VST2 chunk is the wrapper above around the JSON document izotope_ozone.py reads, and their VST3 state is that
# document bare. A plugin with no state seen is identity only.

# name, version, VST2 UniqueId, VST3 uid
_INSTALLED: tuple[tuple[str, str | None, int | None, tuple[int, int, int, int]], ...] = (
    ("Nectar 3", "3", 1315140659, (1448301646, 1668559694, 1701016673, 1914712832)),
    ("Neutrino", None, 1767525972, (1448301673, 1515082830, 1702196338, 1768845056)),
    ("Neutron 3", "3", 1515081267, (1448301658, 1313747790, 1702196338, 1869488179)),
    ("Neutron 3 Compressor", "3", 1515078707, (1448301658, 1313092430, 1702196338, 1869488179)),
    ("Neutron 3 Equalizer", "3", 1515078963, (1448301658, 1313157966, 1702196338, 1869488179)),
    ("Neutron 3 Exciter", "3", 1515083827, (1448301658, 1314403150, 1702196338, 1869488179)),
    ("Neutron 3 Gate", "3", 1515079475, (1448301658, 1313289038, 1702196338, 1869488179)),
    ("Neutron 3 Sculptor", "3", 1515082547, (1448301658, 1314075470, 1702196338, 1869488179)),
    ("Neutron 3 Transient Shaper", "3", 1515082803, (1448301658, 1314141006, 1702196338, 1869488179)),
    ("Neutron 3 Visual Mixer", "3", 1515083315, (1448301658, 1314272078, 1702196338, 1869488179)),
    ("Ozone 9 Dynamic EQ", "9", 1517181241, (1448301658, 1851341135, 2054123109, 540614724)),
    ("Ozone 9 Dynamics", "9", 1517175865, (1448301658, 1849964879, 2054123109, 540614724)),
    ("Ozone 9 Equalizer", "9", 1515141461, (1448301658, 1329157455, 2054123109, 540614725)),
    ("Ozone 9 Imager", "9", 1517177145, (1448301658, 1850292559, 2054123109, 540614729)),
    ("Ozone 9 Low End Focus", "9", 1515141452, (1448301658, 1329155151, 2054123109, 540614732)),
    ("Ozone 9 Master Rebalance", "9", 1515141458, (1448301658, 1329156687, 2054123109, 540614733)),
    ("Ozone 9 Match EQ", "9", 1515141448, (1448301658, 1329154127, 2054123109, 540614733)),
    ("Ozone 9 Maximizer", "9", 1515141453, (1448301658, 1329155407, 2054123109, 540614733)),
    ("Ozone 9 Spectral Shaper", "9", 1515141459, (1448301658, 1329156943, 2054123109, 540614739)),
    ("Ozone 9 Vintage Compressor", "9", 1515141443, (1448301658, 1329152847, 2054123109, 540614742)),
    ("Ozone 9 Vintage EQ", "9", 1515141457, (1448301658, 1329156431, 2054123109, 540614742)),
    ("Ozone 9 Vintage Limiter", "9", 1515141462, (1448301658, 1329157711, 2054123109, 540614742)),
    ("Ozone 9 Vintage Tape", "9", 1515141460, (1448301658, 1329157199, 2054123109, 540614742)),
    ("RX 7 Breath Control", "7", 1517172559, (1448301658, 1849118546, 1478506272, 1114793313)),
    ("RX 7 De-click", "7", 1517172555, (1448301658, 1849117522, 1478506272, 1147481443)),
    ("RX 7 De-clip", "7", 1517172560, (1448301658, 1849118802, 1478506272, 1147481443)),
    ("RX 7 De-hum", "7", 1517172552, (1448301658, 1849116754, 1478506272, 1147481448)),
    ("RX 7 Voice De-noise", "7", 1517172548, (1448301658, 1849115730, 1478506272, 1450142051)),
    ("Relay", None, None, (1448301658, 1380725074, 1701601657, 0)),
    ("Tonal Balance Control 2", "2", 1514294578, (1448301658, 1112355412, 1869504876, 541221228)),
    ("iZotope DDLY Dynamic Delay", None, 1767523396, (1448301673, 1514423401, 1517253743, 1885675588)),
    ("iZotope Mobius Filter", None, 1767525702, (1448301673, 1515013737, 1517253743, 1885675597)),
)

# Plugins seen saved in both formats, so they swap as a measured reframe.
_SAVED_VST2 = frozenset(
    {
        "Neutron 3",
        "Neutron 3 Transient Shaper",
        "iZotope DDLY Dynamic Delay",
        "Ozone 9 Vintage Tape",
        "iZotope Mobius Filter",
    }
)
_SAVED_VST3 = frozenset({"Neutron 3", "Neutron 3 Transient Shaper", "Neutron 3 Sculptor"})


def _installed_map(
    name: str, version: str | None, vst2_id: int | None, vst3_id: tuple[int, int, int, int]
) -> PluginMap:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower().removeprefix("izotope ")).strip("-")
    plan = slug.replace("-", "_")
    both = name in _SAVED_VST2 and name in _SAVED_VST3
    measured = STRUCTURAL_REFRAME if both else UNMEASURED
    framing = IzotopeVst3()
    controller = SameAsProcessor(framing.lower) if name in _SAVED_VST3 else None
    vst2 = (
        None if vst2_id is None else PluginFormat(Vst2Id(vst2_id), name, VERBATIM, measured, plan_name=f"{plan}_vst2")
    )
    return PluginMap(
        id=f"izotope.{slug}",
        name=name,
        version=version,
        scope="VST2 wrapper around the VST3 processor state" if both else "identity; crossing not measured",
        vendor="iZotope",
        vst2=vst2,
        vst3=PluginFormat(Vst3Id(vst3_id), name, framing, measured, controller, plan_name=f"{plan}_vst3"),
        layouts=(WRAPPED,) if name in _SAVED_VST2 else (),
    )


for _row in _INSTALLED:
    register(functools.partial(_installed_map, *_row))


# Ozone 9 doesn't read Ozone 4 patches.
CATALOG.add_migration("iZotope Ozone 4", MIGRATION_REFUSED)
