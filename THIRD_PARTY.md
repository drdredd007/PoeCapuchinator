# Runtime and source components

The Python application is distributed under GPL-3.0-or-later. See [LICENSE.txt](LICENSE.txt).

The decoder comes from zao/ooz, commit `ff5aeb9e45e362e8d6bb1199aa82406285dd2a18`. Copyright (C) 2016 Powzix and subsequent contributors, GPL-3.0-or-later. SIMDe is included under its MIT license. Complete corresponding decoder sources, license files and build commands are in [native/decoder-source.zip](native/decoder-source.zip). The Windows x64 decoder shipped with 0.2 was exercised on the installed Steam game during 0.3 testing.

The optional GGPK helper is a separate .NET 10 executable. Its entry point and project file are in [ggpk/Program.cs](ggpk/Program.cs) and [ggpk/Pack.csproj](ggpk/Pack.csproj). The helper is distributed under AGPL-3.0-or-later. See [ggpk/LICENSE.txt](ggpk/LICENSE.txt). Build it with `dotnet build ggpk/Pack.csproj -c Release`. The package includes the managed Windows-tested runtime files and the source archives of the pinned dependencies.

- LibGGPK3.LibGGPK3 2.7.5, AGPL-3.0-or-later, commit `f2e1a39b3f99b4c1f35a6dd22754d43cc58d208c`. [Source archive](ggpk/sources/LibGGPK3-2.7.5.zip)
- aianlinb.SystemExtensions 1.8.0, MIT, commit `1f5e58edd5da4810d60cd7dfacbb62c8aaab0f4f`. [Source archive](ggpk/sources/SystemExtensions-1.8.0.zip)

The portable Windows executable includes CPython, Tcl/Tk, Pillow, the PyInstaller bootloader and a trimmed self-contained .NET 10.0.15 GGPK helper. Their license notices are included in the executable. The portable.spec file builds the GGPK helper from the included project. The Python source distribution uses a local Pillow installation. FMOD sample verification uses the installed Path of Exile 2 FMOD runtime. The package does not include game assets.

