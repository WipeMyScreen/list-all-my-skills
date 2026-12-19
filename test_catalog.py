"""Small behavior checks for the discovery → scan → render workflow."""
import contextlib
import io
import os
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import build_catalog as catalog


class CatalogWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='list-all-my-skills-check-')
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.project = self.base / 'project'
        self.project.mkdir()
        self.output = self.base / 'handbook.html'

    def skill(self, root, folder, name=None):
        path = root / folder
        path.mkdir(parents=True)
        (path / 'SKILL.md').write_text(
            f'---\nname: {name or folder}\ndescription: >-\n  整理本地资料，\n  生成可查阅的文件。\nmetadata:\n  version: "1.2.0"\n---\n# 技能\n', encoding='utf-8')
        return path

    def scan(self, *roots):
        return catalog.scan([str(root) for root in roots], self.project, self.output)

    def curate(self, data):
        for row in data['skills']:
            row.update(title='资料整理', summary='整理资料并生成文件。', when='需要整理本地资料时。',
                       example=f"用 {row['name']} 整理这份资料。", category='files', curated=True, needsReview=False)
        return data

    def test_discovery_only_existing_dirs_and_previous_custom_scope(self):
        home = self.base / 'home'
        (home / '.agents' / 'skills').mkdir(parents=True)
        (self.project / '.github' / 'skills').mkdir(parents=True)
        custom = self.base / 'custom'
        custom.mkdir()
        catalog.write_json(catalog.sidecar(self.output), {'schemaVersion': 1, 'meta': {
            'roots': [{'path': str(custom), 'aliases': [str(custom)]}]}, 'skills': []})
        with patch.object(catalog.Path, 'home', return_value=home), patch.dict(os.environ, {'CODEX_HOME': str(home / 'codex')}):
            result = catalog.discover(self.project, self.output)
        self.assertEqual(len(result['directories']), 3)
        self.assertEqual([catalog.path_key(d['path']) for d in result['directories'] if d['previous']], [catalog.path_key(custom)])
        self.assertFalse(self.output.exists())

    def test_independent_same_names_and_root_dedup(self):
        one, two = self.base / 'one', self.base / 'two'
        self.skill(one, 'first', name='same')
        self.skill(two, 'second', name='same')
        data = self.scan(one, one, two)
        self.assertEqual(len(data['skills']), 2)
        self.assertNotEqual(data['skills'][0]['id'], data['skills'][1]['id'])
        self.assertEqual(len(data['meta']['roots']), 2)
        self.assertTrue(all(r['version'] == '1.2.0' for r in data['skills']))
        self.assertIn('生成可查阅', data['skills'][0]['rawDescription'])

    def test_default_output_is_first_scan_directory_and_reuses_its_data(self):
        one, two = self.base / 'one', self.base / 'two'
        self.skill(one, 'first')
        self.skill(two, 'second')
        data = catalog.scan([str(two), str(one)], self.project)
        expected = catalog.canonical(two) / catalog.DEFAULT_NAME
        self.assertEqual(data['meta']['output'], str(expected))
        self.assertFalse(data['meta']['outputExplicit'])
        result = catalog.render(self.curate(data), check_updates=False)
        self.assertEqual(result['file'], str(expected))
        self.assertTrue(expected.is_file())
        self.assertTrue(catalog.sidecar(expected).is_file())
        self.assertFalse((one / catalog.DEFAULT_NAME).exists())
        self.assertFalse((self.project / catalog.DEFAULT_NAME).exists())
        again = catalog.scan([str(two), str(one)], self.project)
        self.assertFalse(any(row['needsReview'] for row in again['skills']))

    def test_explicit_scan_output_survives_render_without_override(self):
        root = self.base / 'skills'
        self.skill(root, 'first')
        data = catalog.scan([str(root)], self.project, self.output)
        result = catalog.render(self.curate(data), check_updates=False)
        self.assertEqual(result['file'], str(catalog.canonical(self.output)))
        override = self.base / 'custom' / 'other.html'
        result = catalog.render(data, override, check_updates=False)
        self.assertEqual(result['file'], str(catalog.canonical(override)))
        self.assertFalse((root / catalog.DEFAULT_NAME).exists())

    def test_discovery_does_not_choose_working_directory_as_output(self):
        result = catalog.discover(self.project)
        self.assertIsNone(result['output'])
        with self.assertRaises(ValueError):
            catalog.resolve_output()

    def test_link_aliases_merge_when_available(self):
        root = self.base / 'roots'
        target = self.skill(root, 'real')
        alias = root / 'alias'
        try:
            alias.symlink_to(target, target_is_directory=True)
        except OSError:
            self.skipTest('当前 Windows 账户不能创建测试软链接；实际 Junction 在本机验收中另行检查。')
        data = self.scan(root)
        self.assertEqual(len(data['skills']), 1)
        self.assertEqual(len(data['skills'][0]['aliases']), 2)
        self.assertEqual(catalog.resolve_output(roots=[alias]), catalog.canonical(target)/catalog.DEFAULT_NAME)

    def test_manual_date_roundtrip_incremental_add_change_remove(self):
        root = self.base / 'skills'
        first = self.skill(root, 'first')
        data = self.curate(self.scan(root))
        identity = data['skills'][0]['id']
        data['manualRecords'][identity] = {'updatedAt': '2026-01-02', 'dateSource': '用户确认日期'}
        catalog.render(data, self.output, check_updates=False)
        again = self.scan(root)
        self.assertEqual(again['skills'][0]['updatedAt'], '2026-01-02')
        self.assertFalse(again['skills'][0]['needsReview'])
        self.assertEqual(again['skills'][0]['summary'], '整理资料并生成文件。')
        with (first / 'SKILL.md').open('a', encoding='utf-8') as stream:
            stream.write('\n新增说明\n')
        self.skill(root, 'second')
        changed = self.scan(root)
        self.assertTrue(all(row['needsReview'] for row in changed['skills']))
        (first / 'SKILL.md').unlink()
        removed = self.scan(root)
        self.assertEqual([row['name'] for row in removed['skills']], ['second'])
        self.assertIn(identity, removed['manualRecords'])

    def test_unreviewed_draft_does_not_overwrite_page(self):
        root = self.base / 'skills'
        self.skill(root, 'first')
        self.output.write_text('original', encoding='utf-8')
        with self.assertRaises(ValueError):
            catalog.render(self.scan(root), self.output, check_updates=False)
        self.assertEqual(self.output.read_text(), 'original')
        self.assertFalse(catalog.sidecar(self.output).exists())

    def test_empty_scope_and_dynamic_bundle(self):
        root = self.base / 'skills'
        root.mkdir()
        result = catalog.render(self.scan(root), self.output, check_updates=False)
        self.assertEqual(result['skills'], 0)
        self.skill(root, 'parent')
        self.skill(root, 'addon')
        data = self.curate(self.scan(root))
        addon, parent = sorted(data['skills'], key=lambda r: r['name'])
        addon.update(bundleParentId=parent['id'], bundleEvidence='本地 README 确认随包安装')
        result = catalog.render(data, self.output, check_updates=False)
        self.assertEqual((result['primary'], result['addons']), (1, 1))
        saved = catalog.read_json(catalog.sidecar(self.output))
        self.assertEqual(len(saved['skills']), 2)
        addon['bundleParentId'] = addon['id']
        with self.assertRaises(ValueError):
            catalog.render(data, self.output, check_updates=False)

    def test_explicit_root_required_and_missing_path_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            catalog.main(['scan', '--draft', str(self.base / 'draft.json')])
        self.assertEqual(error.exception.code, 2)
        with self.assertRaises(ValueError):
            self.scan(self.base / 'missing')
        self.assertFalse(self.output.exists())

    def test_update_check_only_marks_explicit_upstream_updates(self):
        rows = [dict(id='a', name='alpha', tracked=True, lockFile=str(Path.home()/'.agents'/'.skill-lock.json')),
                dict(id='b', name='beta', tracked=True, lockFile=str(Path.home()/'.agents'/'.skill-lock.json')),
                dict(id='c', name='manual', tracked=False)]
        data = {'skills': rows, 'meta': {}}
        result = subprocess.CompletedProcess([], 1, '\x1b[32m↑ alpha has an update\x1b[0m\n✎ beta has local changes\n', '')
        with patch.object(catalog.shutil, 'which', return_value='npx'), patch.object(catalog.subprocess, 'run', return_value=result) as run:
            catalog.check_skill_updates(data)
        self.assertEqual([r['updateStatus'] for r in rows], ['available', 'unknown', 'unsupported'])
        self.assertEqual(rows[0]['installMethod'], 'npx skill')
        self.assertEqual(rows[2]['installMethod'], '手动安装')
        args = run.call_args.args[0]
        self.assertIn('check', args)
        self.assertIn('--global', args)
        self.assertNotIn('update', args)
        self.assertNotIn('manual', args)
        self.assertEqual(len(data['meta']['updateChecks']), 1)
        with patch.object(catalog.shutil, 'which', return_value='npx'), patch.object(catalog.subprocess, 'run', side_effect=subprocess.TimeoutExpired('npx',120)):
            catalog.check_skill_updates(data)
        self.assertEqual(rows[0]['updateStatus'], 'unknown')
        self.assertEqual(data['meta']['updateChecks'][0]['status'], 'failed')

    def test_project_update_scope_and_offline_clear_old_badges(self):
        rows=[dict(id='p',name='project-skill',tracked=True,lockFile=str(self.project/'skills-lock.json'),updateStatus='available')]
        data={'skills':rows,'meta':{}}
        result=subprocess.CompletedProcess([],0,'✓ All project skills are up to date',
            '[SKILLS_SKILL_SKIPPED] Skipped /other/skill/SKILL.md — YAML parse error')
        with patch.object(catalog.shutil,'which',return_value='npx'), patch.object(catalog.subprocess,'run',return_value=result) as run:
            catalog.check_skill_updates(data)
        self.assertIn('--project',run.call_args.args[0])
        self.assertEqual(run.call_args.kwargs['cwd'],str(self.project))
        self.assertEqual(rows[0]['updateStatus'],'current')
        with patch.object(catalog.subprocess,'run') as run:
            catalog.check_skill_updates(data,enabled=False)
        run.assert_not_called()
        self.assertEqual(rows[0]['updateStatus'],'not_checked')

    def test_network_retry_is_bounded_and_success_replaces_failure(self):
        data = {'skills': [dict(id='a', name='alpha', tracked=True,
            lockFile=str(Path.home()/'.agents'/'.skill-lock.json'))], 'meta': {}}
        failure = subprocess.CompletedProcess([], 1, '', 'npm error ECONNRESET')
        success = subprocess.CompletedProcess([], 0, '✓ All global skills are up to date', '')
        with patch.object(catalog.shutil,'which',return_value='npx'), patch.object(catalog.subprocess,'run',side_effect=[failure,success]) as run:
            catalog.check_skill_updates(data)
        self.assertEqual(run.call_count,2)
        self.assertEqual(data['skills'][0]['updateStatus'],'current')
        self.assertEqual(len(data['meta']['updateChecks'][0]['attempts']),2)
        with patch.object(catalog.shutil,'which',return_value='npx'), patch.object(catalog.subprocess,'run',return_value=failure) as run:
            catalog.check_skill_updates(data)
        self.assertEqual(run.call_count,2)
        self.assertEqual(data['skills'][0]['updateStatus'],'unknown')
        self.assertEqual(data['meta']['updateChecks'][0]['status'],'failed')

    def test_dns_failure_requests_host_network_flow_and_final_retry_is_single(self):
        data = {'skills': [dict(id='a', name='alpha', tracked=True,
            lockFile=str(Path.home()/'.agents'/'.skill-lock.json'))], 'meta': {}}
        dns = subprocess.CompletedProcess([], 1, '', 'getaddrinfo ENOTFOUND registry.npmjs.org')
        with patch.object(catalog.shutil,'which',return_value='npx'), patch.object(catalog.subprocess,'run',return_value=dns) as run:
            catalog.check_skill_updates(data)
        self.assertEqual(run.call_count,1)
        self.assertTrue(data['meta']['updateChecks'][0]['requiresNetworkAccess'])
        transient = subprocess.CompletedProcess([], 1, '', 'ETIMEDOUT')
        with patch.object(catalog.shutil,'which',return_value='npx'), patch.object(catalog.subprocess,'run',return_value=transient) as run:
            catalog.check_skill_updates(data,retry_network=False)
        self.assertEqual(run.call_count,1)
        self.assertEqual(data['skills'][0]['updateStatus'],'unknown')


    def test_plugin_auto_bundle_roundtrip_and_missing_parent(self):
        root = self.base / 'package' / 'skills'
        catalog.write_json(root.parent / '.claude-plugin/plugin.json', {'name':'atlas-tools'})
        main = self.skill(root, 'atlas')
        self.skill(root, 'atlas-read')
        self.skill(root, 'atlas-write')
        data = self.curate(self.scan(root))
        self.assertEqual(data['bundleCandidates'], [])
        self.assertEqual(catalog.render(data, self.output, check_updates=False)['addons'], 2)
        again = self.scan(root)
        self.assertEqual(sum(bool(r.get('bundleParentId')) for r in again['skills']), 2)
        (main / 'SKILL.md').unlink()
        self.assertFalse(any(r.get('bundleParentId') for r in self.scan(root)['skills']))

    def test_prefix_needs_decision_before_write_and_decision_expires(self):
        root = self.base / 'skills'
        self.skill(root, 'alpha')
        other = self.skill(root, 'alpha-review')
        data = self.curate(self.scan(root))
        key = data['bundleCandidates'][0]['key']
        data['bundleCandidates'].clear()
        with self.assertRaisesRegex(ValueError, 'bundleDecisions'):
            catalog.render(data, self.output, check_updates=False)
        self.assertFalse(self.output.exists())
        data['bundleDecisions'][key] = '独立安装，只有名称相似'
        self.assertEqual(catalog.render(data, self.output, check_updates=False)['primary'], 2)
        self.assertFalse(self.scan(root)['bundleCandidates'])
        with (other / 'SKILL.md').open('a', encoding='utf8') as f:
            f.write('changed')
        self.assertTrue(self.scan(root)['bundleCandidates'])

    def test_repo_alone_and_separate_roots(self):
        first, second = self.base / 'a', self.base / 'b'
        self.skill(first, 'atlas')
        self.skill(second, 'atlas-chat')
        self.assertFalse(self.scan(first, second)['bundleCandidates'])
        self.skill(first, 'editor')
        data = self.curate(self.scan(first))
        for r in data['skills']:
            r['repo'] = 'https://example.org/tools'
        with self.assertRaisesRegex(ValueError, 'bundleDecisions'):
            catalog.render(data, self.output, check_updates=False)
        self.assertFalse(any(r.get('bundleParentId') for r in data['skills']))


    def test_nested_collections_and_roundtrip(self):
        root = self.base / 'roots'
        main = self.skill(root, 'kit')
        child = self.skill(main / 'skills', 'brush')
        self.skill(child / 'subskills', 'ink')
        self.skill(main / 'subskills' / 'group', 'palette')
        for skip in ('examples', 'docs', 'skills/cache', 'subskills/.hidden', 'skills/node_modules'):
            self.skill(main / skip, 'ignored')
        data = self.curate(self.scan(root))
        rows = {r['name']: r for r in data['skills']}
        self.assertEqual(set(rows), {'kit', 'brush', 'ink', 'palette'})
        for name in ('brush', 'ink', 'palette'):
            self.assertEqual(rows[name]['bundleParentId'], rows['kit']['id'])
            self.assertTrue(rows[name]['bundleEvidence'])
        self.assertEqual(catalog.render(data, self.output, check_updates=False)['addons'], 3)
        (child / 'subskills/ink/SKILL.md').unlink()
        again = self.scan(root)
        self.assertEqual(len(again['skills']), 3)
        self.assertEqual(sum(bool(r.get('bundleParentId')) for r in again['skills']), 2)
        self.assertFalse(any(r['needsReview'] for r in again['skills']))

    def test_nested_in_plugin_member(self):
        root = self.base / 'package' / 'skills'
        catalog.write_json(root.parent / '.claude-plugin/plugin.json', {'name': 'atlas-tools'})
        main = self.skill(root, 'atlas')
        addon = self.skill(root, 'atlas-read')
        self.skill(addon / 'subskills', 'helper')
        data = self.curate(self.scan(root))
        for row in data['skills']:
            if row['name'] != 'atlas':
                self.assertEqual(row['bundleParentId'], catalog.skill_id(main))
        self.assertEqual(catalog.render(data, self.output, check_updates=False)['primary'], 1)

    def test_nested_duplicate_names_are_local(self):
        root = self.base / 'roots'
        for name in ('first', 'second'):
            self.skill(self.skill(root, name) / 'skills', 'shared')
        rows = self.scan(root)['skills']
        self.assertEqual(len({r['id'] for r in rows}), 4)
        for r in rows:
            if r['name'] == 'shared':
                self.assertEqual(r['bundleParentId'], catalog.skill_id(Path(r['path']).parent.parent))

    def test_nested_cycle_and_external_alias(self):
        root = self.base / 'roots'
        parent = self.skill(root, 'kit')
        nested = parent / 'subskills'
        nested.mkdir()
        target = self.skill(root, 'standalone')
        try:
            (nested / 'loop').symlink_to(parent, target_is_directory=True)
            (nested / 'alias').symlink_to(target, target_is_directory=True)
        except OSError:
            self.skipTest('无法创建测试软链接')
        rows = self.scan(root)['skills']
        self.assertEqual(len(rows), 2)
        self.assertFalse(any(r.get('bundleParentId') for r in rows))
        self.assertEqual(len(next(r for r in rows if r['name'] == 'standalone')['aliases']), 2)


if __name__ == '__main__':
    unittest.main(verbosity=2)
