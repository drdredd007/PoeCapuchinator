"""Per-user preferences, independent of the unpacked application location."""
import json
import math
import os
import smoother
from pathlib import Path


def location():
    if os.name=='nt':base=Path(os.environ.get('APPDATA') or Path.home()/'AppData'/'Roaming')
    else:base=Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')
    return base/'PoE2View'/'settings.json'


def defaults():
    return {'folder':'','zoom_on':True,'reveal_on':True,'zoom':1.6,'auto_apply':False,'refresh_campaign':True}


def load(path=None):
    result=defaults()
    try:
        data=json.loads(Path(path or location()).read_text(encoding='utf-8'))
        if isinstance(data.get('folder'),str):result['folder']=data['folder']
        if 'profile' in data:result['profile']=smoother.profile(data['profile'])
        for key in ['zoom_on','reveal_on','auto_apply','refresh_campaign']:
            if isinstance(data.get(key),bool):result[key]=data[key]
        z=float(data.get('zoom',1.6))
        if math.isfinite(z) and 1<=z<=2:result['zoom']=z
    except (OSError,ValueError,TypeError,AttributeError):pass
    return result


def save(data,path=None):
    p=Path(path or location());p.parent.mkdir(parents=True,exist_ok=True)
    temp=p.with_suffix('.tmp')
    with temp.open('w',encoding='utf-8') as f:
        json.dump(data,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
    os.replace(temp,p)
