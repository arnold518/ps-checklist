/**
 * Practice Records Module
 * Handles practice session tracking with timeline visualization
 */

import * as _state from './state.js';
import * as _contest from './contest.js';
import * as _problem from './problem.js';
import * as _ui from './ui.js';
import * as _progressBar from './progressBar.js';
import { problemStates } from './constants.js';

/**
 * Creates the main practice records page
 */
export function createPracticeRecordsPage() {
    console.log('=== createPracticeRecordsPage called ===');
    console.log('Current category:', _state.state.currentCategory);
    console.log('Pending contest ID:', _state.practiceRecordsState.pendingContestId);

    const mainContent = document.getElementById('main-content');
    const sidebar = document.getElementById('sidebar');

    // Clear sidebar for practice records page
    sidebar.innerHTML = '';

    // Create main container
    mainContent.innerHTML = `
        <div class="content-header">
            <h1>Practice Records</h1>
            <div class="add-contest-dropdown">
                <button id="add-contest-btn" class="add-contest-btn">
                    <span>+ Add Contest</span>
                    <svg width="12" height="12" viewBox="0 0 12 12" fill="currentColor">
                        <path d="M2.5 4.5L6 8L9.5 4.5" stroke="currentColor" stroke-width="1.5" fill="none" stroke-linecap="round"/>
                    </svg>
                </button>
                <div id="add-contest-menu" class="add-contest-menu">
                    <button class="menu-item" data-judge="codeforces">
                        <span class="judge-icon cf">CF</span>
                        <span>Codeforces</span>
                    </button>
                    <button class="menu-item" data-judge="qoj">
                        <span class="judge-icon qoj">QOJ</span>
                        <span>QOJ</span>
                    </button>
                    <button class="menu-item" data-judge="boj">
                        <span class="judge-icon boj">BOJ</span>
                        <span>BOJ</span>
                    </button>
                </div>
            </div>
        </div>
        <div id="practice-records-container" class="practice-records-container">
            <div id="add-record-form-container"></div>
            <div id="timeline-container" class="timeline-container"></div>
        </div>
    `;

    // Add event listeners for dropdown
    const dropdownBtn = document.getElementById('add-contest-btn');
    const dropdownMenu = document.getElementById('add-contest-menu');

    dropdownBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        dropdownMenu.classList.toggle('show');
    });

    // Close dropdown when clicking outside
    document.addEventListener('click', (e) => {
        if (!e.target.closest('.add-contest-dropdown')) {
            dropdownMenu.classList.remove('show');
        }
    });

    // Handle menu item clicks
    dropdownMenu.querySelectorAll('.menu-item:not(.disabled)').forEach(item => {
        item.addEventListener('click', () => {
            dropdownMenu.classList.remove('show');
            const judge = item.dataset.judge;
            if (judge === 'codeforces') {
                showAddCodeforcesForm();
            } else if (judge === 'qoj') {
                showAddQOJForm();
            } else if (judge === 'boj') {
                showAddBOJForm();
            }
        });
    });

    // Render add record form if pending contest
    if (_state.practiceRecordsState.pendingContestId) {
        console.log('Creating add record form for contest:', _state.practiceRecordsState.pendingContestId);
        createAddRecordForm();
    } else {
        console.log('No pending contest ID, skipping form');
    }

    // Render timeline
    renderTimeline();
}

/**
 * Creates the form to add a new practice record
 */
export function createAddRecordForm() {
    const container = document.getElementById('add-record-form-container');

    // Get contest data if pendingContestId is set
    const contestId = _state.practiceRecordsState.pendingContestId;
    const contest = contestId ? _state.contestDatabase[contestId] : null;

    container.innerHTML = `
        <div class="add-record-form">
            <h2>Add Practice Record</h2>
            <div class="form-group">
                <label for="record-contest-name">Contest:</label>
                <input type="text" id="record-contest-name" value="${contest ? contest.name : ''}" readonly />
                <input type="hidden" id="record-contest-id" value="${contestId || ''}" />
            </div>
            <div class="form-group">
                <label for="record-date">Date:</label>
                <input type="date" id="record-date" value="${new Date().toISOString().split('T')[0]}" />
            </div>
            <div class="form-buttons">
                <button id="save-record-btn" class="primary-btn">Save Record</button>
                <button id="cancel-record-btn" class="secondary-btn">Cancel</button>
            </div>
        </div>
    `;

    // Add event listeners
    document.getElementById('save-record-btn').addEventListener('click', handleSaveRecord);
    document.getElementById('cancel-record-btn').addEventListener('click', handleCancelRecord);
}

/**
 * Handles saving a new practice record
 */
function handleSaveRecord() {
    const contestId = document.getElementById('record-contest-id').value;
    const date = document.getElementById('record-date').value;

    if (!contestId) {
        alert('Please select a contest');
        return;
    }

    // Check if this contest already exists in practice records
    const existingRecord = Object.values(_state.userPracticeRecords).find(
        record => record.contestId === contestId
    );

    if (existingRecord) {
        const contestName = _state.contestDatabase[contestId]?.name || contestId;
        alert(`This contest "${contestName}" is already in your practice records (added on ${existingRecord.date}).\n\nYou cannot add the same contest twice.`);
        return;
    }

    // Add record to state
    _state.addPracticeRecord(contestId, date);

    // Clear pending contest
    _state.practiceRecordsState.pendingContestId = null;

    // Re-render page
    createPracticeRecordsPage();
}

/**
 * Handles canceling record creation
 */
function handleCancelRecord() {
    _state.practiceRecordsState.pendingContestId = null;
    document.getElementById('add-record-form-container').innerHTML = '';
}

/**
 * Renders the timeline of all practice records
 */
export function renderTimeline() {
    const container = document.getElementById('timeline-container');

    if (_state.practiceRecordsState.sortedRecords.length === 0) {
        container.innerHTML = '<div class="empty-state">No practice records yet. Add your first record by clicking "Save Practice Record" in a contest info box.</div>';
        return;
    }

    container.innerHTML = '';

    // Add timeline line
    const timelineLine = document.createElement('div');
    timelineLine.className = 'timeline-line';
    container.appendChild(timelineLine);

    // Populate allContests map with contests used in practice records
    // This ensures handleProblemClick and handleContestClick can find the contests
    _state.practiceRecordsState.sortedRecords.forEach(recordId => {
        const record = _state.userPracticeRecords[recordId];
        const contest = _state.contestDatabase[record.contestId];
        if (contest) {
            // Sync problem status and difficulty from userProblemData
            contest.problems.forEach((problem, problemIdx) => {
                const problemKey = `${record.contestId} >> ${problemIdx}`;
                if (_state.userProblemData[problemKey]) {
                    problem.status = _state.userProblemData[problemKey].status || 0;
                    problem.difficulty = _state.userProblemData[problemKey].difficulty || 0;
                }
            });

            if (!_state.state.allContests.has(record.contestId)) {
                _state.state.allContests.set(record.contestId, {
                    id: record.contestId,
                    data: contest
                });
            }
        }
    });

    // Render each record
    _state.practiceRecordsState.sortedRecords.forEach(recordId => {
        const record = _state.userPracticeRecords[recordId];
        const recordElement = renderPracticeRecord(recordId, record);
        container.appendChild(recordElement);
    });

    // Adjust table columns after rendering
    setTimeout(() => {
        _ui.adjustTableColumns();
    }, 50);
}

/**
 * Renders a single practice record
 * @param {string} recordId - Record ID
 * @param {Object} record - Record data {contestId, date, timestamp}
 * @returns {HTMLElement} Record element
 */
export function renderPracticeRecord(recordId, record) {
    console.log('🔍 Looking for contest:', record.contestId);
    console.log('📊 contestDatabase keys:', Object.keys(_state.contestDatabase));
    console.log('📊 userCodeforcesContests keys:', Object.keys(_state.userCodeforcesContests));

    const contest = _state.contestDatabase[record.contestId];

    if (!contest) {
        console.error('❌ Contest not found:', record.contestId);
        console.error('Available contests:', Object.keys(_state.contestDatabase));
        return document.createElement('div');
    }

    // Create timeline record wrapper
    const timelineRecord = document.createElement('div');
    timelineRecord.className = 'timeline-record';
    timelineRecord.dataset.recordId = recordId;

    // Create timeline dot
    const timelineDot = document.createElement('div');
    timelineDot.className = 'timeline-dot';
    timelineRecord.appendChild(timelineDot);

    // Create date label
    const dateLabel = document.createElement('div');
    dateLabel.className = 'date-label';
    const date = new Date(record.date);
    const monthNames = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    dateLabel.innerHTML = `${monthNames[date.getMonth()]} ${date.getDate()}<br>${date.getFullYear()}`;
    timelineRecord.appendChild(dateLabel);

    // Create record card
    const recordCard = document.createElement('div');
    recordCard.className = 'record-card';

    // Create record header
    const recordHeader = document.createElement('div');
    recordHeader.className = 'record-header';

    const headerContent = document.createElement('div');
    const recordTitle = document.createElement('div');
    recordTitle.className = 'record-title';
    recordTitle.textContent = contest.name;

    const recordMeta = document.createElement('div');
    recordMeta.className = 'record-meta';
    recordMeta.textContent = `${contest.problems.length} problems`;

    headerContent.appendChild(recordTitle);
    headerContent.appendChild(recordMeta);

    const deleteButton = document.createElement('button');
    deleteButton.className = 'btn-delete';
    deleteButton.innerHTML = '&times;';
    deleteButton.title = 'Delete record';
    deleteButton.addEventListener('click', (e) => {
        e.stopPropagation();
        handleDeleteRecord(recordId);
    });

    recordHeader.appendChild(headerContent);
    recordHeader.appendChild(deleteButton);
    recordCard.appendChild(recordHeader);

    // Create contest content wrapper (needed for handleContestClick)
    const contestContent = document.createElement('div');
    contestContent.className = 'contest-content';

    // Add progress bar before table (needed for info panel insertion logic)
    const progressBar = _progressBar.createProgressBar();
    progressBar.dataset.contestId = record.contestId;
    console.log('Created progress bar for contest:', record.contestId);

    // Calculate contest stats using same logic as calculateContestStats
    const stats = new Array(problemStates.length).fill(0);
    contest.problems.forEach((problem, problemIdx) => {
        const problemKey = record.contestId + ' >> ' + problemIdx;
        if (_state.userProblemData[problemKey] && _state.userProblemData[problemKey].status) {
            stats[_state.userProblemData[problemKey].status]++;
        } else {
            stats[0]++;
        }
    });
    console.log('Progress bar stats for', record.contestId, ':', stats);
    _progressBar.updateProgressBar(progressBar, stats);
    contestContent.appendChild(progressBar);

    // Create mini contest table (reusing existing table structure)
    const tableContainer = document.createElement('div');
    tableContainer.className = 'contest-table-container';

    const resizeObserver = new ResizeObserver(() => {
        _ui.adjustTableColumns();
    });
    resizeObserver.observe(tableContainer);

    const table = document.createElement('table');
    table.className = 'contest-table';

    // Create header
    const thead = document.createElement('thead');
    const headerRow = document.createElement('tr');

    const contestHeader = document.createElement('th');
    // Show "ID" for external judges (CF, BOJ, QOJ), "Year" for internal contests
    const externalSources = ['codeforces', 'boj', 'qoj'];
    contestHeader.textContent = externalSources.includes(contest.source) ? 'ID' : 'Year';
    headerRow.appendChild(contestHeader);

    // Add individual problem ID headers
    console.log('Creating headers for', contest.problems.length, 'problems');
    contest.problems.forEach((problem, idx) => {
        console.log('Adding header for problem', idx, ':', problem.id);
        const problemHeader = document.createElement('th');
        problemHeader.textContent = problem.id;
        problemHeader.dataset.problemId = problem.id;
        headerRow.appendChild(problemHeader);
    });
    console.log('Header row has', headerRow.children.length, 'columns');

    thead.appendChild(headerRow);
    table.appendChild(thead);

    // Create body
    const tbody = document.createElement('tbody');
    const row = document.createElement('tr');

    // Contest cell
    const contestCell = document.createElement('td');
    contestCell.textContent = contest.year;
    contestCell.dataset.contestId = record.contestId;
    contestCell.addEventListener('click', () => _contest.handleContestClick(contestCell));
    contestCell.style.cursor = 'pointer';
    row.appendChild(contestCell);

    // Problem cells (using exact same structure as main checklist)
    contest.problems.forEach((problem, problemIdx) => {
        const problemCell = document.createElement('td');
        problemCell.dataset.problemId = problem.id;
        problemCell.dataset.contestId = record.contestId;
        problemCell.dataset.problemIdx = problemIdx;
        // For practice records, fullname is just the title (no ID prefix)
        problemCell.dataset.fullname = problem.title;

        // Get current status from userProblemData
        const problemKey = `${record.contestId} >> ${problemIdx}`;
        const problemData = _state.userProblemData[problemKey];
        const status = problemData ? problemData.status : 0;
        const difficulty = problemData ? problemData.difficulty : 0;

        problemCell.dataset.status = status;

        // Add difficulty icon
        const difficultyIcon = document.createElement('div');
        difficultyIcon.className = `difficulty-icon difficulty-${difficulty}`;
        problemCell.appendChild(difficultyIcon);

        // Add problem text (just title, no ID prefix)
        const problemText = document.createTextNode(problem.title);
        problemCell.appendChild(problemText);

        problemCell.addEventListener('click', () => _problem.handleProblemClick(problemCell));
        problemCell.style.cursor = 'pointer';
        row.appendChild(problemCell);
    });

    tbody.appendChild(row);
    table.appendChild(tbody);
    tableContainer.appendChild(table);
    contestContent.appendChild(tableContainer);
    recordCard.appendChild(contestContent);
    timelineRecord.appendChild(recordCard);

    return timelineRecord;
}

/**
 * Handles deleting a practice record
 * @param {string} recordId - Record ID to delete
 */
function handleDeleteRecord(recordId) {
    if (!confirm('Are you sure you want to delete this practice record?')) {
        return;
    }

    _state.deletePracticeRecord(recordId);
    renderTimeline();
}

// ========== Codeforces Integration ==========

/**
 * Contest Crawler API URL
 */
const CRAWLER_API_URL = 'https://contest-crawler.arnoldpark03.workers.dev';

/**
 * API Token for contest-crawler (required for enqueue endpoints)
 */
const CRAWLER_API_TOKEN = 'CHANGE_ME_LONG_RANDOM';

/**
 * Polling interval for job status (ms)
 */
const POLL_INTERVAL = 2000;

/**
 * Maximum polling attempts before timeout
 */
const MAX_POLL_ATTEMPTS = 30; // 60 seconds max

/**
 * Status callback for UI updates during fetch
 * @callback StatusCallback
 * @param {string} message - Status message to display
 */

/**
 * Parse Codeforces URL or contest ID
 * @param {string} input - Contest ID or URL
 * @returns {{id: string, isGym: boolean}|null}
 */
function parseCodeforcesInput(input) {
    input = input.trim();

    // Try to match URL format
    const contestMatch = input.match(/codeforces\.com\/contest\/(\d+)/);
    const gymMatch = input.match(/codeforces\.com\/gym\/(\d+)/);

    if (contestMatch) return { id: contestMatch[1], isGym: false };
    if (gymMatch) return { id: gymMatch[1], isGym: true };

    // Try to parse as just a number
    if (/^\d+$/.test(input)) {
        return { id: input, isGym: false };
    }

    return null;
}

/**
 * Get the R2 cache key for a Codeforces contest
 * @param {string} contestId - Contest ID
 * @param {boolean} isGym - Whether it's a gym contest
 * @returns {string} R2 object key
 */
function getCacheKey(contestId, isGym) {
    const contestType = isGym ? 'gym' : 'contest';
    return `cache/cf/${contestType}/${contestId}.json`;
}

/**
 * Check if contest data is cached in R2
 * @param {string} cacheKey - R2 object key
 * @returns {Promise<Object|null>} Cached data or null if not found
 */
async function checkCache(cacheKey) {
    try {
        const encodedKey = encodeURIComponent(cacheKey);
        const response = await fetch(`${CRAWLER_API_URL}/obj/${encodedKey}`);

        if (response.ok) {
            const data = await response.json();
            if (!data.error) {
                console.log('✅ Cache hit:', cacheKey);
                return data;
            }
        }
        console.log('📭 Cache miss:', cacheKey);
        return null;
    } catch (error) {
        console.log('📭 Cache check failed:', error.message);
        return null;
    }
}

/**
 * Enqueue a Codeforces crawl job
 * @param {string} contestId - Contest ID
 * @param {boolean} isGym - Whether it's a gym contest
 * @param {string} cacheKey - R2 output key
 * @returns {Promise<string>} Job ID
 */
async function enqueueJob(contestId, isGym, cacheKey) {
    const contestType = isGym ? 'gym' : 'contest';
    const cfUrl = `https://codeforces.com/${contestType}/${contestId}`;

    const response = await fetch(`${CRAWLER_API_URL}/enqueue/fetch/cf?token=${CRAWLER_API_TOKEN}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            url: cfUrl,
            outputKey: cacheKey
        })
    });

    if (!response.ok) {
        const errorText = await response.text();
        throw new Error(`Failed to enqueue job: ${response.status} - ${errorText}`);
    }

    const result = await response.json();

    if (!result.ok) {
        throw new Error(result.error || 'Failed to enqueue job');
    }

    console.log('📤 Job enqueued:', result.jobId);
    return result.jobId;
}

/**
 * Poll job status until completion
 * @param {string} jobId - Job ID
 * @param {StatusCallback} [onStatus] - Optional callback for status updates
 * @returns {Promise<Object>} Completed job data
 */
async function pollJobStatus(jobId, onStatus) {
    for (let attempt = 0; attempt < MAX_POLL_ATTEMPTS; attempt++) {
        const response = await fetch(`${CRAWLER_API_URL}/job?id=${jobId}`);
        const job = await response.json();

        console.log(`🔄 Poll ${attempt + 1}/${MAX_POLL_ATTEMPTS}:`, job);

        if (job.status === 'DONE') {
            console.log('✅ Job completed:', jobId, job);
            return job;
        }

        if (job.status === 'FAILED') {
            console.error('❌ Job failed:', job);
            throw new Error(job.error || 'Job failed');
        }

        // Update UI with current status
        if (onStatus) {
            if (job.status === 'QUEUED') {
                onStatus(`Waiting in queue... (${attempt + 1})`);
            } else if (job.status === 'RUNNING') {
                onStatus(`Crawling contest data... (${attempt + 1})`);
            }
        }

        // Wait before next poll
        await new Promise(resolve => setTimeout(resolve, POLL_INTERVAL));
    }

    throw new Error('Job timed out after ' + MAX_POLL_ATTEMPTS + ' attempts');
}

/**
 * Fetch contest data from R2 after job completion
 * @param {string} outputKey - R2 object key
 * @returns {Promise<Object>} Contest data
 */
async function fetchJobResult(outputKey) {
    const encodedKey = encodeURIComponent(outputKey);
    const response = await fetch(`${CRAWLER_API_URL}/obj/${encodedKey}`);

    if (!response.ok) {
        throw new Error(`Failed to fetch result: ${response.status}`);
    }

    const data = await response.json();

    if (data.error) {
        throw new Error(data.error);
    }

    return data;
}

/**
 * Fetch complete contest data using contest-crawler API
 * Uses R2 cache when available, otherwise enqueues a crawl job
 *
 * @param {string} contestId - Contest ID
 * @param {boolean} isGym - Whether it's a gym contest
 * @param {StatusCallback} [onStatus] - Optional callback for status updates
 * @returns {Promise<Object>} Complete contest object ready to use
 */
async function fetchCodeforcesContestData(contestId, isGym = false, onStatus) {
    const cacheKey = getCacheKey(contestId, isGym);

    // Step 1: Check cache
    if (onStatus) onStatus('Checking cache...');
    const cached = await checkCache(cacheKey);
    if (cached) {
        console.log('✅ Using cached contest data:', {
            id: cached.id,
            name: cached.name,
            problems: cached.problems?.length || 0
        });
        return cached;
    }

    // Step 2: Enqueue crawl job
    if (onStatus) onStatus('Queuing crawl job...');
    const jobId = await enqueueJob(contestId, isGym, cacheKey);

    // Step 3: Poll until done
    const job = await pollJobStatus(jobId, onStatus);

    // Step 4: Fetch result
    if (onStatus) onStatus('Fetching result...');
    const contestData = await fetchJobResult(job.outputKey);

    console.log('✅ Fetched contest data:', {
        id: contestData.id,
        name: contestData.name,
        problems: contestData.problems?.length || 0,
        materials: contestData.materials?.length || 0,
        hasAnnouncement: !!contestData.link?.official,
        hasEditorial: !!contestData.link?.editorials
    });

    return contestData;
}

/**
 * Recursively remove undefined values from an object (Firestore doesn't accept undefined)
 * @param {Object} obj - Object to clean
 * @returns {Object} Cleaned object
 */
function removeUndefined(obj) {
    if (obj === null || obj === undefined) return null;
    if (typeof obj !== 'object') return obj;
    if (Array.isArray(obj)) {
        return obj.map(item => removeUndefined(item)).filter(item => item !== undefined);
    }
    const cleaned = {};
    for (const [key, value] of Object.entries(obj)) {
        if (value !== undefined) {
            cleaned[key] = removeUndefined(value);
        }
    }
    return cleaned;
}

/**
 * Add Codeforces contest to database and practice records
 * @param {string} contestId - Contest ID
 * @param {boolean} isGym - Whether it's a gym contest
 * @param {string} date - Date string (YYYY-MM-DD)
 * @param {StatusCallback} [onStatus] - Optional callback for status updates
 */
export async function addCodeforcesContest(contestId, isGym, date, onStatus) {
    try {
        // Fetch complete contest data from contest-crawler API
        // Uses R2 cache when available, otherwise enqueues a crawl job
        const contest = await fetchCodeforcesContestData(contestId, isGym, onStatus);

        // Construct internal ID (crawler returns contestId as numeric, we need full path)
        const contestType = isGym ? 'Gym' : 'Contest';
        const internalContestId = contest.id || `Codeforces > ${contestType} > ${contest.contestId || contestId}`;

        // Normalize contest object for in-memory use
        contest.id = internalContestId;
        contest.source = 'codeforces';
        contest.year = contest.contestId || contestId;  // Use contest number as "year" for display
        contest.problems = contest.problems.map(p => ({
            ...p,
            CF: p.CF || p.statementUrl || `https://codeforces.com/${isGym ? 'gym' : 'contest'}/${contestId}/problem/${p.id}`
        }));

        // Add to contest database (in-memory)
        _state.contestDatabase[internalContestId] = contest;
        console.log('✅ Added to contestDatabase:', internalContestId);

        // Save to user's Codeforces contests (persisted to Firestore)
        // Create a clean copy matching ICPC structure
        const cfBaseUrl = `https://codeforces.com/${isGym ? 'gym' : 'contest'}/${contestId}`;

        // Build link object (matching ICPC structure)
        const link = {
            CF: contest.link?.contest || cfBaseUrl,
            statements: contest.link?.statements || `${cfBaseUrl}/problems`,
            standing: contest.link?.standings || `${cfBaseUrl}/standings`
        };
        // Add optional links if available
        if (contest.link?.editorials) {
            link.editorials = contest.link.editorials;
        }
        if (contest.link?.announcement) {
            link.official = contest.link.announcement;
        }

        // Build crawled_data from materials (PDFs and attachments)
        const crawled_data = {};
        if (contest.materials && Array.isArray(contest.materials)) {
            contest.materials.forEach(m => {
                if (m.url && m.text) {
                    const key = `cf-${m.text.replace(/[^a-zA-Z0-9]/g, '-')}`;
                    crawled_data[key] = m.url;
                }
            });
        }

        const cleanContest = {
            id: internalContestId,
            name: contest.name || `Contest ${contestId}`,
            category: ['Codeforces', contestType],
            year: String(contest.contestId || contestId),
            source: 'codeforces',
            sourceUrl: contest.sourceUrl || cfBaseUrl,
            link,
            problems: contest.problems.map(p => ({
                id: String(p.id || ''),
                title: String(p.title || p.id || ''),
                CF: String(p.CF || p.statementUrl || `${cfBaseUrl}/problem/${p.id}`)
            }))
        };

        // Add crawled_data if not empty
        if (Object.keys(crawled_data).length > 0) {
            cleanContest.crawled_data = crawled_data;
        }

        // Debug: check for any remaining undefined
        console.log('📋 cleanContest before save:', JSON.stringify(cleanContest, (k, v) => v === undefined ? '__UNDEFINED__' : v));
        _state.userCodeforcesContests[internalContestId] = cleanContest;
        console.log('✅ Added to userCodeforcesContests:', internalContestId);
        console.log('📊 Contest being saved:', {
            name: cleanContest.name,
            contestNum: cleanContest.contestNum,
            problemCount: cleanContest.problems.length,
            firstProblem: cleanContest.problems[0]
        });
        console.log('📊 Current userCodeforcesContests:', Object.keys(_state.userCodeforcesContests));

        // This will trigger Firestore save
        _state.saveUserCodeforcesContests();

        // Add to practice records
        _state.addPracticeRecord(internalContestId, date);

        console.log('✅ Codeforces contest fully added:', internalContestId);
        return internalContestId;

    } catch (error) {
        console.error('❌ Error adding Codeforces contest:', error);
        throw error;
    }
}

/**
 * Show form to add Codeforces contest
 */
export function showAddCodeforcesForm() {
    const container = document.getElementById('add-record-form-container');

    container.innerHTML = `
        <div class="add-record-form">
            <h2>Add Codeforces Contest</h2>
            <div class="form-group">
                <label for="cf-contest-input">Contest ID or URL:</label>
                <input type="text" id="cf-contest-input" placeholder="e.g., 1891 or https://codeforces.com/contest/1891" />
                <div class="input-hint">Enter a Codeforces contest ID (e.g., 1891) or full URL</div>
            </div>
            <div class="form-group">
                <label for="cf-record-date">Date:</label>
                <input type="date" id="cf-record-date" value="${new Date().toISOString().split('T')[0]}" />
            </div>
            <div class="form-buttons">
                <button id="cf-add-btn" class="primary-btn">Add Contest</button>
                <button id="cf-cancel-btn" class="secondary-btn">Cancel</button>
            </div>
            <div id="cf-status" class="status"></div>
        </div>
    `;

    // Add event listeners
    document.getElementById('cf-add-btn').addEventListener('click', handleAddCodeforcesContest);
    document.getElementById('cf-cancel-btn').addEventListener('click', () => {
        container.innerHTML = '';
    });
}

/**
 * Handle adding Codeforces contest
 */
async function handleAddCodeforcesContest() {
    const input = document.getElementById('cf-contest-input').value;
    const date = document.getElementById('cf-record-date').value;
    const statusEl = document.getElementById('cf-status');
    const addBtn = document.getElementById('cf-add-btn');

    // Parse input
    const parsed = parseCodeforcesInput(input);
    if (!parsed) {
        statusEl.textContent = 'Invalid contest ID or URL';
        statusEl.className = 'status error show';
        return;
    }

    // Show loading state
    addBtn.disabled = true;
    addBtn.textContent = 'Adding...';
    statusEl.textContent = 'Starting...';
    statusEl.className = 'status show';

    // Status callback to update UI during fetch
    const updateStatus = (message) => {
        statusEl.textContent = message;
    };

    try {
        await addCodeforcesContest(parsed.id, parsed.isGym, date, updateStatus);

        // Success - re-render page
        statusEl.textContent = 'Contest added successfully!';
        statusEl.className = 'status success show';

        // Clear form and re-render timeline
        setTimeout(() => {
            document.getElementById('add-record-form-container').innerHTML = '';
            createPracticeRecordsPage();
        }, 1000);

    } catch (error) {
        statusEl.textContent = `Error: ${error.message}`;
        statusEl.className = 'status error show';
        addBtn.disabled = false;
        addBtn.textContent = 'Add Contest';
    }
}

// ========== QOJ Integration ==========

/**
 * Parse QOJ URL or contest ID
 * @param {string} input - Contest ID or URL
 * @returns {{id: string}|null}
 */
function parseQOJInput(input) {
    input = input.trim();

    // Try to match URL format: qoj.ac/contest/123
    const contestMatch = input.match(/qoj\.ac\/contest\/(\d+)/);
    if (contestMatch) return { id: contestMatch[1] };

    // Try to parse as just a number
    if (/^\d+$/.test(input)) {
        return { id: input };
    }

    return null;
}

/**
 * Get the R2 cache key for a QOJ contest
 */
function getQOJCacheKey(contestId) {
    return `cache/qoj/contest/${contestId}.json`;
}

/**
 * Enqueue a QOJ crawl job
 */
async function enqueueQOJJob(contestId, cacheKey) {
    const qojUrl = `https://qoj.ac/contest/${contestId}`;

    const response = await fetch(`${CRAWLER_API_URL}/enqueue/fetch/qoj?token=${CRAWLER_API_TOKEN}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            url: qojUrl,
            outputKey: cacheKey
        })
    });

    if (!response.ok) {
        const errorText = await response.text();
        throw new Error(`Failed to enqueue job: ${response.status} - ${errorText}`);
    }

    const result = await response.json();

    if (!result.ok) {
        throw new Error(result.error || 'Failed to enqueue job');
    }

    console.log('📤 QOJ Job enqueued:', result.jobId);
    return result.jobId;
}

/**
 * Fetch QOJ contest data
 */
async function fetchQOJContestData(contestId, onStatus) {
    const cacheKey = getQOJCacheKey(contestId);

    // Step 1: Check cache
    if (onStatus) onStatus('Checking cache...');
    const cached = await checkCache(cacheKey);
    if (cached) {
        console.log('✅ Using cached QOJ contest data:', cached.name);
        return cached;
    }

    // Step 2: Enqueue crawl job
    if (onStatus) onStatus('Queuing crawl job...');
    const jobId = await enqueueQOJJob(contestId, cacheKey);

    // Step 3: Poll until done
    const job = await pollJobStatus(jobId, onStatus);

    // Step 4: Fetch result
    if (onStatus) onStatus('Fetching result...');
    const contestData = await fetchJobResult(job.outputKey);

    console.log('✅ Fetched QOJ contest data:', contestData.name);
    return contestData;
}

/**
 * Add QOJ contest to database and practice records
 */
export async function addQOJContest(contestId, date, onStatus) {
    try {
        const contest = await fetchQOJContestData(contestId, onStatus);

        console.log('📋 Raw QOJ contest data:', JSON.stringify(contest, null, 2));

        // Construct internal ID
        const internalContestId = `QOJ > Contest > ${contest.contestId || contestId}`;
        const qojBaseUrl = `https://qoj.ac/contest/${contest.contestId || contestId}`;

        // Normalize problems - QOJ returns: {id, title, problemId, link}
        const normalizedProblems = (contest.problems || []).map(p => ({
            id: String(p.id || ''),
            title: String(p.title || p.id || ''),
            QOJ: String(p.link || `${qojBaseUrl}/problem/${p.problemId || p.id}`)
        }));

        // Build link object (matching ICPC structure)
        const link = {
            QOJ: contest.link?.contest || qojBaseUrl,
            standing: contest.link?.standings || `${qojBaseUrl}/standings`
        };
        // Add optional links if available
        if (contest.link?.statements) {
            link.statements = contest.link.statements;
        }
        if (contest.link?.editorials) {
            link.editorials = contest.link.editorials;
        }

        // Build crawled_data from attachments
        const crawled_data = {};
        if (contest.attachments && Array.isArray(contest.attachments)) {
            contest.attachments.forEach(a => {
                if (a.url && a.text) {
                    const key = `qoj-${a.text.replace(/[^a-zA-Z0-9]/g, '-')}`;
                    crawled_data[key] = a.url;
                }
            });
        }

        // Create clean contest matching ICPC structure
        const cleanContest = {
            id: internalContestId,
            name: String(contest.name || `QOJ Contest ${contestId}`),
            category: contest.category || ['QOJ', 'Contest'],
            year: String(contest.contestId || contestId),
            source: 'qoj',
            sourceUrl: String(contest.sourceUrl || qojBaseUrl),
            link,
            problems: normalizedProblems
        };

        // Add crawled_data if not empty
        if (Object.keys(crawled_data).length > 0) {
            cleanContest.crawled_data = crawled_data;
        }

        // Add to contest database (in-memory)
        _state.contestDatabase[internalContestId] = cleanContest;
        console.log('✅ Added QOJ to contestDatabase:', internalContestId);

        // Save to Firestore
        console.log('📋 QOJ cleanContest before save:', JSON.stringify(cleanContest, (k, v) => v === undefined ? '__UNDEFINED__' : v));
        _state.userCodeforcesContests[internalContestId] = cleanContest;
        _state.saveUserCodeforcesContests();
        _state.addPracticeRecord(internalContestId, date);

        console.log('✅ QOJ contest fully added:', internalContestId);
        return internalContestId;
    } catch (error) {
        console.error('❌ Error adding QOJ contest:', error);
        throw error;
    }
}

/**
 * Show form to add QOJ contest
 */
export function showAddQOJForm() {
    const container = document.getElementById('add-record-form-container');

    container.innerHTML = `
        <div class="add-record-form">
            <h2>Add QOJ Contest</h2>
            <div class="form-group">
                <label for="qoj-contest-input">Contest ID or URL:</label>
                <input type="text" id="qoj-contest-input" placeholder="e.g., 1234 or https://qoj.ac/contest/1234" />
                <div class="input-hint">Enter a QOJ contest ID (e.g., 1234) or full URL</div>
            </div>
            <div class="form-group">
                <label for="qoj-record-date">Date:</label>
                <input type="date" id="qoj-record-date" value="${new Date().toISOString().split('T')[0]}" />
            </div>
            <div class="form-buttons">
                <button id="qoj-add-btn" class="primary-btn">Add Contest</button>
                <button id="qoj-cancel-btn" class="secondary-btn">Cancel</button>
            </div>
            <div id="qoj-status" class="status"></div>
        </div>
    `;

    document.getElementById('qoj-add-btn').addEventListener('click', handleAddQOJContest);
    document.getElementById('qoj-cancel-btn').addEventListener('click', () => {
        container.innerHTML = '';
    });
}

/**
 * Handle adding QOJ contest
 */
async function handleAddQOJContest() {
    const input = document.getElementById('qoj-contest-input').value;
    const date = document.getElementById('qoj-record-date').value;
    const statusEl = document.getElementById('qoj-status');
    const addBtn = document.getElementById('qoj-add-btn');

    const parsed = parseQOJInput(input);
    if (!parsed) {
        statusEl.textContent = 'Invalid contest ID or URL';
        statusEl.className = 'status error show';
        return;
    }

    addBtn.disabled = true;
    addBtn.textContent = 'Adding...';
    statusEl.textContent = 'Starting...';
    statusEl.className = 'status show';

    const updateStatus = (message) => {
        statusEl.textContent = message;
    };

    try {
        await addQOJContest(parsed.id, date, updateStatus);

        statusEl.textContent = 'Contest added successfully!';
        statusEl.className = 'status success show';

        setTimeout(() => {
            document.getElementById('add-record-form-container').innerHTML = '';
            createPracticeRecordsPage();
        }, 1000);

    } catch (error) {
        statusEl.textContent = `Error: ${error.message}`;
        statusEl.className = 'status error show';
        addBtn.disabled = false;
        addBtn.textContent = 'Add Contest';
    }
}

// ========== BOJ Integration ==========

/**
 * Parse BOJ URL or category ID
 * @param {string} input - Category ID or URL
 * @returns {{id: string}|null}
 */
function parseBOJInput(input) {
    input = input.trim();

    // Try to match URL format: acmicpc.net/category/detail/123 or /category/123
    const detailMatch = input.match(/acmicpc\.net\/category\/detail\/(\d+)/);
    if (detailMatch) return { id: detailMatch[1] };

    const categoryMatch = input.match(/acmicpc\.net\/category\/(\d+)/);
    if (categoryMatch) return { id: categoryMatch[1] };

    // Try to parse as just a number
    if (/^\d+$/.test(input)) {
        return { id: input };
    }

    return null;
}

/**
 * Get the R2 cache key for a BOJ category
 */
function getBOJCacheKey(categoryId) {
    return `cache/boj/category/${categoryId}.json`;
}

/**
 * Enqueue a BOJ crawl job
 */
async function enqueueBOJJob(categoryId, cacheKey) {
    const bojUrl = `https://www.acmicpc.net/category/detail/${categoryId}`;

    const response = await fetch(`${CRAWLER_API_URL}/enqueue/fetch/boj?token=${CRAWLER_API_TOKEN}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            url: bojUrl,
            outputKey: cacheKey
        })
    });

    if (!response.ok) {
        const errorText = await response.text();
        throw new Error(`Failed to enqueue job: ${response.status} - ${errorText}`);
    }

    const result = await response.json();

    if (!result.ok) {
        throw new Error(result.error || 'Failed to enqueue job');
    }

    console.log('📤 BOJ Job enqueued:', result.jobId);
    return result.jobId;
}

/**
 * Fetch BOJ contest data
 */
async function fetchBOJContestData(categoryId, onStatus) {
    const cacheKey = getBOJCacheKey(categoryId);

    // Step 1: Check cache
    if (onStatus) onStatus('Checking cache...');
    const cached = await checkCache(cacheKey);
    if (cached) {
        console.log('✅ Using cached BOJ contest data:', cached.name);
        return cached;
    }

    // Step 2: Enqueue crawl job
    if (onStatus) onStatus('Queuing crawl job...');
    const jobId = await enqueueBOJJob(categoryId, cacheKey);

    // Step 3: Poll until done
    const job = await pollJobStatus(jobId, onStatus);

    // Step 4: Fetch result
    if (onStatus) onStatus('Fetching result...');
    const contestData = await fetchJobResult(job.outputKey);

    console.log('✅ Fetched BOJ contest data:', contestData.name);
    return contestData;
}

/**
 * Add BOJ contest to database and practice records
 */
export async function addBOJContest(categoryId, date, onStatus) {
    try {
        const contest = await fetchBOJContestData(categoryId, onStatus);

        console.log('📋 Raw BOJ contest data:', JSON.stringify(contest, null, 2));

        // Construct internal ID
        const internalContestId = `BOJ > Category > ${contest.categoryId || categoryId}`;
        const bojBaseUrl = `https://www.acmicpc.net/category/detail/${contest.categoryId || categoryId}`;

        // Get problems (BOJ may have divisions or flat problems)
        let rawProblems = contest.problems || [];
        if (contest.divisions && contest.divisions.length > 0) {
            // Flatten divisions into single problem list
            rawProblems = contest.divisions.flatMap(div => div.problems || []);
        }

        // Normalize problems - BOJ returns: {number, letter, title, link}
        // Use letter as id if available (like ICPC "A", "B"), otherwise use number
        const normalizedProblems = rawProblems.map((p, idx) => ({
            id: String(p.letter || p.number || idx + 1),
            title: String(p.title || p.number || ''),
            BOJ: String(p.link || `https://www.acmicpc.net/problem/${p.number || p.id}`)
        }));

        // Build link object (matching ICPC structure)
        const link = {
            BOJ: bojBaseUrl
        };

        // Add external links if available
        if (contest.externalLinks && Array.isArray(contest.externalLinks)) {
            contest.externalLinks.forEach(ext => {
                if (ext.url && ext.text) {
                    // Try to identify the link type
                    const textLower = ext.text.toLowerCase();
                    if (textLower.includes('codeforces') || ext.url.includes('codeforces.com')) {
                        link.CF = ext.url;
                    } else if (textLower.includes('qoj') || ext.url.includes('qoj.ac')) {
                        link.QOJ = ext.url;
                    } else if (textLower.includes('standing') || textLower.includes('scoreboard')) {
                        link.standing = ext.url;
                    } else if (textLower.includes('editorial') || textLower.includes('solution')) {
                        link.editorials = ext.url;
                    } else if (textLower.includes('statement') || textLower.includes('problem')) {
                        link.statements = ext.url;
                    }
                }
            });
        }

        // Build category path if available
        const category = contest.categoryPath && contest.categoryPath.length > 0
            ? ['BOJ', ...contest.categoryPath]
            : ['BOJ', 'Category'];

        // Create clean contest matching ICPC structure
        const cleanContest = {
            id: internalContestId,
            name: String(contest.name || `BOJ Category ${categoryId}`),
            category,
            year: String(contest.categoryId || categoryId),
            source: 'boj',
            sourceUrl: String(contest.sourceUrl || bojBaseUrl),
            link,
            problems: normalizedProblems
        };

        // Add shortCode if available
        if (contest.shortCode) {
            cleanContest.shortCode = contest.shortCode;
        }

        // Add to contest database (in-memory)
        _state.contestDatabase[internalContestId] = cleanContest;
        console.log('✅ Added BOJ to contestDatabase:', internalContestId);

        // Save to Firestore
        console.log('📋 BOJ cleanContest before save:', JSON.stringify(cleanContest, (k, v) => v === undefined ? '__UNDEFINED__' : v));
        _state.userCodeforcesContests[internalContestId] = cleanContest;
        _state.saveUserCodeforcesContests();
        _state.addPracticeRecord(internalContestId, date);

        console.log('✅ BOJ contest fully added:', internalContestId);
        return internalContestId;
    } catch (error) {
        console.error('❌ Error adding BOJ contest:', error);
        throw error;
    }
}

/**
 * Show form to add BOJ contest
 */
export function showAddBOJForm() {
    const container = document.getElementById('add-record-form-container');

    container.innerHTML = `
        <div class="add-record-form">
            <h2>Add BOJ Contest</h2>
            <div class="form-group">
                <label for="boj-contest-input">Category ID or URL:</label>
                <input type="text" id="boj-contest-input" placeholder="e.g., 3948 or https://www.acmicpc.net/category/detail/3948" />
                <div class="input-hint">Enter a BOJ category ID (e.g., 3948) or full URL</div>
            </div>
            <div class="form-group">
                <label for="boj-record-date">Date:</label>
                <input type="date" id="boj-record-date" value="${new Date().toISOString().split('T')[0]}" />
            </div>
            <div class="form-buttons">
                <button id="boj-add-btn" class="primary-btn">Add Contest</button>
                <button id="boj-cancel-btn" class="secondary-btn">Cancel</button>
            </div>
            <div id="boj-status" class="status"></div>
        </div>
    `;

    document.getElementById('boj-add-btn').addEventListener('click', handleAddBOJContest);
    document.getElementById('boj-cancel-btn').addEventListener('click', () => {
        container.innerHTML = '';
    });
}

/**
 * Handle adding BOJ contest
 */
async function handleAddBOJContest() {
    const input = document.getElementById('boj-contest-input').value;
    const date = document.getElementById('boj-record-date').value;
    const statusEl = document.getElementById('boj-status');
    const addBtn = document.getElementById('boj-add-btn');

    const parsed = parseBOJInput(input);
    if (!parsed) {
        statusEl.textContent = 'Invalid category ID or URL';
        statusEl.className = 'status error show';
        return;
    }

    addBtn.disabled = true;
    addBtn.textContent = 'Adding...';
    statusEl.textContent = 'Starting...';
    statusEl.className = 'status show';

    const updateStatus = (message) => {
        statusEl.textContent = message;
    };

    try {
        await addBOJContest(parsed.id, date, updateStatus);

        statusEl.textContent = 'Contest added successfully!';
        statusEl.className = 'status success show';

        setTimeout(() => {
            document.getElementById('add-record-form-container').innerHTML = '';
            createPracticeRecordsPage();
        }, 1000);

    } catch (error) {
        statusEl.textContent = `Error: ${error.message}`;
        statusEl.className = 'status error show';
        addBtn.disabled = false;
        addBtn.textContent = 'Add Contest';
    }
}
