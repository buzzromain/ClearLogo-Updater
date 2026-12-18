"""No Plex credentials or external network needed. Exercise real PlexAPI over loopback HTTP."""

import base64
import contextlib
import importlib.util
import io
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from xml.etree.ElementTree import SubElement
from defusedxml import ElementTree as ET

import requests
from plexapi.server import PlexServer
from plexapi.video import Season, Show, Movie

import clearlogo
import plex_artwork as artwork

ROOT = Path(__file__).resolve().parents[1]
TOKEN = 'dummy-test-token'
URL = 'https://image.example.invalid/logo.png?size=original&name=A+B'
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR4nGNgAAIAAAUAAXpeqz8AAAAASUVORK5CYII=')
JPEG = base64.b64decode('/9j/4AAQSkZJRgABAgAAAQABAAD//gAQTGF2YzYyLjExLjEwMAD/2wBDAAgEBAQEBAUFBQUFBQYGBgYGBgYGBgYGBgYHBwcICAgHBwcGBgcHCAgICAkJCQgICAgJCQoKCgwMCwsODg4RERT/xABLAAEBAAAAAAAAAAAAAAAAAAAACAEBAAAAAAAAAAAAAAAAAAAAABABAAAAAAAAAAAAAAAAAAAAABEBAAAAAAAAAAAAAAAAAAAAAP/AABEIABAAEAMBIgACEQADEQD/2gAMAwEAAhEDEQA/AJ/AB//Z')
SHOW = '<Directory type="show" ratingKey="10798" key="/library/metadata/10798/children" title="Example show" childCount="2" librarySectionID="1"><Location path="/tv/Example show"/></Directory>'
SEASON = '<Directory type="season" ratingKey="10799" key="/library/metadata/10799/children" index="1" title="Localized season" parentTitle="Example show" parentRatingKey="10798" leafCount="1" librarySectionID="1"/>'
SPECIAL = SEASON.replace('10799', '10797').replace('index="1"', 'index="0"').replace('Localized season', 'Specials')
MOVIE = '<Video type="movie" ratingKey="200" key="/library/metadata/200" title="Example movie"><Media><Part file="/movies/Example movie/movie.mkv"/></Media></Video>'


def container(*items):
    return f'<MediaContainer size="{len(items)}">{"".join(items)}</MediaContainer>'


class FakePMS:
    def __init__(self):
        self.calls = []
        self.statuses = {}
        self.refs = {}
        self.mode = 'changed'
        self.read_status = 200
        self.wrote = False
        self.lock_status = 200
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def handle_request(self):
                url = urlsplit(self.path)
                path = url.path
                data = self.rfile.read(int(self.headers.get('Content-Length', 0)))
                params = parse_qs(url.query)
                owner.calls.append((self.command, path, params, data, self.headers.get('X-Plex-Token')))
                status, body = 200, '<MediaContainer size="0"/>'
                parts = path.split('/')
                key = parts[3] if path.startswith('/library/metadata/') else None
                route = parts[4] if key and len(parts) > 4 else None
                if self.command == 'POST':
                    status = owner.statuses.get(route, 200)
                    body = 'accepted' if status == 200 else f'rejected {status}; X-Plex-Token={TOKEN}'
                    if status == 200:
                        owner.wrote = True
                        kind = next(k for k, spec in artwork.ARTWORK.items() if route in spec.routes)
                        if owner.mode == 'changed':
                            owner.refs[(key, kind)] = f'/library/metadata/{key}/{artwork.ARTWORK[kind].field}/123'
                elif self.command == 'PUT':
                    status = owner.lock_status
                elif path == '/':
                    body = '<MediaContainer friendlyName="Simulated PMS" version="1.43.0" machineIdentifier="test"/>'
                elif path == '/library':
                    body = '<MediaContainer identifier="com.plexapp.plugins.library"/>'
                elif path == '/library/sections':
                    body = container('<Directory key="1" type="show" title="TV"><Location id="1" path="/tv"/></Directory>')
                elif path == '/library/sections/1/all':
                    body = container(SHOW)
                elif key == '10798' and route == 'children':
                    body = container(SEASON, SPECIAL)
                elif key in ('10799', '10797') and route == 'children':
                    folder = 'Unusual season folder' if key == '10799' else 'Specials'
                    body = container(f'<Video type="episode" ratingKey="10800" key="/library/metadata/10800" title="Episode" index="1" parentRatingKey="{key}"><Media><Part file="/tv/Example show/{folder}/episode.mkv"/></Media></Video>')
                elif key and route is None:
                    status = owner.read_status if owner.wrote else 200
                    element = ET.fromstring({'10799': SEASON, '10797': SPECIAL, '10798': SHOW, '200': MOVIE}[key])
                    for (ref_key, kind), ref in owner.refs.items():
                        if ref_key == key:
                            SubElement(element, 'Image', type=artwork.ARTWORK[kind].image_types[0], url=ref)
                    if owner.mode == 'inherited' and key == '10799':
                        SubElement(element, 'Image', type='clearLogo', url='/library/metadata/10798/clearLogo/1')
                    body = container(ET.tostring(element, encoding='unicode'))
                elif key and route in ('clearLogos', 'posters', 'arts', 'squareArts'):
                    kind = next(k for k, spec in artwork.ARTWORK.items() if route in spec.routes)
                    if (key, kind) in owner.refs or (owner.mode in ('choice-only', 'inherited') and owner.wrote):
                        body = container('<Photo ratingKey="upload://logo.png" selected="1"/>')
                else:
                    status = 404
                self.send_response(status)
                self.send_header('Content-Type', 'text/xml')
                self.end_headers()
                self.wfile.write(body.encode())

            do_GET = do_POST = do_PUT = handle_request

        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.httpd.server_port}'
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join()

    def writes(self):
        return [call for call in self.calls if call[0] != 'GET']


class UploadTests(unittest.TestCase):
    def setUp(self):
        self.pms = FakePMS()
        self.addCleanup(self.pms.close)
        self.plex = PlexServer(self.pms.url, TOKEN)
        self.season = Season(self.plex, ET.fromstring(SEASON))
        self.output = io.StringIO()
        self.enterContext(contextlib.redirect_stdout(self.output))

    def upload(self, kind='clearLogo', source=None, item=None):
        return artwork.upload_artwork(item or self.season, kind, source or {'url': URL})

    def test_url_upload_uses_season_and_reports_http(self):
        self.assertEqual(self.upload(), 'uploaded')
        self.assertEqual(self.pms.writes(), [('POST', '/library/metadata/10799/clearLogos', {'url': [URL]}, b'', TOKEN)])
        self.assertEqual(sum(call[1] == '/library/metadata/10799/clearLogos' and call[0] == 'GET' for call in self.pms.calls), 2)
        output = self.output.getvalue()
        for text in ('HTTP 200', 'Response: accepted', 'Before upload', 'After upload', 'Experimental', 'Client display is not verified'):
            self.assertIn(text, output)

    def test_all_artwork_types_and_raw_file_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / 'season.png'
            file.write_bytes(PNG)
            for kind, spec in artwork.ARTWORK.items():
                with self.subTest(kind=kind):
                    self.pms.statuses = {spec.routes[0]: 405} if len(spec.routes) > 1 else {}
                    self.assertEqual(self.upload(kind, artwork.parse_source(str(file))), 'uploaded')
                    method, path, params, data, token = self.pms.writes()[-1]
                    self.assertEqual(path, f'/library/metadata/10799/{spec.routes[1 if len(spec.routes) > 1 else 0]}')
                    self.assertEqual((method, params, data, token), ('POST', {}, PNG, TOKEN))

    def test_fallback_status_codes_and_redaction(self):
        for status in (400, 404, 405, 406, 500, 502):
            with self.subTest(status=status):
                self.pms.statuses = {'clearLogos': status, 'clearLogo': status}
                self.pms.calls.clear()
                self.assertEqual(self.upload(), 'failed')
                self.assertEqual([call[1].split('/')[-1] for call in self.pms.writes()], ['clearLogos', 'clearLogo'])
                self.assertIn(f'HTTP {status}', self.output.getvalue())
                self.assertIn(f'rejected {status}', self.output.getvalue())
        self.assertNotIn(TOKEN, self.output.getvalue())
        self.assertIn('Try downloading it locally', self.output.getvalue())

    def test_missing_method_falls_back_to_plural_then_singular(self):
        self.pms.statuses = {'clearLogos': 404}
        with patch.object(Season, 'uploadLogo', None):
            self.assertEqual(self.upload(), 'uploaded')
        self.assertEqual([call[1].split('/')[-1] for call in self.pms.writes()], ['clearLogos', 'clearLogo'])

    def test_non_route_error_no_retry(self):
        for status in (401, 403, 302):
            with self.subTest(status=status):
                self.pms.calls.clear()
                self.pms.statuses = {'clearLogos': status}
                self.assertEqual(self.upload(), 'failed')
                self.assertEqual(len(self.pms.writes()), 1)

    def test_acceptance_without_target_reference(self):
        for mode in ('unchanged', 'choice-only', 'inherited'):
            with self.subTest(mode=mode):
                self.pms.mode = mode
                self.pms.wrote = False
                self.assertEqual(self.upload(), 'accepted_not_visible')
        self.assertIn('choices listed=1', self.output.getvalue())

    def test_verification_failure_and_unchanged_existing_artwork(self):
        self.pms.read_status = 404
        self.assertEqual(self.upload(), 'accepted_not_visible')
        self.pms.read_status = 200
        self.assertEqual(self.upload(), 'accepted_not_visible')

    def test_network_errors_do_not_retry_post(self):
        for error in (requests.exceptions.SSLError('bad certificate'), requests.exceptions.Timeout('timeout'), requests.exceptions.ConnectionError('offline')):
            with self.subTest(error=error), patch.object(self.plex._session, 'post', side_effect=error, __name__='post') as post:
                self.assertEqual(self.upload(), 'failed')
                post.assert_called_once()
        self.assertIn('TLS error', self.output.getvalue())
        self.assertIn('Network timeout', self.output.getvalue())
        self.assertIn('Network connection error', self.output.getvalue())

    def test_lock_uses_correct_field_and_target(self):
        self.assertTrue(artwork.lock_artwork(self.season, 'clearLogo'))
        self.assertEqual(self.pms.writes()[-1][2]['clearLogo.locked'], ['1'])
        self.assertEqual(self.pms.writes()[-1][2]['id'], ['10799'])
        self.assertTrue(artwork.lock_artwork(self.season, 'banner'))
        self.assertEqual(self.pms.writes()[-1][1:3], ('/library/metadata/10799', {'banner.locked': ['1']}))
        self.pms.lock_status = 400
        self.assertFalse(artwork.lock_artwork(self.season, 'poster'))
        self.assertEqual(self.pms.writes()[-1][2], {'thumb.locked': ['1']})

    def test_existing_movie_and_show_logo_upload(self):
        for cls, xml, key in ((Show, SHOW, '10798'), (Movie, MOVIE, '200')):
            with self.subTest(cls=cls):
                item = cls(self.plex, ET.fromstring(xml))
                self.assertEqual(self.upload(item=item), 'uploaded')
                self.assertEqual(self.pms.writes()[-1][1], f'/library/metadata/{key}/clearLogos')
        self.assertNotIn('Experimental', self.output.getvalue())

    def test_interactive_flow_confirm_and_lock(self):
        show = Show(self.plex, ET.fromstring(SHOW))
        with patch('builtins.input', side_effect=['1', '', URL, 'y', 'y']):
            self.assertTrue(clearlogo.update_logo(show))
        self.assertEqual(self.pms.writes()[0][1], '/library/metadata/10799/clearLogos')
        self.assertEqual(self.pms.writes()[-1][0], 'PUT')
        self.assertIn('uploaded=1, accepted_not_visible=0, failed=0', self.output.getvalue())


class SelectionTests(unittest.TestCase):
    def test_season_index_all_specials_and_whole(self):
        season = SimpleNamespace(index=1, title='Localized', leafCount=8)
        special = SimpleNamespace(index=0, title='Specials', leafCount=1)
        show = SimpleNamespace(type='show', seasons=lambda: [season, special])
        for inputs, expected in [(['1'], [season]), (['all'], [season]), (['0', 'specials', '0'], [special]), (['specials', 'all'], [special, season]), ([''], [show]), (['q'], [])]:
            with self.subTest(inputs=inputs), patch('builtins.input', side_effect=inputs), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(artwork.select_targets(show), expected)
        movie = SimpleNamespace(type='movie')
        self.assertEqual(artwork.select_targets(movie), [movie])

    def test_artwork_selection_and_source_validation(self):
        for inputs, expected in [([''], 'clearLogo'), (['invalid', 'SquareArt'], 'squareArt'), (['poster'], 'poster'), (['q'], None)]:
            with patch('builtins.input', side_effect=inputs), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(artwork.select_artwork(), expected)
        self.assertEqual(artwork.parse_source(URL), {'url': URL})
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / 'bad.png'
            file.write_text('not an image')
            for invalid in (str(file), str(file.with_suffix('.jpg')), 'https://', 'ftp://example.invalid/logo.png'):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    artwork.parse_source(invalid)


class BulkTests(unittest.TestCase):
    def setUp(self):
        self.pms = FakePMS()
        self.addCleanup(self.pms.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.media = self.root / 'media'
        self.show = self.media / 'Example show'
        self.season = self.show / 'Unusual season folder'
        self.special = self.show / 'Specials'
        self.fallback = self.show / 'Season 01'
        for folder in (self.season, self.special, self.fallback):
            folder.mkdir(parents=True)
        for file in (self.show / 'logo.png', self.season / 'Season01-clearlogo.png', self.special / 'Season00-logo.png', self.fallback / 'Season01.jpg'):
            file.write_bytes(PNG if file.suffix == '.png' else JPEG)
        (self.root / 'config.json').write_text(json.dumps({'plex_url': self.pms.url, 'plex_token': TOKEN}))
        self.mapping = self.root / 'local-mapping.json'
        self.mapping.write_text(json.dumps({'/tv': str(self.media)}))

    def run_cli(self, *args, input=None):
        result = subprocess.run([sys.executable, str(ROOT / 'local-clearlogo.py'), *args], cwd=self.root, input=input, text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn(TOKEN, result.stdout + result.stderr)
        return result.stdout

    def test_dry_run_real_cli(self):
        original = self.mapping.read_text()
        out = self.run_cli('--dry-run', '--include-seasons', '--season-artwork', 'clearLogo', '--season-artwork', 'poster')
        self.assertIn('ratingKey=10799, artwork=clearLogo', out)
        self.assertIn('Unusual season folder/Season01-clearlogo.png', out)
        self.assertIn('ratingKey=10799, artwork=poster', out)
        self.assertIn('Season 01/Season01.jpg', out)
        self.assertNotIn('ratingKey=10797', out)
        self.assertEqual(self.pms.writes(), [])
        self.assertEqual(self.mapping.read_text(), original)
        print('\n--- Simulated PMS: actual CLI dry-run ---\n' + out)

    def test_dry_run_clear_mapping_does_not_write(self):
        original = self.mapping.read_text()
        self.run_cli('--dry-run', '--clear-mapping', input=str(self.media) + '\n')
        self.assertEqual(self.mapping.read_text(), original)
        self.assertEqual(self.pms.writes(), [])

    def test_default_and_include_specials(self):
        out = self.run_cli('--dry-run')
        self.assertIn('ratingKey=10798', out)
        self.assertNotIn('ratingKey=10799', out)
        out = self.run_cli('--dry-run', '--include-seasons', '--include-specials')
        self.assertIn('ratingKey=10797', out)
        self.assertNotIn('artwork=poster', out)
        self.assertEqual(self.pms.writes(), [])

    def test_search_mode_allows_explicit_poster_upload(self):
        out = self.run_cli('--search', '--season-artwork', 'poster', input='Example show\nn\n')
        self.assertIn('uploaded: 2', out)
        self.assertEqual(self.pms.writes()[-1][1:5], ('/library/metadata/10799/posters', {}, JPEG, TOKEN))
        self.assertNotIn('Experimental', out)

    def test_existing_show_logo_does_not_prevent_season_update(self):
        self.pms.refs[('10798', 'clearLogo')] = '/library/metadata/10798/clearLogo/1'
        out = self.run_cli('--include-seasons')
        self.assertIn('uploaded: 1', out)
        self.assertEqual([c[1] for c in self.pms.writes()], ['/library/metadata/10799/clearLogos'])

    def test_mapping_boundaries_and_windows_paths(self):
        spec = importlib.util.spec_from_file_location('local_clearlogo', ROOT / 'local-clearlogo.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertIsNone(module.mapped_folder(module.remote_path('/tv-other/show'), {'/tv': self.media}))
        self.assertEqual(module.mapped_folder(module.remote_path(r'C:\TV\Show\Season 01'), {r'C:\TV': self.media}), self.media / 'Show' / 'Season 01')


if __name__ == '__main__':
    unittest.main()
