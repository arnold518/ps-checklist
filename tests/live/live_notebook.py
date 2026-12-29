"""Notes and saved solutions in a real browser. Run with PYTHONPATH=. python3 tests/live/live_notebook.py [screenshot folder].

Requires local Supabase with a catalog, and Playwright Chromium. It starts its own
server. The two generated accounts and their notes are removed afterward.
"""
from http.server import ThreadingHTTPServer
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import uuid

from playwright.sync_api import expect, sync_playwright

from crawler.admin import AdminFetchService
from crawler.queue import JobQueue
from preview import ROOT, make_preview_handler
from storage.app import StorageApp

app = StorageApp()
if not app.url.startswith(('http://127.0.0.1:', 'http://localhost:')):
    raise SystemExit('This test runs only against local account storage.')
catalog = app.rpc('catalog', 'read_catalog', {'curated_only': True})
contest = next(item for item in catalog['contests'] if len(item.get('problems') or []) > 1)
PROBLEM, OTHER = (entry['problemId'] for entry in contest['problems'][:2])
CODE = '#include <bits/stdc++.h>\nint main() { std::cout << "<b>1</b>"; }\n'
NOTE = '# Idea\n\nUse **two pointers** with `a[i]`.\n\n- sort\n- sweep\n\n<img src=x onerror="document.title=1">'
shots = Path(sys.argv[1]) if len(sys.argv) > 1 else None
users, errors = [], []


def register(browser, base):
    page = browser.new_context(viewport={'width': 1280, 'height': 1000}).new_page()
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(base + '#account')
    page.get_by_role('button', name='Sign up', exact=True).click()
    expect(page.locator('#auth-submit-btn')).to_be_enabled()
    page.locator('#email').fill(f'notebook-{uuid.uuid4().hex[:10]}@example.com')
    page.locator('#password').fill('Local-test-123!')
    page.locator('#auth-submit-btn').click()
    expect(page.locator('#account-button')).to_have_text('Account', timeout=15000)
    users.append(page.evaluate('async () => (await import("./src/userStore.js")).user.id'))
    page.evaluate('async id => (await import("./src/userStore.js")).createPractice(id, "2026-12-01")', contest['id'])
    open_problem(page, PROBLEM)
    return page


def open_problem(page, problem):
    page.evaluate('location.hash = "icpc"')
    expect(page.locator('.content-header h1')).to_have_text('ICPC Contests')
    if page.evaluate('async () => Boolean((await import("./src/userStore.js")).user)'):
        # Signed in, the page reloads the records and draws itself again.
        with page.expect_response('**/user/state'):
            page.locator('.nav-item[data-category="practice-records"]').click()
        page.wait_for_timeout(500)
    else:
        page.locator('.nav-item[data-category="practice-records"]').click()
    page.locator(f'td[data-problem-id="{problem}"]').first.click()
    expect(page.locator('.problem-info')).to_be_visible()


def toggle(page, name):
    page.get_by_role('button', name=name, exact=True).click()


def run(browser, base):
    page = register(browser, base)
    # A note is written, shown safely, kept as a draft and saved again.
    toggle(page, 'Show note')
    page.get_by_role('button', name='Write note').click()
    page.locator('.note-input').fill(NOTE)
    page.get_by_role('button', name='Save', exact=True).click()
    expect(page.locator('.note-text h4')).to_have_text('Idea')
    expect(page.locator('.note-text strong')).to_have_text('two pointers')
    expect(page.locator('.note-text li')).to_have_count(2)
    expect(page.locator('.note-text img')).to_have_count(0)
    page.get_by_role('button', name='Edit note').click()
    page.locator('.note-input').fill('Changed')
    page.locator('.note-input').press('Escape')
    expect(page.locator('.problem-info')).to_be_visible()
    open_problem(page, OTHER)
    toggle(page, 'Show note')
    expect(page.locator('.note-text')).to_have_text('No note yet.')
    open_problem(page, PROBLEM)
    toggle(page, 'Show note')
    expect(page.locator('.note-input')).to_have_value('Changed')

    # A second tab saves first. This one must not overwrite it.
    second = page.context.new_page()
    second.goto(base + '#practice-records')
    second.locator(f'td[data-problem-id="{PROBLEM}"]').first.click()
    toggle(second, 'Show note')
    second.get_by_role('button', name='Edit note').click()
    second.locator('.note-input').fill('From the second tab')
    second.get_by_role('button', name='Save', exact=True).click()
    expect(second.locator('.note-text')).to_have_text('From the second tab')
    page.get_by_role('button', name='Save', exact=True).click()
    expect(page.locator('.notebook-panel [role=status]').first).to_contain_text('changed somewhere else')
    expect(page.locator('.note-input')).to_have_value('Changed')
    expect(page.locator('.note-input')).to_be_enabled()
    page.once('dialog', lambda dialog: dialog.accept())
    page.get_by_role('button', name='Cancel').click()
    expect(page.locator('.note-text')).to_have_text('From the second tab')

    # Saved code, as psh push sends it.
    toggle(page, 'Show solutions')
    expect(page.get_by_text('No saved solutions yet.')).to_be_visible()
    for text in ('int main() {}\n', CODE):
        page.evaluate('''async ([problemId, text]) => (await import("./src/userStore.js")).request(
            "/user/solution", {problemId, files: [{name: "main.cpp", text}]})''', [PROBLEM, text])
    open_problem(page, PROBLEM)
    toggle(page, 'Show solutions')
    expect(page.locator('.solution-version')).to_have_count(2)
    expect(page.locator('.solution-version').first.locator('code')).to_have_text(CODE)
    expect(page.locator('.solution-version code')).to_have_count(1)
    if shots:
        toggle(page, 'Show note')
        page.wait_for_timeout(300)
        page.screenshot(path=shots / 'notebook-wide.png')
        page.set_viewport_size({'width': 390, 'height': 844})
        page.wait_for_timeout(300)
        page.locator('.problem-info').screenshot(path=shots / 'notebook-phone.png')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'The page scrolls sideways on a phone'
        page.set_viewport_size({'width': 1280, 'height': 1000})
    page.once('dialog', lambda dialog: dialog.accept())
    page.get_by_role('button', name='Delete this version').click()
    expect(page.locator('.solution-version')).to_have_count(1)
    expect(page.locator('.solution-version summary')).to_contain_text('Version 1')

    # Another account sees neither.
    stranger = register(browser, base)
    toggle(stranger, 'Show note')
    expect(stranger.locator('.note-text')).to_have_text('No note yet.')
    toggle(stranger, 'Show solutions')
    expect(stranger.get_by_text('No saved solutions yet.')).to_be_visible()
    # Signed out, the buttons are absent.
    guest = browser.new_context().new_page()
    guest.goto(base)
    expect(guest.locator('.dir-name-btn').first).to_be_visible(timeout=15000)
    guest.evaluate('async id => (await import("./src/userStore.js")).createPractice(id, "2026-12-01")', contest['id'])
    open_problem(guest, PROBLEM)
    expect(guest.get_by_role('button', name='Show note')).to_have_count(0)
    assert not errors, errors


with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
    queue = JobQueue(Path(folder) / 'jobs.sqlite3', AdminFetchService(boj_content=False))
    queue.start()
    server = ThreadingHTTPServer(('127.0.0.1', 0), make_preview_handler(queue, app))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    browser = playwright.chromium.launch()
    try:
        run(browser, f'http://127.0.0.1:{server.server_port}/')
        print('Notes and solutions: saving, safe display, drafts, conflicts, deletion and ownership passed.')
    finally:
        browser.close()
        server.shutdown()
        queue.close()
        for user in users:
            app.request('/auth/v1/admin/users/' + user, method='DELETE', privileged=True)
            shutil.rmtree(ROOT / 'local/notes' / user, ignore_errors=True)
