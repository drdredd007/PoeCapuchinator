"""Stable Windows releases of the portable editor, distributed by its own repository."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

from version import VERSION


REPOSITORY = 'drdredd007/PoeCapuchinator'
RELEASES = 'https://github.com/' + REPOSITORY + '/releases'
LATEST = 'https://api.github.com/repos/' + REPOSITORY + '/releases/latest'
ASSET = 'PoE2-View.exe'
MAX_SIZE = 128 * 1024 * 1024
ALLOWED_HOSTS = {'api.github.com','github.com','release-assets.githubusercontent.com',
                 'objects.githubusercontent.com','github-releases.githubusercontent.com'}


def version_tuple(text):
    if not isinstance(text,str) or not re.fullmatch(r'(?:0|[1-9]\d{0,7})(?:\.(?:0|[1-9]\d{0,7})){2}',text,re.ASCII):
        raise ValueError('The release has an unsupported version number.')
    return tuple(map(int,text.split('.')))


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    size: int
    digest: str


class ReleaseRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        dest=urlsplit(newurl)
        if (dest.scheme!='https' or dest.hostname not in ALLOWED_HOSTS or dest.port not in (443,None)
                or dest.username is not None or dest.password is not None):
            raise ValueError('GitHub returned an unexpected download location.')
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def open_url(url):
    request=Request(url,headers={'User-Agent':'PoE2-View/'+VERSION})
    try:
        return build_opener(ReleaseRedirect()).open(request,timeout=25)
    except HTTPError as exc:
        if exc.code in (403,429):
            raise ValueError('GitHub declined the request. Try checking for updates later.') from exc
        raise
    except URLError as exc:
        raise ValueError('Cannot reach GitHub. Check your connection and try again.') from exc


def available(current=VERSION):
    try:
        with open_url(LATEST) as response:
            raw=response.read(1024*1024+1)
    except HTTPError as exc:
        if exc.code==404:
            raise ValueError('No published release is available yet.') from exc
        raise
    if len(raw)>1024*1024:
        raise ValueError('The GitHub release response is too large.')
    data=json.loads(raw)
    if not isinstance(data,dict) or data.get('draft') is not False or data.get('prerelease') is not False:
        raise ValueError('GitHub did not return a stable release.')
    tag=data.get('tag_name','')
    if not isinstance(tag,str) or not tag.startswith('v'):
        raise ValueError('The release tag must start with v.')
    version=tag[1:]
    if version_tuple(version)<=version_tuple(current):
        return None
    url=f'{RELEASES}/download/{tag}/{ASSET}'
    entries=[entry for entry in data.get('assets',[]) if entry.get('name')==ASSET and entry.get('state')=='uploaded']
    if len(entries)!=1 or entries[0].get('browser_download_url')!=url:
        raise ValueError('The Windows executable is missing from this release.')
    size,digest=entries[0].get('size'),entries[0].get('digest')
    if type(size) is not int or not 0<size<=MAX_SIZE or not re.fullmatch(r'sha256:[a-f0-9]{64}',digest or ''):
        raise ValueError('The release has no valid size or SHA-256 digest.')
    return Release(version,url,size,digest[7:])


def download(release,target,report):
    stage=Path(tempfile.mkdtemp(prefix='.poe2-view-update-',dir=target.parent))
    try:
        total=0
        last=-1
        digest=hashlib.sha256()
        with open_url(release.url) as src,(stage/'new.exe').open('xb') as dst:
            while block:=src.read(256*1024):
                total+=len(block)
                if total>release.size:
                    raise ValueError('Download exceeds the published file size.')
                digest.update(block)
                dst.write(block)
                percent=total*100//release.size
                if percent//5!=last:
                    report(f'Downloading {release.version}… {percent}%')
                    last=percent//5
            dst.flush()
            os.fsync(dst.fileno())
        if total!=release.size or digest.hexdigest()!=release.digest:
            raise ValueError('Update verification failed. Please download the release again.')
        return stage
    except BaseException:
        shutil.rmtree(stage,ignore_errors=True)
        raise


def install(release,target,report):
    stage=download(release,target,report)
    try:
        powershell=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
        script=(Path(__file__).parent/'install_update.ps1').read_text(encoding='utf-8')
        env=dict(os.environ,POE_VIEW_TARGET=str(target),POE_VIEW_STAGE=str(stage),
                 POE_VIEW_SHA=release.digest,POE_VIEW_PID=str(os.getpid()),
                 PYINSTALLER_RESET_ENVIRONMENT='1')
        process=subprocess.Popen([str(powershell),'-NoLogo','-NoProfile','-NonInteractive','-Command',script],
                                 stdout=subprocess.PIPE,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,
                                 cwd=target.parent,env=env,creationflags=subprocess.CREATE_NO_WINDOW)
        with process.stdout as output:
            line=output.readline().strip()
            if line!=b'READY':
                raise ValueError('Cannot start the update installer. '+line.decode(errors='replace')[:240])
    except BaseException:
        shutil.rmtree(stage,ignore_errors=True)
        raise


def portable():
    return os.name=='nt' and getattr(sys,'frozen',False)


def signal_ready():
    name=os.environ.pop('POE_VIEW_READY',None)
    if os.name!='nt' or not name or not re.fullmatch(r'Local\\PoE2ViewReady-[0-9a-f]{32}',name):
        return
    import ctypes
    from ctypes import wintypes
    dll=ctypes.WinDLL('kernel32',use_last_error=True)
    dll.OpenEventW.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.LPCWSTR]
    dll.OpenEventW.restype=wintypes.HANDLE
    dll.SetEvent.argtypes=[wintypes.HANDLE]
    dll.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=dll.OpenEventW(2,False,name)
    if handle:
        try: dll.SetEvent(handle)
        finally: dll.CloseHandle(handle)
