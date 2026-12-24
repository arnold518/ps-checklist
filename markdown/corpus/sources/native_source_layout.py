"""Measure native source layout offline with the exact retained image bytes."""

import base64
from contextlib import contextmanager
import time


@contextmanager
def pages(browser, selected, css):
    opened = []
    envelope = '<!doctype html><html lang="en"><head><meta charset="utf-8"><style>' + css + '</style></head><body>'
    try:
        for html in (selected['markdown'], selected['lowered_html']):
            page = browser.new_page(java_script_enabled=False, offline=True, viewport={'width': 680, 'height': 1000})
            opened.append(page)
            page.set_content(envelope + html + '</body></html>', wait_until='domcontentloaded', timeout=15000)
            urls = ['data:image/' + a['native_format'].lower() + ';base64,'
                    + base64.b64encode(selected['asset_bytes'][a['path']]).decode() for a in selected['assets']]
            images = page.locator('.qoj-native-source img')
            if images.count() != len(urls):
                raise ValueError('Source geometry lost an original figure placement.')
            images.evaluate_all('(images,urls)=>images.forEach((image,i)=>{image.src=urls[i]})', urls)
            deadline = time.monotonic() + 15
            while not page.evaluate('''() => document.fonts.status==='loaded' &&
                [...document.querySelectorAll('.qoj-native-source img')].every(i=>i.complete&&i.naturalWidth)'''):
                if time.monotonic() >= deadline:
                    raise ValueError('Source geometry requires fully loaded native fonts and images.')
                time.sleep(.05)
            dimensions = images.evaluate_all('images=>images.map(i=>[i.naturalWidth,i.naturalHeight])')
            if dimensions != [[a['native_width'], a['native_height']] for a in selected['assets']]:
                raise ValueError('Source geometry changed the original figure dimensions.')
        width = max(680, *(p.evaluate('document.documentElement.scrollWidth') for p in opened)) + 2
        if width * 25.4 / 96 + 30 > 4000:
            raise ValueError('Native source geometry exceeds the bounded print width.')
        for page in opened:
            page.set_viewport_size({'width': width, 'height': 1000})
        yield opened, width
    finally:
        for page in opened:
            page.close()
