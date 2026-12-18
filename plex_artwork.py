"""Shared targeting, upload and verification for Plex artwork."""

import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, quote_plus, urlsplit
from xml.etree.ElementTree import ParseError

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException
import plexapi
import requests
from plexapi.exceptions import PlexApiException
from plexapi.server import PlexServer


@dataclass(frozen=True)
class Artwork:
    upload: str
    lock: str
    routes: tuple
    field: str
    image_types: tuple


ARTWORK = {
    'clearLogo': Artwork('uploadLogo', 'lockLogo', ('clearLogos', 'clearLogo'), 'clearLogo', ('clearLogo',)),
    'poster': Artwork('uploadPoster', 'lockPoster', ('posters', 'poster', 'thumb'), 'thumb', ('coverPoster', 'poster', 'thumb')),
    'art': Artwork('uploadArt', 'lockArt', ('arts', 'art'), 'art', ('background', 'art')),
    'squareArt': Artwork('uploadSquareArt', 'lockSquareArt', ('squareArts', 'squareArt'), 'squareArt', ('backgroundSquare', 'squareArt')),
    'banner': Artwork('uploadBanner', 'lockBanner', ('banner',), 'banner', ('banner',)),
}

# These statuses are explicit API failures, not ambiguous network failures.
FALLBACK_CODES = {400, 404, 405, 406, 500, 502}
ERRORS = (PlexApiException, requests.RequestException, OSError, ValueError, AttributeError, NotImplementedError, ParseError, DefusedXmlException)
EXPERIMENTAL = 'Experimental: season clear logos are not officially supported by Plex; an accepted upload may not be displayed.'


def redact(value, server=None, token=None):
    """Never print credentials, including those echoed in Plex errors."""
    text = str(value)
    secret = token or getattr(server, '_token', None)
    if secret:
        for form in {secret, quote(secret, safe=''), quote_plus(secret)}:
            text = text.replace(form, '[REDACTED]')
    return re.sub(r'(?i)((?:x-plex-token|plex_token|token)(?:=|%3d|["\']\s*:\s*["\']))[^&\s"\'<>]+', r'\1[REDACTED]', text)


def error_message(error, server=None, token=None):
    if isinstance(error, requests.exceptions.SSLError):
        kind = 'TLS error (request did not reach the Plex API)'
    elif isinstance(error, requests.exceptions.Timeout):
        kind = 'Network timeout (request outcome unknown)'
    elif isinstance(error, requests.exceptions.ConnectionError):
        kind = 'Network connection error'
    else:
        kind = type(error).__name__
    return redact(f'{kind}: {error}', server, token)


def connect_plex(url, token):
    """Use PlexAPI's session, authentication and TLS settings for all requests."""
    try:
        version = tuple(int(part) for part in plexapi.__version__.split('.')[:3])
        if version < (4, 18, 3):
            print('Warning: PlexAPI >= 4.18.3 is recommended; missing methods will use HTTP fallback.')
        print(f'Connecting to Plex server {redact(url, token=token)}...')
        plex = PlexServer(url, token, timeout=30)
        print(f'Connected to Plex server: {plex.friendlyName} (Version: {plex.version})')
        return plex
    except ERRORS as error:
        print(f'Error connecting to Plex: {error_message(error, token=token)}')
        print('Check URL, token, server status and network connection.')
        return None


def seasons_for(show, include_specials=False):
    return sorted((s for s in show.seasons() if include_specials or s.index != 0), key=lambda s: s.index)


def select_targets(item):
    """Return the original movie/show, or seasons selected by numeric index."""
    if item.type != 'show':
        return [item]
    seasons = seasons_for(item, include_specials=True)
    include_specials = False
    while True:
        print('\n[whole] Entire show (default)')
        print('[all] All listed seasons')
        for season in seasons:
            if season.index == 0 and not include_specials:
                continue
            print(f'[{season.index}] {season.title} ({season.leafCount} episodes)')
        print('[specials] ' + ('Hide' if include_specials else 'Include') + ' season 0 (specials)')
        choice = input('Select season index, whole, all, specials or q: ').strip().lower()
        if choice in ('', 'whole'):
            return [item]
        if choice == 'q':
            return []
        if choice == 'specials':
            include_specials = not include_specials
            continue
        eligible = [s for s in seasons if include_specials or s.index != 0]
        if choice == 'all' and eligible:
            return eligible
        if choice.isdigit():
            for season in eligible:
                if season.index == int(choice):
                    return [season]
        print('Invalid selection or no eligible seasons.')


def select_artwork():
    while True:
        choice = input('Artwork [clearLogo (default), poster, art, squareArt, banner; q to cancel]: ').strip().lower()
        if choice == 'q':
            return None
        for name in ARTWORK:
            if not choice or choice == name.lower():
                return name
        print('Invalid artwork type.')


def parse_source(value):
    """Return PlexAPI keyword arguments for an HTTP(S) URL or PNG/JPEG file."""
    if not value:
        raise ValueError('Enter an image URL or file path.')
    if value.lower().startswith(('http://', 'https://')):
        if not urlsplit(value).hostname:
            raise ValueError('Enter a valid HTTP(S) image URL.')
        return {'url': value}
    path = Path(value).expanduser()
    if path.suffix.lower() not in ('.png', '.jpg', '.jpeg') or not path.is_file():
        raise ValueError('Enter an existing PNG or JPEG file, or an HTTP(S) image URL.')
    with path.open('rb') as image:
        header = image.read(8)
    if not (header == b'\x89PNG\r\n\x1a\n' if path.suffix.lower() == '.png' else header.startswith(b'\xff\xd8\xff')):
        raise ValueError('File header does not match the PNG/JPEG extension.')
    return {'filepath': str(path)}


def describe_target(item, kind, source):
    index = f', index={item.index}' if item.type == 'season' else ''
    parent = f'{item.parentTitle} / ' if item.type == 'season' and getattr(item, 'parentTitle', None) else ''
    return redact(f'{item.type}: {parent}{item.title}{index}, ratingKey={item.ratingKey}, '
                  f'artwork={kind}, source={next(iter(source.values()))}', item._server)


def warn_experimental(item, kind):
    if item.type == 'season' and kind == 'clearLogo':
        print(EXPERIMENTAL)


def metadata_path(item):
    return f'/library/metadata/{int(item.ratingKey)}'


def raw_request(item, method, path, headers=None, **kwargs):
    server = item._server
    print(f'  {method} {path}')
    response = server._session.request(method, server.url(path, includeToken=False),
                                       headers=server._headers(Accept='application/xml', **(headers or {})),
                                       timeout=server._timeout, allow_redirects=False, **kwargs)
    report_response(response, server, show_body=method != 'GET')
    return response


def report_response(response, server, show_body=False):
    print(f'  HTTP {response.status_code}')
    if show_body or not 200 <= response.status_code < 300:
        print(f'  Response: {redact(response.text, server) or "(empty body)"}')
    if response.status_code == 502:
        print('  Plex could not fetch the image. Try downloading it locally and uploading the file.')
    elif response.status_code == 406:
        print('  Plex rejected the image body or format.')


def call_plexapi(item, name, **kwargs):
    """Capture the real HTTP response even if PlexAPI returns only the object.

    Response hooks are temporary: the scripts are synchronous and share a session.
    A successful non-XML response can cause PlexAPI's XML parsing to fail; the HTTP
    response is still authoritative for acceptance and must not trigger a retry.
    """
    method = getattr(item, name, None)
    if not callable(method):
        return None
    session = item._server._session
    responses = []

    def capture(response, *args, **kwargs):
        if response.request.method in ('POST', 'PUT'):
            responses.append(response)
            report_response(response, item._server, show_body=True)
            if 300 <= response.status_code < 400:
                # Do not follow a write redirect or forward Plex's token to another host.
                raise PlexApiException('Artwork write redirect refused')

    session.hooks['response'].append(capture)
    try:
        method(**kwargs)
    except (AttributeError, NotImplementedError) as error:
        print(f'  {name} unavailable: {error_message(error, item._server)}')
        if not responses:
            return None
    except (PlexApiException, ParseError) as error:
        if not responses:
            raise
    finally:
        session.hooks['response'].remove(capture)
    if not responses:
        raise ValueError(f'{name} returned without an HTTP response; cannot verify acceptance.')
    return responses[-1]


def own_reference(item, ref):
    """Exclude references pointing at another metadata item (e.g. the show)."""
    if not ref:
        return False
    match = re.search(r'/library/metadata/(\d+)(?:/|$)', ref)
    return not match or match.group(1) == str(item.ratingKey)


def metadata_refs(item, kind, element):
    spec = ARTWORK[kind]
    refs = {element.get(spec.field)}
    refs.update(image.get('url') for image in element.findall('Image') if image.get('type') in spec.image_types)
    return frozenset(ref for ref in refs if own_reference(item, ref) and ref != 'default://')


def has_artwork(item, kind):
    spec = ARTWORK[kind]
    refs = [getattr(item, spec.field, None)]
    refs.extend(image.url for image in item.images if image.type in spec.image_types)
    return any(own_reference(item, ref) and ref != 'default://' for ref in refs)


@dataclass
class Snapshot:
    refs: object = None
    choices: object = None
    selected: object = None


def fetch_xml(item, path):
    try:
        response = raw_request(item, 'GET', path)
        if 200 <= response.status_code < 300:
            return ET.fromstring(response.content)
    except ERRORS as error:
        print(f'  Verification read failed: {error_message(error, item._server)}')
    return None


def snapshot(item, kind, label):
    base = metadata_path(item)
    result = Snapshot()
    root = fetch_xml(item, base)
    if root is not None:
        element = next((e for e in root.iter() if e.get('ratingKey') == str(item.ratingKey)
                        and e.get('type') == item.type), None)
        if element is not None:
            result.refs = metadata_refs(item, kind, element)
    if kind != 'banner':
        root = fetch_xml(item, f'{base}/{ARTWORK[kind].routes[0]}')
        if root is not None:
            choices = [(photo.get('ratingKey') or photo.get('key') or photo.get('thumb'), photo.get('selected'))
                       for photo in root.iter('Photo')]
            result.choices = frozenset(ref for ref, _ in choices if own_reference(item, ref))
            result.selected = frozenset(ref for ref, selected in choices if own_reference(item, ref) and selected in ('1', 'true'))
    refs = 'unavailable' if result.refs is None else str(sorted(result.refs))
    choices = 'unavailable' if result.choices is None else str(len(result.choices))
    selected = 'unavailable' if result.selected is None else str(sorted(result.selected))
    print(redact(f'  {label}: target metadata references={refs}; choices listed={choices}; selected={selected}', item._server))
    return result


def changed_artwork(before, after):
    """Require new target metadata evidence, not merely an HTTP 2xx or a choice."""
    if before.refs is None or not after.refs:
        return False
    if after.refs - before.refs:
        return True
    return before.selected is not None and bool(after.selected and after.selected - before.selected)


def upload_artwork(item, kind, source):
    """Return uploaded, accepted_not_visible, or failed (not a client UI check)."""
    print(describe_target(item, kind, source))
    warn_experimental(item, kind)
    spec = ARTWORK[kind]
    base = metadata_path(item)
    before = snapshot(item, kind, 'Before upload')
    try:
        response = None
        routes = list(spec.routes)
        if callable(getattr(item, spec.upload, None)):
            print(f'  POST {base}/{routes[0]} via PlexAPI {spec.upload}')
            response = call_plexapi(item, spec.upload, **source)
            if response is not None:
                routes.pop(0)
        for route in routes:
            if response is not None and response.status_code not in FALLBACK_CODES:
                break
            if 'url' in source:
                response = raw_request(item, 'POST', f'{base}/{route}', params={'url': source['url']})
            else:
                with open(source['filepath'], 'rb') as image:
                    content_type = 'image/png' if Path(source['filepath']).suffix.lower() == '.png' else 'image/jpeg'
                    response = raw_request(item, 'POST', f'{base}/{route}', data=image,
                                           headers={'Content-Type': content_type})
        if response is None or not 200 <= response.status_code < 300:
            print('  Upload failed: Plex did not accept the request.')
            return 'failed'
    except ERRORS as error:
        print(f'  Upload failed: {error_message(error, item._server)}')
        return 'failed'
    after = snapshot(item, kind, 'After upload')
    if before.choices is not None and after.choices is not None:
        print(redact(f'  Newly listed choices: {sorted(after.choices - before.choices)}', item._server))
    if changed_artwork(before, after):
        print('  Request accepted; artwork change observed on target metadata. Client display is not verified.')
        return 'uploaded'
    print('  Request accepted, but artwork change is not confirmed on target metadata (accepted_not_visible).')
    return 'accepted_not_visible'


def lock_artwork(item, kind):
    spec = ARTWORK[kind]
    try:
        response = call_plexapi(item, spec.lock)
        if response is None or response.status_code in FALLBACK_CODES:
            response = raw_request(item, 'PUT', metadata_path(item), params={f'{spec.field}.locked': 1})
        if 200 <= response.status_code < 300:
            print('  Lock request accepted.')
            return True
        print('  Lock request rejected; upload result is unchanged.')
    except ERRORS as error:
        print(f'  Lock failed: {error_message(error, item._server)}')
    return False
