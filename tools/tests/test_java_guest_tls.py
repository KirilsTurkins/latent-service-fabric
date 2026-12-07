"""Public trust and capability selection at the independent Java project boundary."""
from pathlib import Path
import ssl
import tempfile
import unittest

from tools import java_capsule_project as project
from tools.java_guest import tls
from tools.rust_capsule_project import ROOT, snapshot


class GuestTlsProject(unittest.TestCase):
    def test_create_captures_one_public_anchor_and_declares_required_imports(self):
        public_ca = ROOT / 'tools/tests/fixtures/nuget-public-ca.pem'
        der = ssl.PEM_cert_to_DER_cert(public_ca.read_text(encoding='ascii'))
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            source = root / 'public.der'
            source.write_bytes(der)
            app = project.create(root / 'client', 'greeting', tls_ca=source)
            files = snapshot(app)
            selected, _, _ = project.validate(files)
            self.assertEqual(selected['guestTls'], tls.PROFILE)
            self.assertEqual(selected['runtimeProfile'], project.FIBER_IO_PROFILE)
            self.assertEqual(files[tls.CA_PATH], der)
            for capability in ('latent:random/random@0.1.0', 'latent:network/streams@0.1.0',
                               'latent:network-named-ipv4/addresses@0.1.0'):
                self.assertIn(('import ' + capability + ';').encode(), files['wit/world.wit'])
            for bad in (b'', der + der, b'not a certificate'):
                with self.subTest(length=len(bad)), self.assertRaises(ValueError):
                    project.validate({**files, tls.CA_PATH: bad})
