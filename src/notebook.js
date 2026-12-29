// The signed-in user's note and saved solution code for one problem.
import * as store from './userStore.js';
import {parseBlocks, parseInline} from './markdown.js';

const savedTime = new Intl.DateTimeFormat(undefined, {dateStyle: 'medium', timeStyle: 'short'});
// Unsaved text survives closing the panel or opening another problem.
const drafts = new Map();
let panelCount = 0;

function element(tag, className = '', text = '') {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.textContent = text;
    return node;
}

function button(text, className = 'secondary-btn') {
    const node = element('button', className, text);
    node.type = 'button';
    return node;
}

function inline(parent, text) {
    for (const part of parseInline(text)) {
        if (part.type === 'text') { parent.append(part.text); continue; }
        const node = element(part.type === 'link' ? 'a' : part.type, '', part.text);
        if (part.type === 'link') {
            node.href = part.url;
            node.target = '_blank';
            node.rel = 'noopener noreferrer';
        }
        parent.append(node);
    }
    return parent;
}

function renderMarkdown(text) {
    return parseBlocks(text).map(block => {
        if (block.type === 'code') {
            const pre = element('pre');
            pre.append(element('code', '', block.text));
            return pre;
        }
        if (block.type === 'list') {
            const list = element(block.ordered ? 'ol' : 'ul');
            list.append(...block.items.map(item => inline(element('li'), item)));
            return list;
        }
        // The page's own headings are h1 to h3.
        const tag = {heading: 'h' + Math.min(6, block.level + 3), quote: 'blockquote', paragraph: 'p'}[block.type];
        return inline(element(tag), block.text);
    });
}

function section(container, name, load) {
    const wrapper = element('div', 'submission-history');
    const toggle = button('Show ' + name, 'secondary-btn submission-toggle');
    const panel = element('div', 'submission-panel notebook-panel');
    panel.id = 'notebook-panel-' + ++panelCount;
    panel.hidden = true;
    toggle.setAttribute('aria-expanded', 'false');
    toggle.setAttribute('aria-controls', panel.id);
    const status = element('p', 'submission-feedback');
    status.setAttribute('role', 'status');
    const content = element('div');
    panel.append(status, content);
    wrapper.append(toggle, panel);
    container.append(wrapper);
    let loaded = false;

    // Show progress and errors for one request, with its buttons off meanwhile.
    async function run(message, action) {
        const controls = [...panel.querySelectorAll('button, textarea')].filter(node => !node.disabled);
        for (const node of controls) node.disabled = true;
        status.textContent = message;
        try {
            await action();
            status.textContent = '';
            return true;
        } catch (error) {
            if (error.name !== 'AbortError') status.textContent = error.message;
            return false;
        } finally {
            for (const node of controls) node.disabled = false;
        }
    }
    async function open() {
        loaded = await run('Loading…', () => load(content, run));
        if (loaded || !panel.isConnected || status.textContent === 'Loading…') return;
        const retry = button('Retry');
        retry.addEventListener('click', () => void open());
        content.replaceChildren(retry);
    }
    toggle.addEventListener('click', () => {
        const show = panel.hidden;
        panel.hidden = !show;
        toggle.textContent = (show ? 'Hide ' : 'Show ') + name;
        toggle.setAttribute('aria-expanded', String(show));
        if (show && !loaded) void open();
    });
}

function addNote(container, problemId) {
    const route = '/user/note?' + new URLSearchParams({problemId});
    const draftKey = store.user.id + ':' + problemId;
    section(container, 'note', async (content, run) => {
        let note = await store.request(route);

        function view() {
            const text = element('div', 'note-text');
            if (note.text) text.append(...renderMarkdown(note.text));
            else text.append(element('p', '', 'No note yet.'));
            const edit = button(note.text ? 'Edit note' : 'Write note');
            edit.addEventListener('click', () => { editor(); content.querySelector('textarea').focus(); });
            content.replaceChildren(text, edit);
        }

        function editor() {
            const draft = drafts.get(draftKey);
            // Save against the version the text started from, so a newer note is never overwritten.
            const version = draft ? draft.version : note.version;
            const input = element('textarea', 'note-input');
            input.value = draft?.text ?? note.text;
            input.setAttribute('aria-label', 'Note in Markdown');
            input.spellcheck = false;
            input.addEventListener('input', () => drafts.set(draftKey, {text: input.value, version}));
            // Escape closes the problem panel.
            input.addEventListener('keydown', event => { if (event.key === 'Escape') event.stopPropagation(); });
            const save = button('Save', 'primary-btn');
            const cancel = button('Cancel');
            save.addEventListener('click', async () => {
                const text = input.value.trim() ? input.value : '';
                if (!text && version === null) { drafts.delete(draftKey); view(); return; }
                const saved = await run('Saving…', async () => {
                    try {
                        note = await store.request(route, {text, version});
                    } catch (error) {
                        if (error.status === 409) error.message = 'This note was changed somewhere else. '
                            + 'Copy your text, then press Cancel to load the newer note.';
                        throw error;
                    }
                });
                if (saved) {
                    drafts.delete(draftKey);
                    view();
                }
            });
            cancel.addEventListener('click', async () => {
                if (drafts.has(draftKey) && !confirm('Discard your unsaved changes to this note?')) return;
                // The saved note may be newer than the one this page loaded.
                if (await run('Loading…', async () => { note = await store.request(route); })) {
                    drafts.delete(draftKey);
                    view();
                }
            });
            const actions = element('div', 'notebook-actions');
            actions.append(save, cancel);
            content.replaceChildren(input, actions);
        }

        if (drafts.has(draftKey)) editor();
        else view();
    });
}

function addSolutions(container, problemId) {
    section(container, 'solutions', async (content, run) => {
        const versions = await store.request('/user/solutions?' + new URLSearchParams({problemId}));

        function solution(entry, open) {
            const item = element('details', 'solution-version');
            const summary = element('summary', '', `Version ${entry.version}`);
            summary.append(element('span', 'solution-facts',
                [savedTime.format(new Date(entry.createdAt)), ...entry.files.map(file => file.name)].join(' · ')));
            const body = element('div');
            item.append(summary, body);
            let started = false;
            item.addEventListener('toggle', async () => {
                if (!item.open || started) return;
                started = true;
                let saved;
                const done = await run('Loading code…', async () => {
                    saved = await store.request('/user/solution?' + new URLSearchParams({id: entry.id}));
                });
                if (!done) { started = false; item.open = false; return; }
                for (const file of saved.files) {
                    const heading = element('div', 'solution-file');
                    const copy = button('Copy');
                    copy.setAttribute('aria-label', 'Copy ' + file.name);
                    copy.addEventListener('click', async () => {
                        try {
                            await navigator.clipboard.writeText(file.text);
                            copy.textContent = 'Copied';
                        } catch { copy.textContent = 'Copy failed'; }
                    });
                    heading.append(element('span', '', file.name), copy);
                    const pre = element('pre');
                    pre.tabIndex = 0;
                    pre.append(element('code', '', file.text));
                    body.append(heading, pre);
                }
                const remove = button('Delete this version');
                remove.addEventListener('click', async () => {
                    if (!confirm(`Delete version ${entry.version} of your code? This cannot be undone.`)) return;
                    if (await run('Deleting…', () => store.request('/user/solution/delete', {id: entry.id}))) {
                        item.remove();
                        if (!content.childElementCount) empty();
                    }
                });
                body.append(remove);
            });
            item.open = open;
            return item;
        }

        function empty() {
            content.replaceChildren(element('p', 'note-text', 'No saved solutions yet. Save them with psh push.'));
        }
        if (versions.length) content.replaceChildren(...versions.map((entry, index) => solution(entry, index === 0)));
        else empty();
    });
}

export function addNotebook(container, problemId) {
    if (!store.user) return;
    addNote(container, problemId);
    addSolutions(container, problemId);
}

globalThis.window?.addEventListener('beforeunload', event => { if (drafts.size) event.preventDefault(); });
