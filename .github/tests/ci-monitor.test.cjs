const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');

const workflow = readFileSync(path.join(__dirname, '../workflows/ci.yml'), 'utf8');
const monitor = workflow.split('\n  frontend-monitor:\n')[1];
const script = monitor.match(/          script: \|\n([\s\S]*)$/)[1].replace(/^ {12}/gm, '');
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
const execute = new AsyncFunction('github', 'context', 'core', 'process', script);
const required = monitor.match(/needs: \[([^\]]+)\]/)[1].split(',').map(name => name.trim());
const testedSha = '1'.repeat(40);
const newerSha = '2'.repeat(40);
const mainSha = '3'.repeat(40);

function fixture(options = {}) {
  const mutations = [];
  const failures = [];
  const notices = [];
  const links = [];
  const refs = [];
  let headReads = 0;
  let developExists = !options.missingDevelop;
  const statusError = status => Object.assign(new Error(`HTTP ${status}`), { status });
  const pull = { html_url: 'https://github.com/Benson-Kim/rada-tracker/pull/1' };
  const github = {
    rest: {
      git: {
        async getRef({ ref }) {
          refs.push(ref);
          if (options.readError) throw statusError(options.readError);
          if (ref === 'heads/feat/frontend') {
            headReads += 1;
            const stale = options.stale || (options.changedDuringRun && headReads > 1);
            return { data: { object: { sha: stale ? newerSha : testedSha } } };
          }
          if (ref === 'heads/develop' && !developExists) throw statusError(404);
          return { data: { object: { sha: ref === 'heads/main' ? mainSha : newerSha } } };
        },
        async createRef(request) {
          mutations.push({ type: 'branch', request });
          if (options.createError) throw statusError(options.createError);
          developExists = true;
          if (options.branchRace) throw statusError(422);
        },
      },
      pulls: {
        async list(request) {
          assert.equal(request.base, 'develop');
          assert.equal(request.head, 'Benson-Kim:feat/frontend');
          assert.equal(request.state, 'open');
          return { data: options.existingPull ? [pull] : [] };
        },
        async create(request) {
          mutations.push({ type: 'pull', request });
          if (options.pullError) throw statusError(options.pullError);
          return { data: pull };
        },
      },
    },
  };
  const summary = {
    addHeading() { return this; },
    addList() { return this; },
    addLink(label, url) { links.push({ label, url }); return this; },
    async write() {},
  };
  const context = {
    repo: { owner: 'Benson-Kim', repo: 'rada-tracker' },
    eventName: 'push',
    ref: 'refs/heads/feat/frontend',
    sha: testedSha,
    serverUrl: 'https://github.com',
    runId: 123,
    ...options.context,
  };
  const results = Object.fromEntries(required.map(name => [name, { result: 'success' }]));
  Object.assign(results, options.results);
  const core = {
    setFailed(message) { failures.push(message); },
    notice(message) { notices.push(message); },
    summary,
  };
  return {
    mutations, failures, notices, links, refs,
    run: () => execute(github, context, core, { env: { CI_RESULTS: JSON.stringify(results) } }),
  };
}

test('every CI job is required by the monitor', () => {
  const jobs = [...workflow.split('\njobs:\n')[1].matchAll(/^  ([a-z-]+):$/gm)].map(match => match[1]);
  const gates = ['frontend-monitor', 'web-release-guard'];
  assert.deepEqual(required.toSorted(), jobs.filter(name => !gates.includes(name)).toSorted());
});

for (const name of required) {
  test(`a failing ${name} job blocks all GitHub mutations`, async () => {
    const state = fixture({ results: { [name]: { result: 'failure' } } });
    await state.run();
    assert.equal(state.failures.length, 1);
    assert.match(state.failures[0], new RegExp(name));
    assert.deepEqual(state.mutations, []);
    assert.deepEqual(state.refs, []);
  });
}

for (const result of ['cancelled', 'skipped', undefined]) {
  test(`an incomplete job (${String(result)}) cannot promote`, async () => {
    const state = fixture({ results: { frontend: { result } } });
    await state.run();
    assert.equal(state.failures.length, 1);
    assert.deepEqual(state.mutations, []);
  });
}

test('green CI preserves an existing develop and opens the requested PR', async () => {
  const state = fixture();
  await state.run();
  assert.deepEqual(state.mutations.map(call => call.type), ['pull']);
  assert.equal(state.mutations[0].request.head, 'feat/frontend');
  assert.equal(state.mutations[0].request.base, 'develop');
  assert.ok(state.mutations[0].request.body.includes(testedSha));
  assert.equal(state.links.length, 1);
  assert.deepEqual(state.failures, []);
});

test('missing develop is created from the current main commit', async () => {
  const state = fixture({ missingDevelop: true });
  await state.run();
  assert.deepEqual(state.mutations.map(call => call.type), ['branch', 'pull']);
  assert.equal(state.mutations[0].request.sha, mainSha);
  assert.equal(state.mutations[0].request.ref, 'refs/heads/develop');
});

test('a concurrently created develop is preserved', async () => {
  const state = fixture({ missingDevelop: true, branchRace: true });
  await state.run();
  assert.equal(state.mutations.at(-1).type, 'pull');
});

test('an existing PR is reused without duplicates', async () => {
  const state = fixture({ existingPull: true });
  await state.run();
  assert.deepEqual(state.mutations, []);
  assert.equal(state.links.length, 1);
});

for (const options of [{ stale: true }, { changedDuringRun: true }]) {
  test(`a newer untested commit blocks the PR (${JSON.stringify(options)})`, async () => {
    const state = fixture(options);
    await state.run();
    assert.deepEqual(state.mutations, []);
    assert.equal(state.notices.length, 1);
  });
}

test('PR events cannot acquire promotion behavior', async () => {
  const state = fixture({ context: { eventName: 'pull_request' } });
  await assert.rejects(state.run(), /restricted to pushes/);
  assert.deepEqual(state.mutations, []);
});

for (const options of [{ readError: 403 }, { missingDevelop: true, createError: 403 }, { pullError: 403 }]) {
  test(`GitHub permission errors fail visibly (${JSON.stringify(options)})`, async () => {
    await assert.rejects(fixture(options).run(), /HTTP 403/);
  });
}

test('the privileged job executes only a pinned inline GitHub API script', () => {
  assert.match(monitor, /if: always\(\) && github.event_name == 'push' && github.ref == 'refs\/heads\/feat\/frontend'/);
  assert.match(monitor, /contents: write\n      pull-requests: write/);
  assert.match(monitor, /uses: actions\/github-script@[a-f0-9]{40}\n/);
  assert.doesNotMatch(monitor, /actions\/checkout|\brun:|pulls\.merge|git\.updateRef/);
  assert.doesNotMatch(script, /\$\{\{/);
});
