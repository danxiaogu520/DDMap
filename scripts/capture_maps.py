"""Capture the same fixed map views in EDGMap and DDMap with Playwright."""
import argparse
import base64
import struct
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
WIDTH, HEIGHT, SCALE = 3360, 2640, 2
# Map coordinates, measured from the upper left of the 5632 x 2048 atlas.
VIEWS = (
    ('recommended.png', 3376, 660),
    ('recommended-east.png', 4680, 960),
)


def capture(page, url):
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(url)
    page.wait_for_selector('#map-options:enabled')
    if page.locator('#open-roster').count():
        page.wait_for_selector('#open-roster:enabled')

    images = {}
    remaining = None
    for filename, x, y in VIEWS:
        result = page.evaluate("""async args => {
            const atlas = await import(document.querySelector('script[type="module"]').src);
            return atlas.captureRecommendedMap(...args);
        }""", [x, y, SCALE])
        if errors:
            raise RuntimeError('\n'.join(errors))
        if remaining is None:
            remaining = set(result['tags'])
            if not remaining:
                raise RuntimeError('The map has no recommended countries')
        included = remaining.intersection(result['covered'])
        remaining -= included
        png = base64.b64decode(result['png'].split(',', 1)[1], validate=True)
        if png[:8] != b'\x89PNG\r\n\x1a\n' or struct.unpack('>II', png[16:24]) != (WIDTH, HEIGHT):
            raise ValueError(f'Unexpected PNG size for {filename}')
        images[filename] = png
        print(f'{filename}: {len(included)} countries, {WIDTH} x {HEIGHT}, center ({x}, {y}), scale {SCALE}')
        if not remaining:
            break

    if remaining:
        raise ValueError('Countries outside the fixed views: ' + ', '.join(sorted(remaining)))
    return images


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--channel', help='Use an installed browser, e.g. chrome')
    args = parser.parse_args()
    handler = partial(SimpleHTTPRequestHandler, directory=str(ROOT / 'dist'))
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            browser = pw.chromium.launch(channel=args.channel, args=['--disable-gpu'])
            page = browser.new_page(viewport={'width': WIDTH, 'height': HEIGHT}, device_scale_factor=1)
            images = capture(page, f'http://127.0.0.1:{server.server_port}/')
            browser.close()
        finally:
            server.shutdown()

    # Leave the previous set intact if rendering or coverage checks failed.
    for filename, _, _ in VIEWS:
        path = ROOT / filename
        if filename in images:
            path.write_bytes(images[filename])
        elif path.is_file():
            path.unlink()


if __name__ == '__main__':
    main()
