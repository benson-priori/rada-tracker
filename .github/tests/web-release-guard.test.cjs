const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');

const workflow = readFileSync(path.join(__dirname, '../workflows/ci.yml'), 'utf8');
const guard = workflow.split('\n  web-release-guard:\n')[1].split('\n  frontend-monitor:\n')[0];
const script = guard.match(/          script: \|\n([\s\S]*)$/)[1].replace(/^ {12}/gm, '');
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
const execute = new AsyncFunction('github', 'context', 'core', 'process', script);
const jobs = [...workflow.split('\njobs:\n')[1].matchAll(/^  ([a-z-]+):$/gm)].map(match => match[1]);
const needs = guard.match(/needs: \[([^\]]+)\]/)[1].split(',').map(name => name.trim());
const sha = '1'.repeat(40);

function fixture(results, artifacts = [{ id: 7 }]) {
  const deleted = [];
  const failures = [];
  const listed = [];
  const github = {
    paginate: async (method, params) => method(params),
    rest: {
      actions: {
        listWorkflowRunArtifacts: params => {
          listed.push(params);
          return artifacts;
        },
        deleteArtifact: async ({ artifact_id }) => deleted.push(artifact_id),
      },
    },
  };
  const core = { notice() {}, setFailed: message => failures.push(message) };
  const context = { sha, runId: 42, repo: { owner: 'priori-tech', repo: 'rada' } };
  return {
    deleted,
    failures,
    listed,
    run: () => execute(github, context, core, { env: { CI_RESULTS: JSON.stringify(results) } }),
  };
}

const green = () => Object.fromEntries(needs.map(name => [name, { result: 'success' }]));

test('the guard waits on every job that is not itself a gate', () => {
  const gates = ['frontend-monitor', 'web-release-guard'];
  assert.deepEqual(needs.toSorted(), jobs.filter(name => !gates.includes(name)).toSorted());
});

test('the guard runs on failed and cancelled runs, for main and release tags only', () => {
  assert.match(
    guard,
    /if: always\(\) && github.event_name == 'push' && \(github.ref == 'refs\/heads\/main' \|\| startsWith\(github.ref, 'refs\/tags\/release-'\)\)/,
  );
  const upload = workflow.match(/Upload the web release[^\n]*\n\s+if: ([^\n]+)/)[1];
  assert.equal(upload, "github.event_name == 'push' && (github.ref == 'refs/heads/main' || startsWith(github.ref, 'refs/tags/release-'))");
});

test('the guard runs only a pinned inline script with the one permission it needs', () => {
  assert.match(guard, /permissions:\n      actions: write\n    steps:/);
  assert.match(guard, /uses: actions\/github-script@[a-f0-9]{40}\n/);
  assert.doesNotMatch(guard, /actions\/checkout|\brun:/);
  assert.doesNotMatch(script, /\$\{\{/);
});

test('an all-green run keeps the artefact', async () => {
  const state = fixture(green());
  await state.run();
  assert.deepEqual(state.deleted, []);
  assert.deepEqual(state.failures, []);
});

for (const result of ['failure', 'cancelled', 'skipped']) {
  for (const name of needs) {
    test(`a ${result} ${name} job deletes this run's rada-web artefact`, async () => {
      const state = fixture({ ...green(), [name]: { result } }, [{ id: 7 }, { id: 8 }]);
      await state.run();
      assert.deepEqual(state.deleted, [7, 8]);
      assert.deepEqual(state.listed, [{ owner: 'priori-tech', repo: 'rada', run_id: 42, name: `rada-web-${sha}`, per_page: 100 }]);
      assert.equal(state.failures.length, 1);
      assert.match(state.failures[0], new RegExp(name));
    });
  }
}
