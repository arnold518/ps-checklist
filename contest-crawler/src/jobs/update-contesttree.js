/**
 * Contesttree.json management - handles hierarchical contest tree updates
 *
 * Tree structure: recursive arrays
 * - First element is directory name
 * - Other elements are either:
 *   - String (contest ID) - leaf nodes
 *   - Array - subdirectory nodes
 *
 * Example:
 * ["ICPC"
 *     ,["World Finals"
 *         ,"ICPC > World Finals > 2023 > timestamp"
 *         ,"ICPC > World Finals > 2022 > timestamp"
 *     ]
 * ]
 */

import { parseContestId } from '../utils/misc.js';

const CONTESTTREE_KEY = 'icpc/contesttree.json';

/**
 * Read contesttree.json from R2
 * @param {Object} env - Worker environment with R2 binding
 * @returns {Array} - Contest tree structure
 */
export async function readContestTree(env) {
    try {
        const existing = await env.CONTEST_BUCKET.get(CONTESTTREE_KEY);
        if (existing) {
            const text = await existing.text();
            return JSON.parse(text);
        }
    } catch (e) {
        // If file doesn't exist or is invalid, return empty ICPC root
    }
    return ['ICPC'];
}

/**
 * Serialize contest tree with custom formatting
 * Preserves the styling convention:
 * - 4 spaces per indentation level
 * - Each child on new line with leading comma
 * - First element (name) has no leading comma
 *
 * @param {Array} tree - Contest tree structure
 * @returns {string} - Formatted JSON string
 */
export function serializeContestTree(tree) {
    return serializeNode(tree, 0) + '\n';
}

function serializeNode(node, depth) {
    const indent = '    '.repeat(depth);
    const childIndent = '    '.repeat(depth + 1);

    if (typeof node === 'string') {
        // Leaf node (contest ID)
        return JSON.stringify(node);
    }

    if (!Array.isArray(node) || node.length === 0) {
        return '[]';
    }

    // Directory node
    const lines = [];

    // First element (directory name) - no leading comma
    lines.push('[' + JSON.stringify(node[0]));

    // Rest of elements - leading comma
    for (let i = 1; i < node.length; i++) {
        const child = node[i];
        if (typeof child === 'string') {
            // Contest ID (leaf)
            lines.push(childIndent + ',' + JSON.stringify(child));
        } else if (Array.isArray(child)) {
            // Subdirectory
            const serialized = serializeNode(child, depth + 1);
            lines.push(childIndent + ',' + serialized);
        }
    }

    // Closing bracket
    lines.push(indent + ']');

    return lines.join('\n');
}

/**
 * Write contesttree.json to R2
 * @param {Array} tree - Contest tree structure
 * @param {Object} env - Worker environment with R2 binding
 */
export async function writeContestTree(tree, env) {
    const content = serializeContestTree(tree);
    await env.CONTEST_BUCKET.put(CONTESTTREE_KEY, content, {
        httpMetadata: { contentType: 'application/json; charset=utf-8' },
    });
}

/**
 * Extract year from contest ID for sorting
 * Contest ID format: "ICPC > ... > YEAR > timestamp"
 * @param {string} contestId
 * @returns {string|null} - Year string or null
 */
function extractYear(contestId) {
    const { parts } = parseContestId(contestId);
    // Year is typically second-to-last part (before timestamp)
    // e.g., "ICPC > World Finals > 2023 > 2025-05-14 00:27:30.321870"
    if (parts.length >= 2) {
        const yearCandidate = parts[parts.length - 2];
        // Match year patterns: 2023, 2020-I, 2020-II, etc.
        if (/^\d{4}(-[IVX]+)?$/.test(yearCandidate)) {
            return yearCandidate;
        }
    }
    return null;
}

/**
 * Compare two contest IDs for descending year order
 * @param {string} a - Contest ID
 * @param {string} b - Contest ID
 * @returns {number} - Comparison result
 */
function compareContestIds(a, b) {
    const yearA = extractYear(a) || '';
    const yearB = extractYear(b) || '';
    // Descending order: higher years first
    return yearB.localeCompare(yearA);
}

/**
 * Navigate to a directory node, creating path if needed
 * @param {Array} tree - Root tree
 * @param {Array} path - Path segments (e.g., ['World Finals'])
 * @returns {Array} - Target directory node
 */
function navigateToDir(tree, path) {
    let current = tree;

    for (const segment of path) {
        // Find existing subdirectory
        let found = null;
        for (let i = 1; i < current.length; i++) {
            const child = current[i];
            if (Array.isArray(child) && child[0] === segment) {
                found = child;
                break;
            }
        }

        if (!found) {
            // Create new subdirectory
            found = [segment];
            current.push(found);
        }

        current = found;
    }

    return current;
}

/**
 * Insert contest ID into a directory node in descending year order
 * @param {Array} dir - Directory node
 * @param {string} contestId - Contest ID to insert
 */
function insertContestInOrder(dir, contestId) {
    // Check if already exists
    for (let i = 1; i < dir.length; i++) {
        if (dir[i] === contestId) {
            return; // Already exists
        }
    }

    // Find insertion point (among string entries only, after subdirs)
    // Subdirs come first, then contest IDs
    let insertIdx = dir.length;

    for (let i = 1; i < dir.length; i++) {
        const child = dir[i];
        if (typeof child === 'string') {
            // Found first contest ID
            // Find correct position in descending year order
            for (let j = i; j < dir.length; j++) {
                if (typeof dir[j] === 'string') {
                    if (compareContestIds(contestId, dir[j]) < 0) {
                        // contestId should come before dir[j]
                        insertIdx = j;
                        break;
                    }
                }
            }
            break;
        }
    }

    // Insert at found position
    dir.splice(insertIdx, 0, contestId);
}

/**
 * Build category path from contest ID
 * Example: "ICPC > World Finals > 2023 > timestamp" -> ["World Finals"]
 * Example: "ICPC > Regionals > Asia Pacific > Regionals > Korea > 2024 > timestamp"
 *          -> ["Regionals", "Asia Pacific", "Regionals", "Korea"]
 *
 * @param {string} contestId
 * @returns {Array} - Path segments (excluding root "ICPC", year, and timestamp)
 */
function buildCategoryPath(contestId) {
    const { parts } = parseContestId(contestId);

    // Remove first element (root category, e.g., "ICPC")
    // Remove last element (timestamp)
    // Remove second-to-last if it's a year

    if (parts.length < 3) return [];

    // parts: ["ICPC", "World Finals", "2023", "timestamp"]
    // We want: ["World Finals"]

    const withoutRoot = parts.slice(1); // ["World Finals", "2023", "timestamp"]
    const withoutTimestamp = withoutRoot.slice(0, -1); // ["World Finals", "2023"]

    // Remove year if present
    if (withoutTimestamp.length > 0) {
        const last = withoutTimestamp[withoutTimestamp.length - 1];
        if (/^\d{4}(-[IVX]+)?$/.test(last)) {
            return withoutTimestamp.slice(0, -1); // ["World Finals"]
        }
    }

    return withoutTimestamp;
}

/**
 * Update contesttree.json - add a contest entry in the correct position
 * @param {string} contestId - Full contest ID
 * @param {Object} env - Worker environment with R2 binding
 */
export async function updateContestTree(contestId, env) {
    const tree = await readContestTree(env);

    // Build category path from contest ID
    const categoryPath = buildCategoryPath(contestId);

    // Navigate to target directory (creating if needed)
    const targetDir = navigateToDir(tree, categoryPath);

    // Insert contest ID in descending year order
    insertContestInOrder(targetDir, contestId);

    // Write back
    await writeContestTree(tree, env);
}
