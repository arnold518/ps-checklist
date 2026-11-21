import * as store from './userStore.js';

const route = '/user/judge-sync';
const judges = [
    {id: 'cf', label: 'Codeforces', placeholder: 'Codeforces handle'},
    {id: 'atcoder', label: 'AtCoder', placeholder: 'AtCoder handle'},
    {id: 'boj', label: 'BOJ via solved.ac', placeholder: 'solved.ac handle'}
];

function element(tag, text = '') {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
}

function verdictLabel(item, judge) {
    if (item.status === 2) return 'Accepted';
    if (judge === 'atcoder') return item.verdict;
    if (item.verdict === 'OK' && item.testset === 'PRETESTS') return 'Pretests passed';
    if (item.verdict === 'OK' && item.testset === 'SAMPLES') return 'Samples passed';
    if (item.verdict === 'PARTIAL'
        || (item.verdict === 'OK' && item.points != null && item.maxPoints != null && item.points < item.maxPoints)) {
        return 'Partial score';
    }
    if (item.verdict === 'OK') return 'OK (unconfirmed)';
    if (!item.verdict) return 'Pending';
    return item.verdict[0] + item.verdict.slice(1).toLowerCase().replaceAll('_', ' ');
}

function submissionHistory(judge, problemId, onProgress) {
    const atcoder = judge === 'atcoder';
    const node = element('section');
    if (!problemId) node.className = 'submission-history';
    const records = element('ul');
    const observations = element('ul');
    const feedback = element('p');
    feedback.setAttribute('role', 'status');
    const more = element('button', 'Load older submissions');
    more.type = 'button';
    more.className = 'secondary-btn';
    more.hidden = true;
    node.append(records, observations, feedback, more);
    let cursor = null;
    let revision = 0;

    async function load(reset = true) {
        const current = ++revision;
        const query = new URLSearchParams();
        if (atcoder) query.set('judge', 'atcoder');
        if (problemId) query.set('problemId', problemId);
        if (!reset && cursor) query.set('before', cursor);
        feedback.textContent = '';
        try {
            const result = await store.request(route + '/submissions' + (query.size ? '?' + query : ''));
            if (!node.isConnected || current !== revision) return;
            if (reset) {
                records.replaceChildren();
                observations.replaceChildren(...result.boj.map(item => {
                    const subject = item.partOrder ? 'BOJ part ' + item.partOrder : 'BOJ';
                    const outcome = item.status === 2 ? 'Solved' : 'Attempted';
                    return element('li', subject + ' #' + item.nativeId + ' · ' + outcome + ' via solved.ac');
                }));
                if (!result.submissions.length && !result.boj.length) feedback.textContent = 'No synced submissions or results yet.';
            }
            for (const item of result.submissions) {
                const score = item.points == null ? '' : ' · ' + item.points + (item.maxPoints == null ? ' points' : '/' + item.maxPoints);
                const parts = [verdictLabel(item, judge) + score, item.language, new Date(item.submittedAt).toLocaleDateString()];
                if (!problemId) parts.unshift(item.name);
                const entry = element('li');
                if (item.contestId) {
                    const link = element('a', parts.join(' · '));
                    link.href = atcoder
                        ? 'https://atcoder.jp/contests/' + item.contestId + '/submissions/' + item.id
                        : 'https://codeforces.com/' + (item.contestId >= 100000 ? 'gym' : 'contest')
                            + '/' + item.contestId + '/submission/' + item.id;
                    link.target = '_blank';
                    link.rel = 'noopener noreferrer';
                    entry.append(link);
                } else {
                    entry.textContent = parts.join(' · ') + ' (#' + item.id + ')';
                }
                records.append(entry);
            }
            cursor = result.submissions.at(-1)?.id ?? null;
            more.hidden = result.submissions.length < 50;
            onProgress?.(result.problemStatus);
        } catch (error) {
            if (node.isConnected && current === revision) feedback.textContent = error.message;
        }
    }

    more.addEventListener('click', async () => {
        more.disabled = true;
        try { await load(false); }
        finally { more.disabled = false; }
    });
    return {node, load};
}

export function showProblemSubmissions(container, problem, onProgress) {
    const details = element('details');
    details.className = 'submission-history';
    details.append(element('summary', 'Submissions'));
    const hasBoj = problem.link.boj || problem.bojParts?.length;
    const sources = [];
    if (problem.link.cf || hasBoj) sources.push({
        id: 'cf', label: problem.link.cf ? 'Codeforces submissions' : 'BOJ results via solved.ac'
    });
    if (problem.link.atcoder) sources.push({id: 'atcoder', label: 'AtCoder submissions'});
    const histories = sources.map(source => {
        const history = submissionHistory(source.id, problem.id, onProgress);
        if (sources.length > 1) history.node.prepend(element('h3', source.label));
        details.append(history.node);
        return history;
    });
    details.addEventListener('toggle', () => {
        if (details.open) for (const history of histories) history.load();
    });
    container.append(details);
}

export function showJudgeSync(container) {
    const section = element('section');
    section.className = 'judge-sync';
    section.append(element('h2', 'Judge connections'),
        element('p', 'Add a handle to sync results automatically. Handles identify public results and are self-reported.'),
        element('p', 'BOJ progress comes from solved.ac. Refresh your BOJ data there to pick up recent attempts and solves.'));
    container.append(section);
    const message = element('p');
    message.setAttribute('role', 'status');
    const controls = new Map();
    const collections = new Map();
    for (const {id, label} of judges.filter(judge => judge.id !== 'boj')) {
        const history = submissionHistory(id);
        history.node.prepend(element('h3', label + ' submissions'));
        history.node.hidden = true;
        collections.set(id, history);
    }
    let saved = [];
    let revision = 0;
    let requestBusy = false;

    async function paint(connections, initial = false) {
        const previous = saved;
        saved = connections;
        for (const [judge, {input, status, run, remove}] of controls) {
            const connection = connections.find(item => item.judge === judge);
            const handle = connection?.handle ?? '';
            if (input.value === input.dataset.savedHandle) input.value = handle;
            input.dataset.savedHandle = handle;
            run.hidden = remove.hidden = !connection;
            status.textContent = connection?.error
                || (connection?.pending ? 'Sync pending or in progress.'
                    : connection?.lastSyncedAt ? 'Last synced ' + new Date(connection.lastSyncedAt).toLocaleString()
                        : connection ? 'Waiting for the first sync.' : 'Add a handle to start syncing.');
            if (connection) status.textContent += ' ' + connection.count
                + (judge === 'boj' ? ' problem results.' : ' submissions.');
        }
        for (const [judge, history] of collections) {
            const current = connections.find(item => item.judge === judge);
            const old = previous.find(item => item.judge === judge);
            history.node.hidden = !current;
            if (current && (initial || current.handle !== old?.handle || current.count !== old?.count
                || current.lastSyncedAt !== old?.lastSyncedAt)) await history.load();
        }
        if (!initial && connections.some(item => {
            const old = previous.find(row => row.judge === item.judge && row.handle === item.handle);
            return old && (old.count !== item.count || old.lastSyncedAt !== item.lastSyncedAt);
        })) await store.reloadUserData();
    }

    async function change(path, payload) {
        if (requestBusy) return;
        requestBusy = true;
        revision++;
        message.textContent = '';
        try {
            const result = await store.request(path, payload);
            if (section.isConnected) await paint(result);
        } catch (error) {
            if (section.isConnected) message.textContent = error.message;
        } finally {
            requestBusy = false;
        }
    }

    for (const judge of judges) {
        const form = element('form');
        const label = element('label', judge.label);
        const input = element('input');
        input.id = 'judge-sync-' + judge.id;
        input.className = 'form-input';
        input.placeholder = judge.placeholder;
        input.maxLength = 40;
        input.required = true;
        input.autocomplete = 'off';
        input.dataset.savedHandle = '';
        label.htmlFor = input.id;
        const save = element('button', 'Save handle');
        const run = element('button', 'Sync now');
        const remove = element('button', 'Disconnect');
        save.className = run.className = remove.className = 'secondary-btn';
        save.type = 'submit';
        run.type = remove.type = 'button';
        run.hidden = remove.hidden = true;
        const status = element('p');
        const actions = element('div');
        actions.className = 'form-buttons';
        actions.append(save, run, remove);
        form.append(label, input, actions, status);
        section.append(form);
        controls.set(judge.id, {input, status, run, remove});
        form.addEventListener('submit', event => {
            event.preventDefault();
            const handle = input.value.trim();
            if (handle) change(route, {judge: judge.id, handle});
        });
        run.addEventListener('click', () => change(route + '/run', {judge: judge.id}));
        remove.addEventListener('click', () => {
            if (window.confirm('Disconnect ' + judge.label + ' and remove its imported records? Saved checklist progress will be kept.')) {
                input.value = input.dataset.savedHandle;
                change(route, {judge: judge.id, handle: null});
            }
        });
    }
    section.append(message, ...Array.from(collections.values(), history => history.node));
    async function poll(initial = false) {
        const started = revision;
        try {
            if (!requestBusy) {
                const result = await store.request(route);
                if (section.isConnected && started === revision) {
                    await paint(result, initial);
                    if (initial) message.textContent = '';
                }
            }
        } catch (error) {
            if (section.isConnected && started === revision) message.textContent = error.message;
        }
        if (section.isConnected) setTimeout(() => poll(), saved.some(item => item.pending) ? 5000 : 20000);
    }
    poll(true);
}
