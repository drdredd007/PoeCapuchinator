"""Install a local release fixture over a running one-file GUI on Windows."""
import ctypes
from ctypes import wintypes
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import updates
from version import VERSION


def windows_for(target):
    user=ctypes.windll.user32
    kernel=ctypes.windll.kernel32
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
    kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    windows=[]
    @ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
    def inspect(hwnd,_):
        title=ctypes.create_unicode_buffer(256)
        user.GetWindowTextW(hwnd,title,256)
        if title.value.startswith('PoE 2 View · '):
            pid=wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
            handle=kernel.OpenProcess(0x1000,False,pid)
            if handle:
                try:
                    name=ctypes.create_unicode_buffer(32768)
                    size=wintypes.DWORD(len(name))
                    if kernel.QueryFullProcessImageNameW(handle,0,name,ctypes.byref(size)) and Path(name.value)==target:
                        windows.append((pid.value,hwnd,title.value))
                finally:
                    kernel.CloseHandle(handle)
        return True
    user.EnumWindows(inspect,0)
    return windows


def wait_for(check,seconds=75):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        result=check()
        if result:
            return result
        time.sleep(.15)
    raise TimeoutError('Timed out waiting for '+check.__name__)


def fixture_install(src,target):
    digest=hashlib.sha256(src.read_bytes()).hexdigest()
    release=updates.Release(VERSION,'local release fixture',src.stat().st_size,digest)
    with patch.object(updates,'open_url',side_effect=lambda _:src.open('rb')):
        updates.install(release,target,lambda _:None)


def exercise(src,previous):
    with tempfile.TemporaryDirectory(prefix='PoE update ') as temp:
        root=Path(temp).resolve()
        folder=root/"PoE user's portable & maps"
        folder.mkdir()
        target=folder/'renamed editor.exe'
        shutil.copyfile(previous,target)
        env=dict(os.environ,APPDATA=str(root/'preferences'),LOCALAPPDATA=str(root/'local'),
                 PYINSTALLER_RESET_ENVIRONMENT='1')
        startup=subprocess.STARTUPINFO()
        startup.dwFlags=subprocess.STARTF_USESHOWWINDOW
        initial=subprocess.Popen([target],cwd=folder,env=env,startupinfo=startup)
        try:
            old=wait_for(lambda:windows_for(target))[0]
            subprocess.run([sys.executable,__file__,'--install-fixture',str(src),str(target)],
                           env=env,check=True,timeout=90)
            ctypes.windll.user32.PostMessageW(old[1],0x10,0,0)
            assert initial.wait(40)==0
            def replacement_ready():
                return [w for w in windows_for(target) if w[0]!=old[0] and w[2]=='PoE 2 View · '+VERSION]
            new=wait_for(replacement_ready)[0]
            wait_for(lambda:not list(folder.glob('.poe2-view-update-*')))
            assert hashlib.sha256(target.read_bytes()).digest()==hashlib.sha256(src.read_bytes()).digest()
            ctypes.windll.user32.PostMessageW(new[1],0x10,0,0)
            wait_for(lambda:not windows_for(target))
            def executable_released():
                try:
                    target.unlink(missing_ok=True)
                    return True
                except PermissionError:
                    return False
            wait_for(executable_released)
        finally:
            for _,hwnd,_ in windows_for(target):
                ctypes.windll.user32.PostMessageW(hwnd,0x10,0,0)
            if initial.poll() is None:
                initial.wait(30)
    print('Verified in-place replacement, relaunch, ready signal and cleanup.')


if __name__=='__main__':
    if sys.argv[1]=='--install-fixture':
        fixture_install(Path(sys.argv[2]),Path(sys.argv[3]))
    else:
        source=Path(sys.argv[1]).resolve()
        exercise(source,Path(sys.argv[2]).resolve() if len(sys.argv)>2 else source)
