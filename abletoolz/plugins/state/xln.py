"""XLN Audio's Addictive Drums 2, a JUCE build. RC-20 Retro Color is a row in :mod:`longtail`.

The VST2 chunk is the plugin's key/value text, and the VST3 state is the same plus JUCE's trailer. A patch
names its key map by file name only, so :func:`key_maps` can report a map that is missing from this machine.
"""

from __future__ import annotations

import dataclasses
import glob
import pathlib

from abletoolz.plugins.container.controller import NO_CONTROLLER_STATE
from abletoolz.plugins.identity.ids import AuId, Vst2Id, Vst3Id
from abletoolz.plugins.state.audio_unit import JuceClassInfo
from abletoolz.plugins.state.catalog import register
from abletoolz.plugins.state.errors import StateTransformError
from abletoolz.plugins.state.framings import JUCE_VST3_PREFIX, VERBATIM, JuceTrailer
from abletoolz.plugins.state.measured import STRUCTURAL_REFRAME, STRUCTURAL_VERBATIM, UNMEASURED
from abletoolz.plugins.state.plugin_map import FileRef, PluginFormat, PluginMap

KEY_MAP_FOLDER = pathlib.Path.home() / "Documents" / "Addictive Drums 2"
"""Where Addictive Drums 2 keeps its user files, key maps among them.

shortcut: the default Documents folder; a redirected Documents folder is not followed.
"""

# Addictive Drums 2's default key map. Other factory maps sit in an encrypted archive, so they are reported as not
# found.
_FACTORY_KEY_MAPS = frozenset({"AD2 Standard.AD2Map"})
_KEY_MAP = b"keyMapCurrentSelection"


def key_maps(patch: bytes) -> tuple[str, ...]:
    """The user key map an Addictive Drums 2 patch names, by bare file name; none for a factory map."""
    fields = patch.split(b"\x00")
    for at in range(0, len(fields) - 1, 2):
        if fields[at] == _KEY_MAP:
            # Searched for by file name, so a path is cut to its last part, either separator.
            name = pathlib.PureWindowsPath(fields[at + 1].decode("utf-8", "replace")).name
            return () if not name or name in _FACTORY_KEY_MAPS else (name,)
    return ()


@dataclasses.dataclass(frozen=True, slots=True)
class KeyMapPaths:
    """The user key map an Addictive Drums 2 patch names, found anywhere under ``KEY_MAP_FOLDER``; never relinked."""

    rewrites: bool = False
    when_empty: str | None = None
    suffixes: frozenset[str] = frozenset({".ad2map"})

    def read(self, patch: bytes) -> tuple[FileRef, ...]:
        refs = []
        for name in key_maps(patch):
            found = next(KEY_MAP_FOLDER.rglob(glob.escape(name)), KEY_MAP_FOLDER / name)
            refs.append(FileRef(str(found), kind="key map"))
        return tuple(refs)

    def rewrite(self, patch: bytes, ref: FileRef, path: pathlib.Path) -> bytes:
        raise StateTransformError("Addictive Drums 2 names its key map by file name. Put the map in its folder.")


@register
def addictive_drums_2() -> PluginMap:
    au = AuId.of("aumu", "xAd2", "xlnA")
    return PluginMap(
        id="xln.addictive-drums-2",
        name="Addictive Drums 2",
        version=None,
        scope="VST2 and VST3 measured over saved sets; the AU is identity only",
        vendor="XLN Audio",
        vst2=PluginFormat(
            Vst2Id(2017543218), "Addictive Drums 2", VERBATIM, STRUCTURAL_VERBATIM, plan_name="addictive_drums_2_vst2"
        ),
        vst3=PluginFormat(
            Vst3Id((*JUCE_VST3_PREFIX, 2020372033, 2017543218)),
            "Addictive Drums 2",
            JuceTrailer(own_bypass=False),
            STRUCTURAL_REFRAME,
            NO_CONTROLLER_STATE,
            plan_name="addictive_drums_2_vst3",
        ),
        au=PluginFormat(
            au, "Addictive Drums 2", JuceClassInfo(au.identifier), UNMEASURED, plan_name="addictive_drums_2_au"
        ),
        file_paths=KeyMapPaths(),
    )
