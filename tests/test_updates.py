import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import updates


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.payload=b'example package'
        self.url=f'{updates.RELEASES}/download/v0.10.0/{updates.ASSET}'
        self.hash=hashlib.sha256(self.payload).hexdigest()
        self.asset={'name':updates.ASSET,'state':'uploaded','digest':'sha256:'+self.hash,
                    'size':len(self.payload),'browser_download_url':self.url}
        self.manifest={'tag_name':'v0.10.0','draft':False,'prerelease':False,'assets':[self.asset]}

    def check(self,current='0.9.9'):
        with patch.object(updates,'open_url',return_value=io.BytesIO(json.dumps(self.manifest).encode())):
            return updates.available(current)

    def test_numeric_version_and_stable_only(self):
        self.assertEqual(self.check().version,'0.10.0')
        self.assertIsNone(self.check('0.10.0'))
        self.assertIsNone(self.check('1.0.0'))
        self.manifest['prerelease']=True
        with self.assertRaises(ValueError): self.check()

    def test_untrusted_or_unverifiable_asset_is_refused(self):
        for overrides in ({'browser_download_url':'https://example.org/a.exe'},{'size':0},{'digest':None}):
            with self.subTest(overrides=overrides),patch.dict(self.asset,overrides),self.assertRaises(ValueError):
                self.check()

    def test_download_size_digest_and_cleanup(self):
        release=self.check()
        with tempfile.TemporaryDirectory() as td:
            target=Path(td)/'renamed.exe'
            target.write_bytes(b'current binary')
            for bad in (b'',b'X'*release.size,self.payload+b'!'):
                with patch.object(updates,'open_url',return_value=io.BytesIO(bad)),self.assertRaises(ValueError):
                    updates.download(release,target,lambda s:None)
                self.assertEqual(list(Path(td).iterdir()),[target])
            with patch.object(updates,'open_url',return_value=io.BytesIO(self.payload)):
                stage=updates.download(release,target,lambda s:None)
            self.assertEqual((stage/'new.exe').read_bytes(),self.payload)
            self.assertEqual(target.read_bytes(),b'current binary')

    def test_redirect_must_stay_on_https_github_hosts(self):
        for url in ('http://github.com/x','https://github.com.example.com/x','https://github.com:9090/x',
                    'https://name@github.com/x'):
            with self.subTest(url=url),self.assertRaises(ValueError):
                updates.ReleaseRedirect().redirect_request(None,None,302,'',{},url)
