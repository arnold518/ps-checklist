/**
 * Google Sheets Macro for Contest List Manager
 * Migrated to use Cloudflare Worker API instead of GitHub
 */

// ============== Configuration ==============

const CLOUDFLARE_CONFIG = {
  // Base URL for the Cloudflare Worker
  baseUrl: 'https://contest-crawler.arnoldpark03.workers.dev',

  // Endpoints
  endpoints: {
    loadIcpc: '/enqueue/load/icpc',
    loadCf: '/enqueue/load/cf',
  }
};

// ============== UI Functions ==============

function onOpen() {
  var ui = SpreadsheetApp.getUi();
  ui.createMenu('Contest List Manager')
    .addItem('Process Selected Rows', 'showRowSelectionDialog')
    .addItem('Configure API Token', 'showTokenDialog')
    .addToUi();
}

function showRowSelectionDialog() {
  var html = HtmlService.createHtmlOutputFromFile('RowSelectionDialog')
    .setWidth(700)
    .setHeight(600);
  SpreadsheetApp.getUi().showModalDialog(html, 'Select Rows to Process');
}

function showTokenDialog() {
  var ui = SpreadsheetApp.getUi();
  var currentToken = PropertiesService.getScriptProperties().getProperty('CLOUDFLARE_TOKEN') || '';
  var maskedToken = currentToken ? '****' + currentToken.slice(-4) : '(not set)';

  var result = ui.prompt(
    'Configure API Token',
    `Current token: ${maskedToken}\n\nEnter new Cloudflare API token:`,
    ui.ButtonSet.OK_CANCEL
  );

  if (result.getSelectedButton() == ui.Button.OK) {
    var newToken = result.getResponseText().trim();
    if (newToken) {
      PropertiesService.getScriptProperties().setProperty('CLOUDFLARE_TOKEN', newToken);
      ui.alert('Token saved successfully!');
    }
  }
}

function getCurrentSheetName() {
  return SpreadsheetApp.getActiveSpreadsheet().getActiveSheet().getName();
}

// ============== Main Processing ==============

/**
 * Process selected rows and send to Cloudflare API
 * @param {number[]} rowNumbers - Array of row numbers to process
 * @param {boolean} sendToApi - Whether to send to Cloudflare API (true) or just preview (false)
 * @returns {string} Result message or preview JSON
 */
function processSelectedRows(rowNumbers, sendToApi = false) {
  const scriptProperties = PropertiesService.getScriptProperties();
  const apiToken = scriptProperties.getProperty('CLOUDFLARE_TOKEN');

  if (sendToApi && !apiToken) {
    throw new Error('Cloudflare API token not configured. Use "Configure API Token" from the menu.');
  }

  const sheet = SpreadsheetApp.getActiveSpreadsheet().getActiveSheet();
  const data = sheet.getDataRange().getValues();
  const headers = data[0];

  const entries = [];
  const results = [];

  // Process each row
  rowNumbers.forEach(rowNum => {
    try {
      if (rowNum <= 1 || rowNum > data.length) return;

      const rowData = data[rowNum - 1];
      const formData = {};

      headers.forEach((header, colIndex) => {
        if (header && rowData[colIndex]) {
          formData[header] = rowData[colIndex];
        }
      });

      // Build entry based on contest type
      const entry = buildEntry(formData, headers);
      if (entry) {
        entries.push({ rowNum, entry });
      }
    } catch (error) {
      Logger.log(`Error processing row ${rowNum}: ${error.message}`);
      results.push({ rowNum, success: false, error: error.message });
    }
  });

  // Preview mode - just return JSON
  if (!sendToApi) {
    return JSON.stringify(entries.map(e => e.entry), null, 2);
  }

  // Send each entry to API
  entries.forEach(({ rowNum, entry }) => {
    try {
      const endpoint = determineEndpoint(entry);
      const response = callCloudflareAPI(endpoint, entry, apiToken);
      results.push({
        rowNum,
        success: true,
        jobId: response.jobId,
        statusUrl: response.statusUrl
      });
      Logger.log(`Row ${rowNum}: Job queued - ${response.jobId}`);
    } catch (error) {
      results.push({ rowNum, success: false, error: error.message });
      Logger.log(`Row ${rowNum}: Failed - ${error.message}`);
    }
  });

  // Summary
  const successCount = results.filter(r => r.success).length;
  const failCount = results.filter(r => !r.success).length;

  let summary = `Processed ${results.length} rows: ${successCount} succeeded, ${failCount} failed.\n\n`;

  results.forEach(r => {
    if (r.success) {
      summary += `Row ${r.rowNum}: ✓ Job ${r.jobId}\n`;
    } else {
      summary += `Row ${r.rowNum}: ✗ ${r.error}\n`;
    }
  });

  return summary;
}

/**
 * Build entry object from form data
 */
function buildEntry(formData, headers) {
  // Determine if this is ICPC or Codeforces contest
  const category = formData["Category"];

  if (!category) {
    throw new Error('Category is required');
  }

  // Check if it's a Codeforces-only contest (no Category hierarchy, just CF URL)
  const isCfOnly = category.toLowerCase().startsWith('codeforces') &&
                   !formData["BOJ URL"] &&
                   !formData["QOJ URL"] &&
                   formData["CF URL"];

  if (isCfOnly) {
    return buildCfEntry(formData, headers);
  } else {
    return buildIcpcEntry(formData, headers);
  }
}

/**
 * Build ICPC contest entry
 */
function buildIcpcEntry(formData, headers) {
  if (!formData["Category"] || !formData["Year"]) {
    throw new Error('Category and Year are required for ICPC contests');
  }

  const categoryParts = formData["Category"].split(' > ').map(s => s.trim());
  const year = String(formData["Year"]).trim();

  // Build ID: "ICPC > World Finals > 2023"
  const id = [...categoryParts, year].join(' > ');

  const entry = { id };

  // Add URL fields
  const urlFields = {
    "Official URL": "official_url",
    "Standing URL": "standing_url",
    "BOJ URL": "boj_url",
    "CF URL": "cf_url",
    "QOJ URL": "qoj_url",
    "OJUZ URL": "ojuz_url",
    "Statements URL": "statements_url",
    "Editorials URL": "editorials_url"
  };

  for (const [headerName, key] of Object.entries(urlFields)) {
    if (formData[headerName]) {
      entry[key] = formData[headerName];
    }
  }

  return entry;
}

/**
 * Build Codeforces contest entry
 */
function buildCfEntry(formData, headers) {
  if (!formData["CF URL"]) {
    throw new Error('CF URL is required for Codeforces contests');
  }

  const entry = {
    cf_url: formData["CF URL"]
  };

  // Optional: custom ID from Category
  if (formData["Category"]) {
    entry.id = formData["Category"];
  }

  // Add optional URL fields
  if (formData["Statements URL"]) {
    entry.statements_url = formData["Statements URL"];
  }
  if (formData["Editorials URL"]) {
    entry.editorials_url = formData["Editorials URL"];
  }
  if (formData["Standing URL"]) {
    entry.standing_url = formData["Standing URL"];
  }

  return entry;
}

/**
 * Determine which endpoint to use based on entry
 */
function determineEndpoint(entry) {
  // If entry has 'id' with ICPC-style format or has boj_url/qoj_url, use ICPC endpoint
  if (entry.boj_url || entry.qoj_url || entry.ojuz_url ||
      (entry.id && !entry.id.toLowerCase().startsWith('codeforces'))) {
    return CLOUDFLARE_CONFIG.endpoints.loadIcpc;
  }

  // Otherwise use CF endpoint
  return CLOUDFLARE_CONFIG.endpoints.loadCf;
}

// ============== API Functions ==============

/**
 * Call Cloudflare Worker API
 * @param {string} endpoint - API endpoint path
 * @param {Object} payload - Request body
 * @param {string} token - API token
 * @returns {Object} Response data
 */
function callCloudflareAPI(endpoint, payload, token) {
  const url = `${CLOUDFLARE_CONFIG.baseUrl}${endpoint}?token=${encodeURIComponent(token)}`;

  const options = {
    method: 'post',
    contentType: 'application/json',
    payload: JSON.stringify(payload),
    muteHttpExceptions: true
  };

  const response = UrlFetchApp.fetch(url, options);
  const responseCode = response.getResponseCode();
  const responseText = response.getContentText();

  if (responseCode !== 200) {
    let errorMsg = `API error (${responseCode})`;
    try {
      const errorData = JSON.parse(responseText);
      errorMsg = errorData.error || errorMsg;
    } catch (e) {
      errorMsg = responseText || errorMsg;
    }
    throw new Error(errorMsg);
  }

  return JSON.parse(responseText);
}

/**
 * Check job status
 * @param {string} jobId - Job ID to check
 * @returns {Object} Job status
 */
function checkJobStatus(jobId) {
  const url = `${CLOUDFLARE_CONFIG.baseUrl}/job?id=${encodeURIComponent(jobId)}`;

  const response = UrlFetchApp.fetch(url, { muteHttpExceptions: true });

  if (response.getResponseCode() !== 200) {
    throw new Error(`Failed to check job status: ${response.getContentText()}`);
  }

  return JSON.parse(response.getContentText());
}

// ============== Utility Functions ==============

/**
 * Parse range input (e.g., "1-5, 7, 10-12")
 */
function parseRangeInput(input) {
  const result = [];
  const items = input.split(/[\n,]+/);

  items.forEach(item => {
    item = item.trim();
    if (item.includes('-')) {
      const [start, end] = item.split('-').map(num => parseInt(num.trim()));
      if (!isNaN(start) && !isNaN(end)) {
        for (let i = Math.min(start, end); i <= Math.max(start, end); i++) {
          result.push(i);
        }
      }
    } else {
      const num = parseInt(item, 10);
      if (!isNaN(num)) result.push(num);
    }
  });

  return result.filter((num, index, self) => self.indexOf(num) === index).sort((a, b) => a - b);
}

/**
 * Get sheet data for preview in dialog
 */
function getSheetPreview() {
  const sheet = SpreadsheetApp.getActiveSpreadsheet().getActiveSheet();
  const data = sheet.getDataRange().getValues();

  return {
    headers: data[0],
    rowCount: data.length,
    sampleRows: data.slice(1, 6) // First 5 data rows
  };
}
