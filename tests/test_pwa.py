import io, json, tempfile, threading, unittest, urllib.error, urllib.request
from pathlib import Path
from PIL import Image
import ledger as L
import server as S

class PWATests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.previous_db, cls.previous_origin = L.DB, S.ORIGIN
        cls.tmp = tempfile.TemporaryDirectory()
        L.DB = str(Path(cls.tmp.name) / 'pwa.sqlite')
        L.init()
        cls.server = S.ThreadingHTTPServer(('127.0.0.1', 0), S.Handler)
        cls.root = S.ORIGIN = 'http://127.0.0.1:' + str(cls.server.server_port)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        L.DB, S.ORIGIN = cls.previous_db, cls.previous_origin
        cls.tmp.cleanup()

    def fetch(self, path):
        try:
            with urllib.request.urlopen(self.root + path, timeout=5) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(), e.headers

    def test_manifest_and_icons(self):
        status, body, headers = self.fetch('/manifest.webmanifest')
        self.assertEqual(status, 200)
        self.assertIn('application/manifest+json', headers['Content-Type'])
        manifest = json.loads(body)
        self.assertEqual((manifest['id'], manifest['start_url'], manifest['scope'], manifest['display']), ('/', '/', '/', 'standalone'))
        self.assertEqual({i['sizes'] for i in manifest['icons']}, {'192x192', '512x512'})
        self.assertTrue(any(i['purpose'] == 'maskable' for i in manifest['icons']))
        for icon in manifest['icons'] + [{'src':'/icons/pocketledger-180.png','sizes':'180x180'}]:
            status, body, headers = self.fetch(icon['src'])
            self.assertEqual(status, 200)
            self.assertEqual(headers['Content-Type'], 'image/png')
            image = Image.open(io.BytesIO(body))
            self.assertEqual(image.size, tuple(map(int, icon['sizes'].split('x'))))
            image.verify()

    def test_install_routes_and_private_api(self):
        status, html, headers = self.fetch('/')
        self.assertEqual(status, 200)
        self.assertIn(b'rel="manifest" href="/manifest.webmanifest"', html)
        self.assertIn(b'rel="apple-touch-icon"', html)
        self.assertIn(b'data-install-app', html)
        self.assertIn(b'/pwa.js', html)
        for path in ['/pwa.js', '/sw.js']:
            status, body, headers = self.fetch(path)
            self.assertEqual(status, 200)
            self.assertIn('text/javascript', headers['Content-Type'])
            self.assertEqual(headers['Cache-Control'], 'no-store')
        status, _, headers = self.fetch('/api/state')
        self.assertEqual(status, 401)
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(self.fetch('/api/receipt?entry=1')[0], 401)

if __name__ == '__main__':
    unittest.main()
