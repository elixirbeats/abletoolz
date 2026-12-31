# Developing abletoolz

If you want to use abletoolz in a script, start with the [Python tutorial](LIBRARY.md). This guide is for changing the library and teaching it about plugins it doesn't support yet. The [README](../README.md) covers the command line, and the [glossary](../GLOSSARY.md) explains the names used in the code.

- [Install a development copy](#install-a-development-copy)
- [Map a new plugin](#mapping-a-new-plugin)
- [Build an upgrader](#building-an-upgrader)
- [Salvage an old plugin](#salvaging-an-old-plugin)
- [Put the map in the library](#putting-the-map-in-the-library)
- [Find your way around the code](ARCHITECTURE.md)
- [Research notes and design decisions](#research-notes-and-design-decisions)

## Install a development copy

Use Python 3.12 or newer. Plugin data and test fixtures use Git LFS, so install Git LFS before cloning, then install with [uv](https://docs.astral.sh/uv/) (all real python developers use uv):

```bash
git lfs install
git clone https://github.com/elixirbeats/abletoolz.git
cd abletoolz
uv venv
uv pip install -e ".[dev]"
```

The editable install runs this checkout's code, so changes you make are picked up without reinstalling, including features that haven't reached a release yet.

Run the checks from the repository root with `.venv` activated:

```bash
python -m pytest test
python -m ruff check .
python -m ruff format --check .
python -m mypy abletoolz
```

Every pull request runs the same checks on Linux, macOS and Windows, against the package as it would be installed from PyPI.

## Mapping a new plugin

Most maps started with a plugin I used in my own projects. If yours is missing, a useful contribution can be as small as locating its sample paths or establishing one working format swap. You don't have to decode the entire synth first.

Support belongs to a particular plugin, version and operation. A plugin can be recognized without being convertible, or have readable sample paths without editable sound controls. Give a map the capabilities you've checked, and leave the others unavailable.

### What is already handled?

There are two kinds of wrapper to keep apart:

- Live's device XML says which plugin to load and carries its saved state. Abletoolz's container code handles the measured VST2, VST3 and AU shapes and their Live-version requirements.
- The saved state can have another envelope around the plugin's patch: a header, length prefix, archive or vendor/framework-specific framing. Several of these are already implemented in `plugins/state/framings.py` and the vendor modules.

A format swap may only need a different envelope around the same patch, but that must be checked for the specific plugin. Sharing a format or a vendor doesn't prove the payload is interchangeable. VST3 processor and controller state can both matter; don't assume an empty controller state will restore the same patch.

### Start with a pair of saves

1. Record the plugin version, platform and format, and save a baseline patch from the real plugin.
2. Save it again without changing anything. Differences here help identify timestamps, generated ids or other incidental data.
3. Change one control, save again, and compare with the baseline. Repeat at several values, including the ends of its range and switch boundaries.
4. Try independent patches. A field that seems to be at a fixed offset may move when a preset name gets longer or another module is enabled.

Separate the wrapper from the payload before interpreting differences. If the payload is compressed, compare its decoded contents; a small setting change can alter most of the compressed bytes. Preserve fields you haven't understood.

The names and numbers a host exposes can help join controls to saved fields, but a host's normalized 0–1 value is not necessarily the value written into the patch. A frequency may be stored as hertz, a logarithm or an index into a table. Changing one knob can also update several fields.

### Tools that help

[DawDreamer](https://dirt.design/DawDreamer/api_reference/index.html) can host plugins, change parameters, load and save state, and render audio from Python. [Pedalboard](https://spotify.github.io/pedalboard/reference/pedalboard.html) hosts VST3 plugins and, on macOS, Audio Units, with parameter and raw-state access. These are useful for repeating the same experiment across many values and presets.

A host's saved-state file can include its own packaging. Compare what the host exposes with what Live actually stores before treating them as the same byte sequence.

If experiments leave a field unexplained, [Ghidra](https://github.com/NationalSecurityAgency/ghidra) can help inspect the plugin's save/load routines and trace how it encodes a value. Native saves still provide the examples to check your interpretation against.

### Check a format swap

Capture equivalent patches from both formats and identify their plugin ids and state envelopes. Test whether the inner patch can be carried unchanged or needs a transformation. Check all state components, then load the result in the target plugin, save it back and inspect the values.

Finally, open a converted set in Live and listen. A host accepting the bytes is useful evidence, but it doesn't establish that the patch restored correctly in Live or that the sound is unchanged. Record which of these checks you've actually done.

## Building an upgrader

For a newer version of the same plugin, its own preset importer is a useful place to start. If the new version can import old presets, it can give you pairs of old and new states to study:

1. Save a known patch in the old version. Keep the original preset and its settings.
2. Import that preset through the newer plugin's own importer, then save it in the newer format.
3. Decode both states and compare. Look for controls that moved, changed scale, split into several controls or disappeared. New controls may need particular defaults to preserve the old behavior.
4. Repeat with varied presets and controlled changes in the old plugin. Include modulation, routing and enabled/disabled modules, not just the visible front-panel knobs.
5. Use some pairs to build the converter and keep other pairs aside to check it. Your own converted output should not be the only expected result in a test.

The importer may do more than copy numbers: it can renumber modulation slots, alter depths, change ranges or choose a compatibility mode. Prefer reproducing those observed choices over assuming that identically named controls store identical values.

There are two comparisons to make. First compare abletoolz's output with the newer plugin's own imported patch. Then compare the older and newer plugins' sound. Even a faithful reproduction of the importer can sound different when the vendor changed the engine.

Use the same MIDI or audio, sample rate and render conditions. Account for random oscillators, modulation, latency and effect tails when interpreting differences. Listen as well as inspecting settings. Record what doesn't carry, and surface approximations or dropped settings in the conversion's warnings.

If the newer plugin has no importer, pair controls through measurements of both plugins. Treat this as a separate converter with its own evidence, including any settings it cannot reproduce.

## Salvaging an old plugin

Some plugins have no newer version at all: the company is gone, the plugin only exists as 32-bit, or its copy protection no longer runs. The settings are still in your sets, though, and a map of the old plugin is what lets you get at them.

1. **Map the original.** Record its identity and how it saves its state. Many old VST2s save their whole bank: every program's name and control values, with the device's program number picking the one that plays. If you still have the plugin on an old computer, load it there and read each control's name and printed value. That confirms the order and the units, such as the Hz or dB a knob position means.
2. **Choose what it becomes.** That's a current plugin with similar controls (write a converter, as in [Building an upgrader](#building-an-upgrader)), or a rebuild of the plugin itself, for example a JUCE port written from its manual and measurements.
3. **If you rebuild it, have the rebuild read the original's saved state itself.** Then abletoolz only hands over the old patch, and the rebuild keeps every setting it understands. Keep its controls in the original's order and ranges, so automation and MIDI mappings can line up later.
4. **Map the target and declare the converter** between the two maps. Test with presets that came with the plugin, not your own songs.
5. **Check the result in the target:** load a converted patch and compare its controls with what the original printed. Then listen.

A map of the original is worth contributing even when the target is a private rebuild: anyone holding sets with that plugin can then read what its devices saved, and convert them however they choose.

## Putting the map in the library

[Architecture](ARCHITECTURE.md) says where each part of a map goes and which shared objects to build it from. Read it before adding a class.

The rules a map is held to:

- **Preserve what you don't understand.** Parsing and encoding without edits reproduces every byte, and an edit updates every length, offset and coupled field it affects. A partial codec can carry an `opaque_sha256` guard over the unmapped bytes, which refuses other templates instead of editing them.
- **Edits are all or nothing.** `MappedState.with_values` validates every requested value before writing a new copy.
- **An unsupported revision stays opaque.** It can be re-encoded, but it never borrows an older revision's field coordinates.
- **Evidence names its scope.** A byte round trip proves preservation, a native save and reload proves acceptance, and only a listen proves sound. Each map and converter records what was measured, on which build, and when.
- **Ship only finished work.** Unfinished codecs, converters and research stay on their own branches. Package data and tests run without a plugin, a DAW or a remote machine, and a fixture comes from a native save, not from the codec's own output.

## The plugin database

It reads Live's own plugin database, then adds the VST3 class ids from `plugin_database.uid_db` and from the vendors' `moduleinfo.json` files in this OS's standard plugin folders and the folders under `plugin_database.paths` in `config.yaml`. A plugin Live has never scanned is in it only when one of those names its class id. Each rebuild replaces the file, so an uninstalled plugin leaves it.

`read_plugin_db(path)` only reads the file, and fails when there is none. Whether Live can load a plugin right now is never stored, because it changes when a plug-in folder is switched off in Live's preferences: `abletoolz.plugins.loadable` asks Live once per run.

## Plugin settings

`decode_state` takes an explicit decoder and `set_state_model` encodes before it changes the XML; neither guesses the format, changes the plugin's identity or rewrites automation. `program_number` is Live's zero-based `ProgramNumber`; a bank alone does not say which program plays, so the caller chooses one. An edit of a VST3's processor state leaves its controller half as it was.

## Inside the file databases

`--db` and `database.create_or_update_db` scan the supplied content folders once and fill two catalogs: audio in the sample database, and other suffixes declared by plugin maps in `plugin_files.sqlite3` beside it. `--db` uses `file_database.paths` when no folders are supplied; Python callers pass the folder list explicitly. Users must include their instrument, kit, ensemble and other content libraries; `plugin_database.paths` instead points to installed plugin binaries. Python callers pass `load_plugin_files_db()` alongside `load_db()` when relinking both kinds.

- **Only the folders you pass are refreshed.** Records under other folders stay, including drives that are not connected. Files gone from a scanned folder leave the database.
- **Rescans are fast.** A file whose size, date and file id are unchanged keeps its checksum, so a rescan only lists folders. A first scan reads up to 16 KiB of each indexed file.
- **Database writes are transactional.** Each catalog refresh commits its changes together or rolls them back on failure. The audio and plugin-file catalogs are updated separately.
- **A scan skips** file and directory links, and the `._` files macOS leaves beside every file it copies to a foreign drive.
- `backend="portable"` uses `os.scandir` instead of the platform's native directory reader; the results are the same.

## Research notes and design decisions

- [Plugin device writes](adr/0001-two-write-modes-for-plugin-devices.md) explains why a format swap rebuilds a device's info element while same-format edits preserve unknown fields.
- [ASD format notes](ASD_FORMAT.md) describe the sidecar writer, its binary layout, and the Live acceptance checks.
