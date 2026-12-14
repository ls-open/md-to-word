#!/usr/bin/env node
'use strict';

/**
 * citeproc-js differential-testing runner.
 *
 *   node runner.cjs <job.json>
 *
 * Reads a job description, renders citation clusters and the bibliography with
 * citeproc-js, and writes a single JSON object to stdout. Nothing else is
 * written to stdout; any console noise produced by citeproc is redirected to
 * stderr and collected into `warnings`.
 *
 * Job:
 *   {
 *     "stylePath": "/abs/path/style.csl",
 *     "localePath": "/abs/path/locales-en-US.xml",
 *     "locale": "en-US",
 *     "items": [ CSL-JSON, ... ],
 *     "citations": [ { "items": [ { "id": "a", "locator": "3",
 *                                  "label": "page", "prefix": "see",
 *                                  "suppress-author": true } ] }, ... ]
 *   }
 *
 * Output:
 *   {
 *     "citations": ["<cluster html>", ...],
 *     "bibliography": { "ids": [["a"], ["b"]], "entries": ["<entry html>", ...] } | null,
 *     "warnings": ["..."]
 *   }
 *
 * On error: {"error": "..."} on stdout, exit code 1.
 */

const fs = require('fs');
const util = require('util');

function writeResult(payload) {
  process.stdout.write(JSON.stringify(payload) + '\n');
}

function fail(message) {
  writeResult({ error: String(message) });
  process.exit(1);
}

function readText(filePath, label) {
  try {
    return fs.readFileSync(filePath, 'utf8');
  } catch (err) {
    throw new Error(`cannot read ${label} at ${filePath}: ${err.message}`);
  }
}

/** Copy only the citation-item fields the tool contract supports. */
function toCitationItem(raw) {
  if (!raw || typeof raw !== 'object') {
    throw new Error(`citation item must be an object, got: ${util.inspect(raw)}`);
  }
  if (raw.id === undefined || raw.id === null) {
    throw new Error(`citation item is missing "id": ${util.inspect(raw)}`);
  }
  const item = { id: String(raw.id) };
  if (raw.locator !== undefined && raw.locator !== null) {
    item.locator = String(raw.locator);
  }
  if (raw.label !== undefined && raw.label !== null) {
    item.label = String(raw.label);
  }
  if (raw.prefix !== undefined && raw.prefix !== null) {
    item.prefix = String(raw.prefix);
  }
  // suppress-author is a boolean flag; only forward it when it is set.
  if (raw['suppress-author'] === true || raw['suppress-author'] === 'true') {
    item['suppress-author'] = true;
  }
  return item;
}

function clusterItems(cluster) {
  if (Array.isArray(cluster)) return cluster;
  if (cluster && typeof cluster === 'object') {
    return Array.isArray(cluster.items) ? cluster.items : [];
  }
  return [];
}

function main() {
  const jobPath = process.argv[2];
  if (!jobPath) {
    fail('usage: node runner.cjs <job.json>');
  }

  let job;
  try {
    job = JSON.parse(readText(jobPath, 'job'));
  } catch (err) {
    fail(err.message);
  }

  // citeproc-js occasionally logs to the console; never let that reach stdout.
  const warnings = [];
  const captureConsole = (...args) => {
    warnings.push(util.format(...args));
  };
  console.log = captureConsole;
  console.info = captureConsole;
  console.warn = captureConsole;
  console.error = captureConsole;

  try {
    if (!job || typeof job !== 'object') {
      throw new Error(`job must be a JSON object: ${jobPath}`);
    }
    if (!job.stylePath) throw new Error('job is missing "stylePath"');
    if (!job.localePath) throw new Error('job is missing "localePath"');

    const styleXml = readText(job.stylePath, 'CSL style');
    const localeXml = readText(job.localePath, 'CSL locale');
    const locale = job.locale || 'en-US';

    const items = Array.isArray(job.items) ? job.items : [];
    const itemsById = new Map();
    for (const item of items) {
      if (!item || item.id === undefined || item.id === null) {
        throw new Error(`item without an "id": ${util.inspect(item)}`);
      }
      itemsById.set(String(item.id), item);
    }

    const sys = {
      retrieveLocale(lang) {
        // Single-locale tool: whatever was requested, serve the bundled locale.
        return localeXml;
      },
      retrieveItem(id) {
        const item = itemsById.get(String(id));
        if (!item) throw new Error(`unknown item id: ${id}`);
        return item;
      },
      retrieveStyleModule(styleId, moduleName) {
        throw new Error(
          `style modules are not supported by this runner ` +
            `(requested ${JSON.stringify(moduleName)} for ${JSON.stringify(styleId)})`
        );
      },
    };

    const CSL = require('citeproc');
    const engine = new CSL.Engine(sys, styleXml, locale);

    // Explicit HTML output so results are comparable to the Python renderer.
    if (typeof engine.setOutputFormat === 'function') {
      engine.setOutputFormat('html');
    }

    const citationSpecs = Array.isArray(job.citations) ? job.citations : [];
    const clusters = citationSpecs.map((cluster, index) => {
      const raw = clusterItems(cluster);
      if (!raw.length) {
        throw new Error(`citation cluster ${index} has no items`);
      }
      return raw.map(toCitationItem);
    });

    // Register only the cited items, in first-appearance order: citeproc-js
    // puts every registered item in the bibliography, while md-to-word emits
    // only cited works. Registering them up front still lets disambiguation
    // ("2020a"/"2020b") see the whole document.
    const registeredIds = [];
    const seen = new Set();
    for (const cluster of clusters) {
      for (const item of cluster) {
        if (!seen.has(item.id)) {
          seen.add(item.id);
          registeredIds.push(item.id);
        }
      }
    }
    // No citations: fall back to all items so the bibliography still renders.
    engine.updateItems(registeredIds.length ? registeredIds : [...itemsById.keys()]);

    const citations = clusters.map((cluster) => {
      const rendered = engine.makeCitationCluster(cluster);
      // makeCitationCluster returns an array of string fragments.
      return Array.isArray(rendered) ? rendered.join('') : String(rendered);
    });

    let bibliography = null;
    const bib = engine.makeBibliography();
    if (bib && Array.isArray(bib) && Array.isArray(bib[1])) {
      const meta = bib[0] || {};
      const ids = Array.isArray(meta.entry_ids) ? meta.entry_ids : [];
      bibliography = { ids, entries: bib[1] };
      if (Array.isArray(meta.bibliography_errors) && meta.bibliography_errors.length) {
        for (const err of meta.bibliography_errors) {
          warnings.push(typeof err === 'string' ? err : util.inspect(err));
        }
      }
    }

    writeResult({ citations, bibliography, warnings });
  } catch (err) {
    const message = err && err.stack ? err.stack : String(err);
    fail(message);
  }
}

main();
