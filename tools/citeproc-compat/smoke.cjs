#!/usr/bin/env node
'use strict';

/**
 * Dev smoke test for runner.cjs.
 *
 * Renders a tiny APA 7th case: two books by the same author in the same year.
 * citation clusters must disambiguate to "(Smith, 2020a)" and "(Smith, 2020b)"
 * and the bibliography must contain both entries.
 *
 *   node smoke.cjs
 */

const { spawnSync } = require('child_process');
const fs = require('fs');
const path = require('path');

const HERE = __dirname;
const REPO_ROOT = path.resolve(HERE, '..', '..');
const STYLE = path.join(REPO_ROOT, 'src', 'md_to_word', 'resources', 'csl', 'apa.csl');
const LOCALE = path.join(REPO_ROOT, 'src', 'md_to_word', 'csl', 'data', 'locales', 'locales-en-US.xml');
const JOB_OUT = path.join(HERE, 'smoke-job.json');
const RESULT_OUT = path.join(HERE, 'smoke-out.json');

const author = [{ family: 'Smith', given: 'John' }];

const job = {
  stylePath: STYLE,
  localePath: LOCALE,
  locale: 'en-US',
  items: [
    {
      id: 'smith-2020a',
      type: 'book',
      title: 'The First Book',
      author,
      issued: { 'date-parts': [[2020]] },
      publisher: 'Acme Press',
      'publisher-place': 'New York',
    },
    {
      id: 'smith-2020b',
      type: 'book',
      title: 'The Second Book',
      author,
      issued: { 'date-parts': [[2020]] },
      publisher: 'Acme Press',
      'publisher-place': 'New York',
    },
  ],
  citations: [
    { items: [{ id: 'smith-2020a' }] },
    { items: [{ id: 'smith-2020b' }] },
    { items: [{ id: 'smith-2020a', locator: '3', label: 'page', prefix: 'see' }] },
  ],
};

function check(condition, message, failures) {
  if (!condition) failures.push(message);
}

function main() {
  for (const [label, file] of [['style', STYLE], ['locale', LOCALE]]) {
    if (!fs.existsSync(file)) {
      console.error(`FAIL: ${label} not found at ${file}`);
      process.exit(1);
    }
  }

  fs.writeFileSync(JOB_OUT, JSON.stringify(job, null, 2) + '\n');

  const run = spawnSync(process.execPath, [path.join(HERE, 'runner.cjs'), JOB_OUT], {
    encoding: 'utf8',
    maxBuffer: 32 * 1024 * 1024,
  });

  if (run.error) {
    console.error(`FAIL: could not spawn runner: ${run.error.message}`);
    process.exit(1);
  }
  if (run.status !== 0) {
    console.error(`FAIL: runner exited with ${run.status}`);
    console.error(`stdout: ${run.stdout}`);
    console.error(`stderr: ${run.stderr}`);
    process.exit(1);
  }

  let result;
  try {
    result = JSON.parse(run.stdout);
  } catch (err) {
    console.error(`FAIL: runner stdout is not valid JSON: ${err.message}`);
    console.error(`stdout: ${run.stdout}`);
    process.exit(1);
  }

  fs.writeFileSync(RESULT_OUT, JSON.stringify(result, null, 2) + '\n');

  const failures = [];
  check(!result.error, `runner reported an error: ${result.error}`, failures);
  check(Array.isArray(result.citations) && result.citations.length === 3, 'expected 3 citation clusters', failures);

  const [c0 = '', c1 = ''] = result.citations || [];
  check(c0.includes('(Smith, 2020a)'), `cluster 0 should contain "(Smith, 2020a)", got: ${c0}`, failures);
  check(c1.includes('(Smith, 2020b)'), `cluster 1 should contain "(Smith, 2020b)", got: ${c1}`, failures);

  const bib = result.bibliography;
  check(bib && Array.isArray(bib.entries), 'bibliography is missing entries', failures);
  if (bib && Array.isArray(bib.entries)) {
    check(bib.entries.length === 2, `expected 2 bibliography entries, got ${bib.entries.length}`, failures);
    check(
      JSON.stringify(bib.ids) === JSON.stringify([['smith-2020a'], ['smith-2020b']]),
      `unexpected bibliography ids: ${JSON.stringify(bib.ids)}`,
      failures
    );
  }

  console.log('--- citations ---');
  for (const [i, citation] of (result.citations || []).entries()) {
    console.log(`[${i}] ${citation}`);
  }
  console.log('--- bibliography ---');
  console.log(JSON.stringify(result.bibliography && result.bibliography.ids));
  for (const entry of (result.bibliography && result.bibliography.entries) || []) {
    console.log(entry);
  }
  console.log(`--- warnings (${(result.warnings || []).length}) ---`);
  for (const warning of result.warnings || []) console.log(warning);
  console.log(`result written to ${RESULT_OUT}`);

  if (failures.length) {
    console.error('FAIL');
    for (const failure of failures) console.error(`  - ${failure}`);
    process.exit(1);
  }
  console.log('PASS: APA disambiguation "(Smith, 2020a)" / "(Smith, 2020b)" verified');
}

main();
