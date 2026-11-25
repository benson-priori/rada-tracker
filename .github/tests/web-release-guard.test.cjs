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
const tag = 'web-builds';
const tarball = `rada-web-${sha}.tar.gz`;
const label = 'run 42 attempt 2';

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

const status = (code, message) => Object.assign(new Error(message), { status: code });

function fixture({ existing, assets = [], cacheError, raced, payload = { repository: { default_branch: 'main' } } } = {}) {
  const calls = { created: [], uploaded: [], deletedAssets: [], deletedReleases: [], deletedRefs: [], deletedCaches: [] };
  const failures = [];
  const warnings = [];
  let current = existing;
  const github = {
    paginate: async (method, params) => method(params),
    rest: {
      repos: {
        getReleaseByTag: async params => {
          if (current && params.tag === current.tag_name) return { data: current };
          throw status(404, 'Not Found');
        },
        createRelease: async params => {
          calls.created.push(params);
          if (raced !== undefined) {
            current = raced;
            throw status(422, 'Validation Failed');
          }
          current = { id: 99, tag_name: params.tag_name };
          return { data: current };
        },
        listReleaseAssets: async ({ release_id }) => (release_id === current?.id ? assets : []),
        deleteReleaseAsset: async ({ asset_id }) => calls.deletedAssets.push(asset_id),
        uploadReleaseAsset: async ({ release_id, name, label, data }) =>
          calls.uploaded.push({ release_id, name, label, size: data.length }),
        deleteRelease: async ({ release_id }) => calls.deletedReleases.push(release_id),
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
  const context = { sha, runId: 42, repo: { owner: 'priori-tech', repo: 'rada' }, payload };
  return {
    calls,
    failures,
    warnings,
    gate: results => gate(github, context, core, { env: { CI_RESULTS: JSON.stringify(results) } }, require),
    publish: dir => publish(github, context, core, { env: { WEB_DIR: dir, RUN_ATTEMPT: '2' } }, require),
  };
}

const green = () => Object.fromEntries(needs.map(name => [name, { result: 'success' }]));
const asset = (id, commit, created, sum = false) => ({
  id, name: `rada-web-${commit}.tar.gz${sum ? '.sha256' : ''}`, created_at: created,
});
const unchanged = state => {
  assert.deepEqual(state.calls.created, []);
  assert.deepEqual(state.calls.uploaded, []);
  assert.deepEqual(state.calls.deletedAssets, []);
};

test('the guard waits on every job that is not itself a gate', () => {
  const gates = ['frontend-monitor', 'web-release-guard'];
  assert.deepEqual(needs.toSorted(), jobs.filter(name => !gates.includes(name)).toSorted());
});

test('the guard runs on failed and cancelled runs, for main and release tags only', () => {
  assert.ok(guard.includes(`if: always() && ${releaseRefs}\n`));
  const save = frontend.match(/Hand the web release[^\n]*\n\s+if: ([^\n]+)/)[1];
  assert.equal(save, releaseRefs);
});

test('two runs of one commit publish one after the other, never at once', () => {
  assert.match(guard, /concurrency:\n      group: web-release-\$\{\{ github\.sha \}\}\n      cancel-in-progress: false\n/);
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

test('deploy.sh and fetch-web-artefact.sh read the prerelease the guard publishes to', () => {
  const published = guard.match(/const tag = '([^']+)';/)[1];
  assert.equal(published, tag);
  for (const script of ['deploy.sh', 'fetch-web-artefact.sh']) {
    const text = fs.readFileSync(path.join(__dirname, '../../deploy', script), 'utf8');
    const read = new Set([...text.matchAll(/\/releases\/tags\/([^"'\s]+)/g)].map(match => match[1]));
    assert.deepEqual([...read], [published], script);
  }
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

test('the first build creates web-builds on the default branch, never on the commit, and labels both files', async () => {
  const state = fixture();
  await state.publish(webRelease());
  assert.deepEqual(state.failures, []);
  assert.equal(state.calls.created.length, 1);
  const [created] = state.calls.created;
  assert.deepEqual(
    { tag_name: created.tag_name, target_commitish: created.target_commitish, prerelease: created.prerelease, make_latest: created.make_latest },
    { tag_name: tag, target_commitish: 'main', prerelease: true, make_latest: 'false' },
  );
  assert.deepEqual(state.calls.uploaded.map(({ name, label }) => [name, label]), [[tarball, label], [`${tarball}.sha256`, label]]);
  assert.ok(state.calls.uploaded.every(upload => upload.release_id === 99 && upload.size > 0));
  assert.deepEqual(state.calls.deletedCaches, [`rada-web-${sha}-42`]);
});

test('later builds go into web-builds: a rerun replaces its files, the two newest commits stay, nothing else is touched', async () => {
  const older = '2'.repeat(40);
  const oldest = '3'.repeat(40);
  const halfGone = '4'.repeat(40);
  const state = fixture({
    existing: { id: 7, tag_name: tag },
    assets: [
      asset(1, sha, '2026-11-24T00:00:00Z'),
      asset(2, sha, '2026-11-24T00:00:01Z', true),
      asset(3, older, '2026-11-20T00:00:00Z'),
      asset(4, older, '2026-11-20T00:00:01Z', true),
      asset(5, oldest, '2026-11-10T00:00:00Z'),
      asset(6, oldest, '2026-11-10T00:00:01Z', true),
      asset(9, halfGone, '2026-11-01T00:00:00Z'),
      { id: 10, name: 'notes.txt', created_at: '2026-11-25T00:00:00Z' },
    ],
  });
  await state.publish(webRelease());
  assert.deepEqual(state.failures, []);
  assert.deepEqual(state.calls.created, []);
  assert.deepEqual(state.calls.uploaded.map(({ release_id, name, label }) => [release_id, name, label]), [
    [7, tarball, label], [7, `${tarball}.sha256`, label],
  ]);
  assert.deepEqual(state.calls.deletedAssets, [1, 2, 5, 6, 9]);
  assert.deepEqual(state.calls.deletedReleases, []);
  assert.deepEqual(state.calls.deletedRefs, []);
});

test('a run that loses the race to create web-builds uploads into the one that won', async () => {
  const state = fixture({ raced: { id: 5, tag_name: tag } });
  await state.publish(webRelease());
  assert.deepEqual(state.failures, []);
  assert.equal(state.calls.created.length, 1);
  assert.ok(state.calls.uploaded.length === 2 && state.calls.uploaded.every(upload => upload.release_id === 5));
});

test('a refused create with no web-builds behind it fails the step', async () => {
  const state = fixture({ raced: null });
  await assert.rejects(state.publish(webRelease()), /Validation Failed/);
  assert.deepEqual(state.calls.uploaded, []);
});

test('an event without the default branch publishes nothing', async () => {
  const state = fixture({ payload: {} });
  await state.publish(webRelease());
  assert.equal(state.failures.length, 1);
  assert.match(state.failures[0], /no default branch/);
  unchanged(state);
});

for (const [name, options, reason] of [
  ['a tarball that fails its .sha256', { tamper: true }, /fails its \.sha256/],
  ['a tarball built from another commit', { built: '2'.repeat(40) }, /MANIFEST names 2{40}, not 1{40}/],
  ['a cache without the .sha256', { withSum: false }, /lacks .*\.sha256/],
]) {
  test(`${name} is refused before web-builds changes`, async () => {
    const state = fixture({ existing: { id: 7, tag_name: tag }, assets: [asset(1, sha, '2026-11-24T00:00:00Z')] });
    await state.publish(webRelease(options));
    assert.equal(state.failures.length, 1);
    assert.match(state.failures[0], reason);
    unchanged(state);
  });
}

test('a cache that cannot be deleted warns but keeps the build', async () => {
  const state = fixture({ cacheError: 'Resource not accessible' });
  await state.publish(webRelease());
  assert.deepEqual(state.failures, []);
  assert.equal(state.calls.uploaded.length, 2);
  assert.match(state.warnings[0], /Published rada-web-1{40}\.tar\.gz to web-builds, but its cache stays/);
});
