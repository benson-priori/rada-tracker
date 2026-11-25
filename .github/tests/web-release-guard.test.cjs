const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { test } = require('node:test');

const workflow = readWorkflow();
const guard = workflow.split('\n  web-release-guard:\n')[1].split('\n  frontend-monitor:\n')[0];
const frontend = workflow.split('\n  frontend:\n')[1].split('\n  test:\n')[0];
const scripts = [...guard.matchAll(/ {10}script: \|\n((?: {12}.*\n|\n)*)/g)].map(match => match[1].replace(/^ {12}/gm, ''));
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
const [gate, publish] = scripts.map(script => new AsyncFunction('github', 'context', 'core', 'process', 'require', script));
const jobs = [...workflow.split('\njobs:\n')[1].matchAll(/^  ([a-z-]+):$/gm)].map(match => match[1]);
const needs = guard.match(/needs: \[([^\]]+)\]/)[1].split(',').map(name => name.trim());
const releaseRefs = "github.event_name == 'push' && (github.ref == 'refs/heads/main' || startsWith(github.ref, 'refs/tags/release-'))";
const sha = '1'.repeat(40);
const tag = `web-${sha}`;
const tarball = `rada-web-${sha}.tar.gz`;

function readWorkflow() {
  return fs.readFileSync(path.join(__dirname, '../workflows/ci.yml'), 'utf8');
}

function webRelease({ built = sha, tamper = false, withSum = true } = {}) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'rada-web-release-'));
  const tree = path.join(root, 'tree');
  const dir = path.join(root, 'web');
  fs.mkdirSync(tree);
  fs.mkdirSync(dir);
  fs.writeFileSync(path.join(tree, 'MANIFEST'), `release=${built}\nnode=24.22.1\n`);
  execFileSync('tar', ['-czf', path.join('..', 'web', tarball), 'MANIFEST'], { cwd: tree });
  const bytes = fs.readFileSync(path.join(dir, tarball));
  const digest = crypto.createHash('sha256').update(bytes).digest('hex');
  if (withSum) fs.writeFileSync(path.join(dir, `${tarball}.sha256`), `${digest}  ${tarball}\n`);
  if (tamper) fs.appendFileSync(path.join(dir, tarball), 'x');
  return dir;
}

function fixture({ releases = [], cacheError } = {}) {
  const calls = { created: [], uploaded: [], deletedReleases: [], deletedRefs: [], deletedCaches: [] };
  const failures = [];
  const warnings = [];
  const github = {
    paginate: async (method, params) => method(params),
    rest: {
      repos: {
        listReleases: async () => releases,
        deleteRelease: async ({ release_id }) => calls.deletedReleases.push(release_id),
        createRelease: async params => {
          calls.created.push(params);
          return { data: { id: 99 } };
        },
        uploadReleaseAsset: async ({ release_id, name, data }) => calls.uploaded.push({ release_id, name, size: data.length }),
      },
      git: { deleteRef: async ({ ref }) => calls.deletedRefs.push(ref) },
      actions: {
        deleteActionsCacheByKey: async ({ key }) => {
          if (cacheError) throw new Error(cacheError);
          calls.deletedCaches.push(key);
        },
      },
    },
  };
  const core = {
    notice() {},
    warning: message => warnings.push(message),
    setFailed: message => failures.push(message),
  };
  const context = { sha, runId: 42, repo: { owner: 'priori-tech', repo: 'rada' } };
  return {
    calls,
    failures,
    warnings,
    gate: results => gate(github, context, core, { env: { CI_RESULTS: JSON.stringify(results) } }, require),
    publish: dir => publish(github, context, core, { env: { WEB_DIR: dir, RUN_ATTEMPT: '2' } }, require),
  };
}

const green = () => Object.fromEntries(needs.map(name => [name, { result: 'success' }]));
const release = (id, name, created, prerelease = true) => ({ id, tag_name: name, created_at: created, prerelease });

test('the guard waits on every job that is not itself a gate', () => {
  const gates = ['frontend-monitor', 'web-release-guard'];
  assert.deepEqual(needs.toSorted(), jobs.filter(name => !gates.includes(name)).toSorted());
});

test('the guard runs on failed and cancelled runs, for main and release tags only', () => {
  assert.ok(guard.includes(`if: always() && ${releaseRefs}\n`));
  const save = frontend.match(/Hand the web release[^\n]*\n\s+if: ([^\n]+)/)[1];
  assert.equal(save, releaseRefs);
});

test('the frontend job keeps the web release in the cache, never in artifact storage', () => {
  assert.doesNotMatch(workflow, /upload-artifact@/);
  const saved = frontend.match(/actions\/cache\/save@[a-f0-9]{40}\n\s+with:\n\s+path: ([^\n]+)\n\s+key: ([^\n]+)/);
  const restored = guard.match(/actions\/cache\/restore@[a-f0-9]{40}\n\s+with:\n\s+path: ([^\n]+)\n\s+key: ([^\n]+)\n\s+fail-on-cache-miss: true/);
  assert.ok(saved && restored);
  assert.deepEqual(saved.slice(1), restored.slice(1));
  assert.equal(saved[2], 'rada-web-${{ github.sha }}-${{ github.run_id }}');
});

test('the guard runs only pinned actions and inline scripts, with the two permissions it needs', () => {
  assert.match(guard, /permissions:\n      actions: write\n      contents: write\n    steps:/);
  for (const [, action] of guard.matchAll(/uses: ([^\n]+)/g)) assert.match(action, /^actions\/[a-z/-]+@[a-f0-9]{40}$/);
  assert.doesNotMatch(guard, /actions\/checkout|\brun:/);
  assert.equal(scripts.length, 2);
  for (const script of scripts) assert.doesNotMatch(script, /\$\{\{/);
});

test('an all-green run passes the gate', async () => {
  const state = fixture();
  await state.gate(green());
  assert.deepEqual(state.failures, []);
});

for (const result of ['failure', 'cancelled', 'skipped']) {
  for (const name of needs) {
    test(`a ${result} ${name} job stops the guard before anything is published`, async () => {
      const state = fixture();
      await state.gate({ ...green(), [name]: { result } });
      assert.equal(state.failures.length, 1);
      assert.match(state.failures[0], new RegExp(`${name}.*no web release was published`));
    });
  }
}

test('publishes web-<sha> as a prerelease, replaces a rerun, keeps the two newest and drops the cache', async () => {
  const state = fixture({
    releases: [
      release(1, 'web-old', '2026-11-01T00:00:00Z'),
      release(2, 'web-newer', '2026-11-20T00:00:00Z'),
      release(3, tag, '2026-11-24T00:00:00Z'),
      release(4, 'v1.0.0', '2026-10-01T00:00:00Z', false),
      release(5, 'web-not-ours', '2026-10-01T00:00:00Z', false),
    ],
  });
  await state.publish(webRelease());
  assert.deepEqual(state.failures, []);
  assert.deepEqual(state.calls.created, [{
    owner: 'priori-tech', repo: 'rada', tag_name: tag, target_commitish: sha, name: tag, prerelease: true,
    make_latest: 'false', body: `Web release for ${sha}, built and checked by run 42 attempt 2.`,
  }]);
  assert.deepEqual(state.calls.uploaded.map(asset => asset.name), [tarball, `${tarball}.sha256`]);
  assert.ok(state.calls.uploaded.every(asset => asset.release_id === 99 && asset.size > 0));
  assert.deepEqual(state.calls.deletedReleases, [3, 1]);
  assert.deepEqual(state.calls.deletedRefs, [`tags/${tag}`, 'tags/web-old']);
  assert.deepEqual(state.calls.deletedCaches, [`rada-web-${sha}-42`]);
});

for (const [label, options, reason] of [
  ['a tarball that fails its .sha256', { tamper: true }, /fails its \.sha256/],
  ['a tarball built from another commit', { built: '2'.repeat(40) }, /MANIFEST names 2{40}, not 1{40}/],
  ['a cache without the .sha256', { withSum: false }, /lacks .*\.sha256/],
]) {
  test(`${label} is refused before any release changes`, async () => {
    const state = fixture({ releases: [release(3, tag, '2026-11-24T00:00:00Z')] });
    await state.publish(webRelease(options));
    assert.equal(state.failures.length, 1);
    assert.match(state.failures[0], reason);
    assert.deepEqual(state.calls.created, []);
    assert.deepEqual(state.calls.deletedReleases, []);
  });
}

test('a cache that cannot be deleted warns but keeps the release', async () => {
  const state = fixture({ cacheError: 'Resource not accessible' });
  await state.publish(webRelease());
  assert.deepEqual(state.failures, []);
  assert.equal(state.calls.created.length, 1);
  assert.match(state.warnings[0], /Published web-1{40}, but its cache stays/);
});
