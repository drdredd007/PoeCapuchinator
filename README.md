# PoeCapuchinator · PoE 2 View

[Download PoE2-View.exe for Windows x64](https://github.com/drdredd007/PoeCapuchinator/releases/latest/download/PoE2-View.exe) · [Руководство на русском](README_RU.md)

PoE 2 View is a portable editor for Path of Exile 2 campaign map landmarks, visual effects and audio. Open the executable, select your game folder and apply a profile while the game is closed. The editor keeps a backup for restoring the original files.

Use **Check updates** in the lower-left corner. If a newer stable release is available, choose **Update** to verify the download, replace the current executable in place and restart the editor. Your Windows preferences and game backups stay in their existing locations.

Version 0.4.4 reads the split map texture indexes in PoE 2 1.0. On Steam build 27308842 with HighQ installed, the campaign scan found landmarks in 102 of 110 zone sets across all six acts. It found at least one transition in 16 of 19 Act V zone sets and 5 of 9 Act VI zone sets. **Scan report…** lists the mapped landmark types and unmatched candidates for each zone in your installation.

## Publishing a release

Set the next stable `MAJOR.MINOR.PATCH` number in `version.py` and push it to `main`. GitHub Actions runs the tests, builds the Windows executable, exercises a portable update and publishes a release tagged `vMAJOR.MINOR.PATCH` with the executable and its SHA-256 checksum. Pushing a matching version tag or rerunning the workflow manually also triggers the build. A published version is immutable in this workflow. Use a new version number for a new binary.

See [the Russian guide](README_RU.md) for a local build and [third-party notices](THIRD_PARTY.md) for the bundled components.
