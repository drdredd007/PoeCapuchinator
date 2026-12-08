# Build on Windows x64 with Python 3.14, Pillow 12.2 and PyInstaller 6.22.
from pathlib import Path
import json
import shutil
import subprocess
import sys
import PIL
from PyInstaller.config import CONF

root = Path(SPECPATH)
helper = Path(CONF['workpath'])/'ggpk-source'
helper.mkdir(parents=True,exist_ok=True)
for name in ('Pack.csproj','Program.cs'):
    shutil.copyfile(root/'ggpk'/name,helper/name)
subprocess.run(['dotnet','publish',str(helper/'Pack.csproj'),'-c','Release','-r','win-x64',
                '--self-contained','true','-p:RuntimeFrameworkVersion=10.0.15','-p:PublishTrimmed=true',
                '-p:PublishSingleFile=true','-p:IncludeNativeLibrariesForSelfExtract=true',
                '-p:DebugType=none','-o',str(helper/'portable')],check=True)
data = [(str(root/'analysis'/'campaign_landmarks.json'), 'analysis'),
        (str(root/'landmark_tiles.hlsl'), '.'),
        (str(root/'install_update.ps1'), '.'),
        (str(root/'view.ico'), '.'), (str(root/'LICENSE.txt'), '.'),
        (str(root/'THIRD_PARTY.md'), '.'), (str(helper/'portable'/'Pack.exe'), 'ggpk/portable')]
folders=json.loads((helper/'obj'/'project.assets.json').read_text(encoding='utf-8-sig'))['packageFolders']
runtime=next(Path(folder)/'microsoft.netcore.app.runtime.win-x64'/'10.0.15' for folder in folders
             if (Path(folder)/'microsoft.netcore.app.runtime.win-x64'/'10.0.15'/'LICENSE.TXT').is_file())
for name in ('LICENSE.TXT','THIRD-PARTY-NOTICES.TXT'):
    data.append((str(runtime/name),'licenses/dotnet'))
for name in ('Pack.csproj','Program.cs','LICENSE.txt'):
    data.append((str(root/'ggpk'/name), 'ggpk'))
for name in ('LICENSE.txt','LICENSE'):
    license_path = Path(sys.base_prefix)/name
    if license_path.is_file():
        data.append((str(license_path),'licenses/python'))
import importlib.metadata
for package in ('pillow','pyinstaller'):
    distribution=importlib.metadata.distribution(package)
    for path in distribution.files or ():
        if '.dist-info/licenses/' in str(path).lower().replace('\\','/'):
            data.append((str(distribution.locate_file(path)),'licenses/'+package))
for pkg in Path(sys.base_prefix,'tcl').glob('*'):
    for license_path in pkg.glob('license.terms'):
        data.append((str(license_path),'licenses/'+pkg.name))

formats = {'BmpImagePlugin','DdsImagePlugin','IcoImagePlugin','PngImagePlugin'}
unused = ['PIL.'+p.stem for p in Path(PIL.__file__).parent.glob('*ImagePlugin.py') if p.stem not in formats]
a = Analysis([str(root/'app.py')], pathex=[str(root)],
             binaries=[(str(root/'native'/'ooz.dll'),'native')], datas=data,
             hiddenimports=['PIL.'+name for name in sorted(formats)], excludes=unused)
pyz = PYZ(a.pure)
exe = EXE(pyz,a.scripts,a.binaries,a.datas,[],name='PoE2-View',console=False,
          icon=str(root/'view.ico'),upx=False)
