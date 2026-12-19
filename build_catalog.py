#!/usr/bin/env python3
"""Discover, scan and render local skill handbooks; Python 3.10+, standard library only."""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone

WORK = Path(__file__).resolve().parent
TZ = timezone(timedelta(hours=8))
DEFAULT_NAME = 'Skills技能手册.html'
TOOLS = ('.agents', '.claude', '.codex', '.cursor')
BASE_CATEGORIES = [
    ['ui', '前端及网页设计', '设计网页、应用与组件'],
    ['brand', '品牌与视觉', '品牌、设计规范与横幅'],
    ['explain', '图表与解释', '把知识与数据讲清楚'],
    ['media', '视频制作', '制作配音、字幕与讲解视频'],
    ['discover', '技能发现', '查找、生成和管理技能手册'],
    ['files', '文件整理', '整理本机文件与附件'],
    ['other', '其他技能', '查看其他用途的技能'],
]
EDITORIAL = ('title', 'summary', 'when', 'example', 'notes', 'tags', 'category',
             'repo', 'site', 'extraLink', 'evidence', 'sourceLabel', 'sourcePath',
             'updateTitle', 'update', 'command', 'bundleParentId', 'bundleEvidence', 'bundleAuto')


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def canonical(path):
    return Path(os.path.expandvars(str(path))).expanduser().resolve()


def path_key(path):
    return os.path.normcase(str(canonical(path)))


def skill_id(path):
    return 's-' + hashlib.sha256(path_key(path).encode('utf-8')).hexdigest()[:16]


def sidecar(output):
    return Path(output).with_suffix('.data.json')


def resolve_output(output=None, roots=None):
    if output is not None:
        return canonical(output)
    if not roots:
        raise ValueError('请先选择扫描目录，或显式指定 --output。')
    first = roots[0]
    return canonical(first['path'] if isinstance(first, dict) else first) / DEFAULT_NAME


def local_time(value):
    if not value:
        return ''
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(value)):
        return str(value)
    parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    # Historical handbook records without an offset are already Beijing time.
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=TZ)
    return parsed.astimezone(TZ).strftime('%Y-%m-%d %H:%M')


def scalar(value):
    value = value.strip()
    if value.startswith('"') and value.endswith('"'):
        try:
            return json.loads(value)
        except ValueError:
            return value[1:-1]
    if value.startswith("'") and value.endswith("'"):
        return value[1:-1].replace("''", "'")
    return re.split(r'\s+#', value, maxsplit=1)[0].strip()


def metadata(text):
    """Read the fields we need, including folded/literal descriptions and metadata.version.

    This is a deliberately limited field reader, not an evaluator or a general YAML parser.
    Unusual frontmatter stays available in rawDescription/SKILL.md for agent review.
    """
    match = re.match(r'\A---\s*\n(.*?)\n---(?:\s*\n|$)', text, re.S)
    if not match:
        return {}, '缺少可读取的 YAML frontmatter'
    lines = match.group(1).splitlines()
    result = {}
    for i, line in enumerate(lines):
        field = re.match(r'^(name|description|version):\s*(.*?)\s*$', line)
        if not field:
            continue
        key, value = field.groups()
        if value[:1] in ('|', '>') or not value:
            parts = []
            for following in lines[i+1:]:
                if following and not following[0].isspace():
                    break
                parts.append(following.strip())
            value = ('\n' if value.startswith('|') else ' ').join(parts).strip()
        else:
            value = scalar(value)
        result[key] = str(value)
    if not result.get('version'):
        nested = re.search(r'^\s+version:\s*(.+)$', match.group(1), re.M)
        if nested:
            result['version'] = str(scalar(nested.group(1)))
    return result, '' if result.get('name') and result.get('description') else '名称或描述需人工核对'


def discover(project, output=None):
    home = Path.home()
    candidates = [home / tool / 'skills' for tool in TOOLS]
    if os.environ.get('CODEX_HOME'):
        candidates.append(Path(os.environ['CODEX_HOME']) / 'skills')
    candidates += [Path(project) / tool / 'skills' for tool in (*TOOLS, '.github')]
    previous = read_json(sidecar(output)) if output is not None and sidecar(output).is_file() else {}
    previous_roots = previous.get('meta', {}).get('roots', [])
    # Previously chosen custom directories must also be selectable on refresh.
    candidates += [Path(item['path']) for item in previous_roots]
    selected_before = {path_key(item['path']) for item in previous_roots}
    options = {}
    warnings = []
    for entry in candidates:
        try:
            if not entry.is_dir():
                continue
            key = path_key(entry)
            item = options.setdefault(key, dict(path=str(canonical(entry)), aliases=[],
                                               previous=key in selected_before))
            alias = str(entry.absolute())
            if alias not in item['aliases']:
                item['aliases'].append(alias)
        except (OSError, RuntimeError) as exc:
            warnings.append(f'{entry}: {exc}')
    return dict(directories=list(options.values()), previousRoots=previous_roots,
                output=str(canonical(output)) if output is not None else None, warnings=warnings)


def selected_roots(paths, project, output):
    options = {path_key(d['path']): d for d in discover(project, output)['directories']}
    roots = {}
    for path in paths:
        resolved = canonical(path)
        if not resolved.is_dir():
            raise ValueError(f'所选目录不存在：{path}')
        key = path_key(resolved)
        item = roots.setdefault(key, dict(path=str(resolved), aliases=[]))
        for alias in [str(Path(path).expanduser().absolute()), *options.get(key, {}).get('aliases', [])]:
            if alias not in item['aliases']:
                item['aliases'].append(alias)
    return list(roots.values())


NESTED_DIRS = ('skills', 'subskills')


def find_skills(root, warnings):
    """Enter only dedicated child collections once a skill has been found."""
    def walk(directory, relative, ancestors=frozenset()):
        try:
            key = path_key(directory)
            if key in ancestors:
                return
            # Yield linked aliases too; the caller merges their physical identities.
            if (directory / 'SKILL.md').is_file():
                yield directory, relative
                for name in NESTED_DIRS:
                    child = directory / name
                    if child.is_dir():
                        yield from walk(child, relative / name, ancestors | {key})
                return
            for child in sorted(directory.iterdir(), key=lambda p: p.name.casefold()):
                if child.name.startswith('.') or child.name in ('node_modules', '__pycache__', 'cache', 'dist', 'output'):
                    continue
                if child.is_dir():
                    yield from walk(child, relative / child.name, ancestors | {key})
        except (OSError, RuntimeError) as exc:
            warnings.append(f'跳过不可读取目录 {directory}: {exc}')

    yield from walk(Path(root), Path())


def load_previous(output):
    if sidecar(output).is_file():
        value = read_json(sidecar(output))
        if not isinstance(value, dict) or value.get('schemaVersion') != 1:
            raise ValueError('已有手册数据格式无法识别，请先核对，不覆盖原文件。')
        return value
    # Import the old local data only next to the existing handbook, and match by real path.
    legacy_dirs = [Path(output).parent / WORK.name, Path(output).parent / 'skill-catalog']
    legacy_dir = next((p for p in legacy_dirs if (p / 'catalog-data.json').is_file()), legacy_dirs[0])
    legacy_file = legacy_dir / 'catalog-data.json'
    if legacy_file.is_file():
        rows = read_json(legacy_file)
        if not isinstance(rows, list):
            return {}
        manual_file = legacy_dir / 'maintenance-records.json'
        manual_by_name = read_json(manual_file).get('skills', {}) if manual_file.is_file() else {}
        manual = {}
        for row in rows:
            row['id'] = skill_id(row['path'])
            row['curated'] = True
            if row['name'] in manual_by_name:
                manual[row['id']] = manual_by_name[row['name']]
        parents = {path_key(Path(r['path']).parent): r for r in rows
                   if r.get('bundle') and r['name'] == 'ui-ux-pro-max'}
        for row in rows:
            parent = parents.get(path_key(Path(row['path']).parent))
            if row.get('bundle') and parent and parent is not row:
                row['bundleParentId'] = parent['id']
                row['bundleEvidence'] = '沿用原手册中用户确认的同包安装记录。'
        return dict(skills=rows, manualRecords=manual, meta=dict(categories=BASE_CATEGORIES))
    return {}


def installation_records(root, warnings):
    root = Path(root)
    paths = [root / '.skill-lock.json', root.parent / '.skill-lock.json']
    if root.parent.name in (*TOOLS, '.github'):
        paths.append(root.parent.parent / 'skills-lock.json')
    records = {}
    for path in paths:
        if not path.is_file():
            continue
        try:
            entries = read_json(path).get('skills', {})
            if not isinstance(entries, dict):
                raise ValueError('skills 必须是对象')
            for name, entry in entries.items():
                records.setdefault(name, (entry, str(path)))
        except (ValueError, OSError, AttributeError) as exc:
            warnings.append(f'安装记录无法读取 {path}: {exc}')
    return records


def git_origin(directory):
    """Read a skill's own checkout, never inherit the enclosing skills collection's origin."""
    git = directory / '.git'
    if git.is_file():
        text = git.read_text(encoding='utf-8-sig').strip()
        if text.startswith('gitdir:'):
            git = canonical(directory / text.partition(':')[2].strip())
    if (git / 'commondir').is_file():
        git = canonical(git / (git / 'commondir').read_text(encoding='utf-8').strip())
    config = git / 'config'
    if not config.is_file():
        return ''
    match = re.search(r'\[remote "origin"\]([^\[]*)', config.read_text(encoding='utf-8-sig'), re.S)
    url = re.search(r'^\s*url\s*=\s*(.+)$', match.group(1), re.M) if match else None
    return normalize_url(url.group(1).strip()) if url else ''


def normalize_url(url):
    if not isinstance(url, str):
        return ''
    if url.startswith('git@github.com:'):
        url = 'https://github.com/' + url.split(':', 1)[1]
    return url.removesuffix('.git') if url.startswith(('https://', 'http://')) else ''


def bundle_nested(rows):
    """Use physical containment, never a link's display path, to establish ownership."""
    by_path = {Path(r['path']): r for r in rows}
    by_id = {r['id']: r for r in rows}
    manual_parents = {r.get('bundleParentId') for r in rows}
    for path in sorted(by_path, key=lambda p: len(p.parts)):
        row = by_path[path]
        if row.get('bundleParentId') or row['id'] in manual_parents:
            continue
        for directory in path.parents:
            owner = by_path.get(directory)
            if not owner:
                continue
            relative = path.relative_to(directory)
            if owner['root'] != row['root'] or relative.parts[0] not in NESTED_DIRS:
                break
            # The handbook has one disclosure level. Keep deeper entries visible there.
            parent = by_id.get(owner.get('bundleParentId'), owner)
            row.update(bundleParentId=parent['id'], bundleAuto=True,
                       bundleEvidence=f"随 {owner['name']} 安装，位于其 {relative.as_posix()} 目录。")
            break


def bundle_candidates(rows, decisions, *, auto=False):
    """Group by evidence within one scan root. Never execute installer code."""
    groups = {}
    for row in rows:
        directory = Path(row['path'])
        root = Path(row['root'])
        def add(kind, value):
            if value:
                groups.setdefault((str(root), kind, str(value)), []).append(row)

        add('仓库', row.get('repo', '').rstrip('/').removesuffix('.git'))
        add('更新命令', row.get('command', '').strip())
        name = row['name']
        add('名称前缀', name)
        for match in re.finditer('-', name):
            add('名称前缀', name[:match.start()])
        container = directory.parent
        if container != root:
            add('共同目录', container)
        # Inspect only the immediate package and its owner, never the user's home.
        owners = [container, container.parent] if container != root else []
        if container.name == 'skills' and container.parent.name not in TOOLS:
            owner = container.parent
            for config in ('.claude-plugin/plugin.json', '.codex-plugin/plugin.json'):
                manifest = owner / config
                if manifest.is_file():
                    add('插件清单', manifest)
                    break
        for owner in owners:
            if owner in (root, root.parent, Path.home(), Path(owner.anchor)):
                continue
            if (owner / '.git').exists():
                add('本地仓库', owner)
            for script in ('install.ps1', 'install.sh'):
                if (owner / script).is_file():
                    add('安装脚本', owner / script)

    candidates = {}
    for (_, kind, value), members in groups.items():
        if len(members) < 2:
            continue
        if kind == '名称前缀' and not any(r['name'] == value for r in members):
            continue
        key = tuple(sorted(r['id'] for r in members))
        group = candidates.setdefault(key, dict(members=[dict(id=r['id'], name=r['name']) for r in members],
                                                signals={}))
        group['signals'][kind] = value

    by_id = {r['id']: r for r in rows}
    pending = []
    for ids, group in candidates.items():
        members = [by_id[i] for i in ids]
        signals = group['signals']
        facts = [(r['id'], r['contentHash']) for r in members]
        group['key'] = hashlib.sha256(json.dumps([facts, signals], sort_keys=True).encode()).hexdigest()[:20]
        manifest = signals.get('插件清单')
        if isinstance(decisions.get(group['key']), str) and decisions[group['key']].strip():
            continue
        if (auto and manifest and not any(r.get('bundleParentId') for r in members)
                and not (Path(manifest).parent.parent / 'SKILL.md').is_file()):
            try:
                info = read_json(manifest)
            except (OSError, ValueError):
                info = {}
            plugin = info.get('name') if isinstance(info, dict) else None
            names = {r['name'] for r in members}
            main = [n for n in names if all(x == n or x.startswith(n + '-') for x in names)]
            if (len(names) == len(ids) and len(main) == 1 and isinstance(plugin, str)
                    and (plugin == main[0] or plugin.startswith(main[0] + '-'))
                    and all(Path(r['path']).name == r['name'] for r in members)
                    and not any(r.get('bundleParentId') in ids for r in rows)):
                parent = next(r for r in members if r['name'] == main[0])
                for r in members:
                    if r is not parent:
                        r.update(bundleParentId=parent['id'], bundleAuto=True,
                                 bundleEvidence=f"同一插件清单 {manifest}，唯一公共入口 {main[0]}。")
    if auto:
        bundle_nested(rows)
    for ids, group in candidates.items():
        members = [by_id[i] for i in ids]
        if len({r.get('bundleParentId') or r['id'] for r in members}) == 1:
            continue
        pending.append(group)
    return pending


def review_bundles(data, *, auto=False):
    decisions = data.get('bundleDecisions', {})
    candidates = bundle_candidates(data['skills'], decisions, auto=auto)
    data['bundleDecisions'] = {g['key']: decisions[g['key']] for g in candidates
                               if isinstance(decisions.get(g['key']), str) and decisions[g['key']].strip()}
    data['bundleCandidates'] = [g for g in candidates if g['key'] not in data['bundleDecisions']]


def scan(paths, project, output=None):
    explicit_output = output is not None
    output = resolve_output(output, paths)
    roots = selected_roots(paths, project, output)
    previous = load_previous(output)
    old = {path_key(row['path']): row for row in previous.get('skills', []) if row.get('path')}
    warnings, entries = [], {}
    manual = previous.get('manualRecords', {}).copy()
    for root in roots:
        records = installation_records(root['path'], warnings)
        for directory, relative in find_skills(root['path'], warnings):
            actual = canonical(directory)
            key = path_key(actual)
            aliases = [str(Path(alias) / relative) for alias in root['aliases']]
            if key in entries:
                entries[key]['aliases'] = list(dict.fromkeys(entries[key]['aliases'] + aliases))
                continue
            try:
                text = (actual / 'SKILL.md').read_text(encoding='utf-8-sig')
                fm, issue = metadata(text)
                name = fm.get('name') or directory.name
                prior = old.get(key, {})
                identity = skill_id(actual)
                digest = hashlib.sha256(text.encode('utf-8')).hexdigest()
                review = not prior.get('curated') or bool(prior.get('contentHash') and prior['contentHash'] != digest) or bool(issue)
                row = {k: prior[k] for k in EDITORIAL if k in prior}
                row.update(id=identity, name=name, path=str(actual), aliases=list(dict.fromkeys(aliases)),
                           skillFile=str(actual / 'SKILL.md'),
                           root=str(canonical(root['path'])), contentHash=digest,
                           rawDescription=fm.get('description', ''), needsReview=review,
                           curated=bool(prior.get('curated')) and not review,
                           reviewReason=issue or ('技能说明新增或变化，需整理中文用途和分类' if review else ''),
                           documentation=[str(actual / 'SKILL.md')] + [str(p) for p in
                               sorted(actual.glob('*')) if p.is_file() and p.name.lower() in ('readme.md', 'readme.txt')])
                row.setdefault('category', 'other')
                row.setdefault('title', name)
                row.setdefault('summary', fm.get('description') or '用途待整理')
                row.setdefault('when', fm.get('description') or '适用场景待整理')
                row.setdefault('example', '')
                row.setdefault('notes', '')
                row.setdefault('tags', name)
                row['version'] = fm.get('version') or '未声明'
                plugin = actual / '.claude-plugin' / 'plugin.json'
                if row['version'] == '未声明' and plugin.is_file():
                    version = read_json(plugin).get('version')
                    if isinstance(version, str) and version.strip():
                        row['version'] = version.strip() + '（插件声明）'
                entry, record_path = records.get(name, records.get(directory.name, ({}, '')))
                row['tracked'] = bool(record_path)
                row['lockFile'] = record_path
                row['lockEntry'] = entry
                if 'lockEntry' in prior and prior['lockEntry'] != entry:
                    row['needsReview'], row['curated'] = True, False
                    row['reviewReason'] = '安装记录变化，请核对来源及更新方法'
                confirmed = manual.get(identity, {})
                row['installedAt'] = local_time(confirmed.get('installedAt') or entry.get('installedAt'))
                row['updatedAt'] = local_time(confirmed.get('updatedAt') or entry.get('updatedAt'))
                row['dateSource'] = confirmed.get('dateSource') or (f'安装记录：{record_path}' if record_path else '无安装或更新记录')
                modified = datetime.fromtimestamp((actual / 'SKILL.md').stat().st_mtime, TZ)
                row['fileModifiedAt'] = modified.strftime('%Y-%m-%d %H:%M') if modified.year >= 2000 else ''
                row['dateSummary'] = ('更新 ' + row['updatedAt'] + ('（用户确认）' if confirmed.get('updatedAt') else '') if row['updatedAt'] else
                                      '安装 ' + row['installedAt'] if row['installedAt'] else
                                      '文件修改 ' + row['fileModifiedAt'] + '（参考）' if row['fileModifiedAt'] else '安装／更新时间未记录')
                row['recordDate'] = (row['updatedAt'] or row['installedAt'])[:10]
                origin = git_origin(actual)
                row['gitOrigin'] = origin
                if 'gitOrigin' in prior and prior['gitOrigin'] != origin:
                    row['needsReview'], row['curated'] = True, False
                    row['reviewReason'] = 'Git 来源变化，请核对来源及更新方法'
                source = normalize_url(entry.get('sourceUrl', ''))
                if not source and entry.get('sourceType') == 'github' and entry.get('source'):
                    source = 'https://github.com/' + entry['source']
                row.setdefault('repo', '')
                row.setdefault('site', '')
                # Preserve reviewed legacy update methods. New installs get facts, not guessed CLI syntax.
                if source and 'github.com/' in source:
                    if row.get('repo') and row['repo'] != source:
                        row['needsReview'], row['curated'] = True, False
                        row['reviewReason'] = '安装来源变化，请核对来源及更新方法'
                    row['repo'] = source
                elif source:
                    row.setdefault('site', source)
                    if not row['site']:
                        row['site'] = source
                elif origin:
                    row['repo' if 'github.com/' in origin else 'site'] = origin
                row.setdefault('evidence', f'来源依据：{record_path}' if record_path else
                               '来源依据：技能自身 Git origin。' if origin else '仅确认本地技能文件；官方来源尚未核实。')
                row.setdefault('sourceLabel', 'GitHub' if row['repo'] else '本地技能')
                row.setdefault('updateTitle', '按已确认的安装渠道维护')
                row.setdefault('update', '尚未确认可直接执行的更新方法，请从原安装渠道核实。')
                row.setdefault('command', '')
                row.setdefault('sourcePath', entry.get('skillPath', 'SKILL.md'))
                entries[key] = row
            except (OSError, ValueError, RuntimeError) as exc:
                # Fail rather than silently remove an unreadable installed skill from the handbook.
                raise ValueError(f'无法整理 {directory}: {exc}') from exc
    rows = list(entries.values())
    ids = {r['id'] for r in rows}
    for row in rows:
        if row.pop('bundleAuto', False) or row.get('bundleParentId') not in ids:
            row.pop('bundleParentId', None)
            row.pop('bundleEvidence', None)
    data = dict(skills=rows, bundleDecisions=previous.get('bundleDecisions', {}))
    review_bundles(data, auto=True)
    for row in rows:
        row['bundle'] = bool(row.get('bundleParentId')) or any(r.get('bundleParentId') == row['id'] for r in rows)
    return dict(schemaVersion=1, meta=dict(output=str(canonical(output)), outputExplicit=explicit_output, roots=roots,
                categories=previous.get('meta', {}).get('categories', BASE_CATEGORIES), timezone='Asia/Shanghai'),
                **data, manualRecords=manual, warnings=warnings)


def safe_json(value):
    return json.dumps(value, ensure_ascii=False, indent=2).replace('<', '\\u003c').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')


def run_update_check(command, cwd, env, retry_network=True):
    """Retry a transient connection failure once; DNS/access failures need the host's permission flow."""
    attempts = []
    for attempt in range(2 if retry_network else 1):
        stamp = datetime.now(TZ).isoformat(timespec='seconds')
        result = None
        try:
            result = subprocess.run(command, cwd=cwd, env=env, capture_output=True,
                                    text=True, encoding='utf-8', errors='replace', timeout=120)
            output = result.stdout + '\n' + result.stderr
            error = ''
        except (OSError, subprocess.TimeoutExpired) as exc:
            output, error = '', str(exc)
            if isinstance(exc, subprocess.TimeoutExpired):
                error = 'ETIMEDOUT: ' + error
        network = bool(re.search(r'ENOTFOUND|EAI_AGAIN|ECONNRESET|ECONNREFUSED|ETIMEDOUT|ENETUNREACH|EHOSTUNREACH|fetch failed|could not resolve host|failed to connect', output + error, re.I))
        access = bool(re.search(r'ENOTFOUND|EAI_AGAIN|EACCES|EPERM|network access.*denied', output + error, re.I))
        attempts.append(dict(checkedAt=stamp, returnCode=result.returncode if result else None,
                             output=output[-16000:], error=error,
                             networkFailure=network, requiresNetworkAccess=access))
        # Do not blindly repeat a command in an environment known to lack DNS/access.
        if access or not network or attempt == 1:
            break
    return result, attempts


def check_skill_updates(data, enabled=True, retry_network=True):
    """Run read-only Skills CLI checks; never infer an update from a local modification."""
    checks, groups = [], {}
    for row in data['skills']:
        row['installMethod'] = 'npx skill' if row.get('tracked') else '手动安装'
        row['updateStatus'] = 'not_checked' if row.get('tracked') else 'unsupported'
        row['updateCheckedAt'] = ''
        if not enabled or not row.get('tracked'):
            continue
        lock = Path(row.get('lockFile', ''))
        name = row.get('lockEntry', {}).get('installName') or row['name']
        if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]*', name):
            row['updateStatus'] = 'unknown'
            continue
        if lock.name == 'skills-lock.json':
            group = ('project', str(lock.parent))
        elif path_key(lock) == path_key(Path.home() / '.agents' / '.skill-lock.json'):
            group = ('global', str(Path.home()))
        else:
            row['updateStatus'] = 'unknown'
            continue
        groups.setdefault(group, []).append((row, name))
    executable = shutil.which('npx.cmd' if os.name == 'nt' else 'npx')
    for (scope, cwd), items in groups.items():
        names = list(dict.fromkeys(name for _, name in items))
        command = [executable or 'npx', '--yes', 'skills@latest', 'check',
                   '--global' if scope == 'global' else '--project', *names]
        stamp = datetime.now(TZ).isoformat(timespec='seconds')
        record = dict(scope=scope, cwd=cwd, command=['npx', *command[1:]], checkedAt=stamp)
        try:
            if not executable:
                raise OSError('未找到 npx，请先安装 Node.js/npm')
            env = dict(os.environ, NO_COLOR='1', FORCE_COLOR='0', CI='1',
                       DISABLE_TELEMETRY='1', npm_config_fetch_retries='0',
                       npm_config_fetch_timeout='20000')
            result, attempts = run_update_check(command, cwd, env, retry_network)
            last = attempts[-1]
            stamp = last['checkedAt']
            record.update(checkedAt=stamp, attempts=attempts,
                          requiresNetworkAccess=last['requiresNetworkAccess'])
            if result is None or last['networkFailure'] or last['requiresNetworkAccess']:
                for row, _ in items:
                    row['updateStatus'], row['updateCheckedAt'] = 'unknown', stamp
                record.update(status='failed', error=last['error'] or '网络检查失败',
                              output=last['output'], returnCode=last['returnCode'])
                checks.append(record)
                continue
            output = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', result.stdout + '\n' + result.stderr)
            stdout = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', result.stdout)
            # Current Skills CLI explicitly reports upstream changes using this line.
            # Local changes, skipped repositories, npm errors and unknown formats are NOT updates.
            outdated = set(re.findall(r'^\s*↑\s+(.+?)\s+has an update\s*$', output, re.M))
            all_current = (result.returncode == 0 and
                           re.search(r'All (?:global|project) skills are up to date', stdout) and
                           not re.search(r'failed|cannot be checked|cannot be updated|error|skipping', stdout, re.I))
            for row, name in items:
                row['updateCheckedAt'] = stamp
                # CLI may warn about unrelated, untracked skills while enumerating installations.
                # Only a warning naming this target invalidates its own current result.
                target_skipped = any('SKILLS_SKILL_SKIPPED' in line and
                    re.search(r'[/\\]' + re.escape(name) + r'[/\\]SKILL\.md', line, re.I)
                    for line in result.stderr.splitlines())
                row['updateStatus'] = 'available' if name in outdated else 'current' if all_current and not target_skipped else 'unknown'
            record.update(returnCode=result.returncode, output=output[-16000:],
                          status='checked' if outdated or all_current else 'unknown')
        except (OSError, subprocess.TimeoutExpired) as exc:
            for row, _ in items:
                row['updateStatus'] = 'unknown'
                row['updateCheckedAt'] = stamp
            record.update(status='failed', error=str(exc))
        checks.append(record)
    data['meta']['updateChecks'] = checks
    data['meta']['updateCheckEnabled'] = enabled


def render(data, output=None, check_updates=True, network_retry=False):
    if data.get('schemaVersion') != 1 or not isinstance(data.get('skills'), list):
        raise ValueError('需要 scan 生成的 schemaVersion=1 数据。')
    explicit_output = output is not None or data['meta'].get('outputExplicit', False)
    if output is None and explicit_output:
        output = data['meta'].get('output')
    output = resolve_output(output, data['meta'].get('roots'))
    rows = data['skills']
    ids = [row['id'] for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError('技能 id 重复。')
    for row in rows:
        if row.get('needsReview') or not row.get('curated'):
            raise ValueError(f"请先整理技能资料并设置 curated=true、needsReview=false：{row['name']} ({row['path']})")
        if row.get('bundleParentId'):
            parent = next((r for r in rows if r['id'] == row['bundleParentId']), None)
            if parent is None or parent is row or parent.get('bundleParentId') or not (row.get('bundleEvidence') or '').strip():
                raise ValueError(f"技能包归并需要独立主条目和依据：{row['name']}")
        for field in ('name', 'title', 'summary', 'when', 'example', 'category'):
            if not isinstance(row.get(field), str) or not row[field].strip():
                raise ValueError(f"{row['name']} 缺少 {field}")
        for url in [row.get('repo'), row.get('site'), (row.get('extraLink') or ['', ''])[1]]:
            if url and not normalize_url(url):
                raise ValueError(f"{row['name']} 的外链必须为 http(s) URL")
        confirmed = data.get('manualRecords', {}).get(row['id'], {})
        if confirmed:
            for field in ('installedAt', 'updatedAt'):
                if confirmed.get(field):
                    row[field] = local_time(confirmed[field])
            row['dateSource'] = confirmed.get('dateSource', row.get('dateSource', '用户确认记录'))
            row['dateSummary'] = ('更新 ' + row['updatedAt'] + ('（用户确认）' if confirmed.get('updatedAt') else '') if row.get('updatedAt') else
                                  '安装 ' + row['installedAt'] if row.get('installedAt') else row.get('dateSummary', '未记录'))
            if confirmed.get('updateCommands'):
                row['command'] = '\n'.join(confirmed['updateCommands'])
        row['bundle'] = bool(row.get('bundleParentId')) or any(r.get('bundleParentId') == row['id'] for r in rows)
    review_bundles(data)
    if data['bundleCandidates']:
        raise ValueError('请核实技能包，设置归并关系或在 bundleDecisions 中记录独立展示依据：'
                         + safe_json(data['bundleCandidates']))
    categories = data['meta'].get('categories', BASE_CATEGORIES)
    category_ids = [c[0] for c in categories]
    if len(category_ids) != len(set(category_ids)) or 'all' in category_ids:
        raise ValueError('分类标识必须唯一，且不能使用保留值 all。')
    if any(r['category'] not in category_ids for r in rows):
        raise ValueError('存在未定义分类，请先更新 meta.categories。')
    check_skill_updates(data, enabled=check_updates, retry_network=not network_retry)
    primary = []
    for row in rows:
        if row.get('bundleParentId'):
            continue
        item = row.copy()
        item['addons'] = [dict(id=a['id'], name=a['name'], title=a['title'], summary=a['summary'], tags=a.get('tags', ''),
                               tracked=a.get('tracked', False), installMethod=a['installMethod'],
                               updateStatus=a['updateStatus'], updateCheckedAt=a['updateCheckedAt'])
                          for a in rows if a.get('bundleParentId') == row['id']]
        primary.append(item)
    active = [c for c in categories if any(r['category'] == c[0] for r in primary)]
    now = datetime.now(TZ).isoformat(timespec='seconds')
    meta = {**data['meta'], 'output': str(canonical(output)), 'outputExplicit': explicit_output, 'totalSkills': len(rows),
            'primaryCount': len(primary), 'addonCount': len(rows)-len(primary),
            'categoryCount': len(active), 'snapshotDate': now[:10], 'generatedAt': now}
    data['meta'] = meta
    template = (WORK / 'template.html').read_text(encoding='utf-8')
    page = template.replace('__STYLES__', (WORK / 'command-center.css').read_text(encoding='utf-8'))
    page = page.replace('__OUTPUT_NAME__', html.escape(Path(output).name, quote=True))
    for key, value in [('__DATA__', primary), ('__CATEGORIES__', active), ('__META__', meta)]:
        page = page.replace(key, safe_json(value))
    output = canonical(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    # Validate before either output is replaced. The sidecar holds all rows, including addons.
    write_json(sidecar(output), data)
    output.write_text(page, encoding='utf-8')
    return dict(file=str(output), data=str(sidecar(output)), skills=len(rows), primary=len(primary),
                addons=len(rows)-len(primary), bytes=output.stat().st_size, warnings=data.get('warnings', []),
                updateCheckNeedsNetworkAccess=any(c.get('requiresNetworkAccess') for c in meta.get('updateChecks', [])),
                updateCheckIncomplete=any(r.get('tracked') and r.get('updateStatus') not in ('available', 'current') for r in rows))


def main(argv=None):
    # MCP/terminal pipes expect UTF-8 even on Windows with a legacy console code page.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for command in ('discover', 'scan'):
        part = commands.add_parser(command)
        part.add_argument('--project', default=str(Path.cwd()), help='当前项目目录，用于发现候选技能目录')
        part.add_argument('--output', help='显式指定 HTML 路径；默认在第一个实际扫描目录生成，发现阶段留空')
        if command == 'scan':
            part.add_argument('--root', action='append', required=True, help='用户选定的目录，可重复；没有隐式全部选项')
            part.add_argument('--draft', required=True, help='扫描草稿 JSON 路径；不覆盖正式页面')
    part = commands.add_parser('render')
    part.add_argument('--data', required=True, help='已整理的扫描草稿 JSON')
    part.add_argument('--output', help='覆盖输出位置；默认沿用草稿中的显式路径，否则使用第一个实际扫描目录')
    part.add_argument('--skip-update-check', action='store_true', help='离线生成，明确跳过 npx 新版本检查')
    part.add_argument('--network-retry', action='store_true', help='宿主按权限流程切换联网环境后的最后一次检查，不再内部重试')
    args = parser.parse_args(argv)
    try:
        if args.command == 'discover':
            result = discover(args.project, args.output)
        elif args.command == 'scan':
            data = scan(args.root, args.project, args.output)
            write_json(args.draft, data)
            result = dict(draft=str(canonical(args.draft)), skills=len(data['skills']),
                          bundleCandidates=data['bundleCandidates'],
                          bundled=[r['name'] for r in data['skills'] if r.get('bundleParentId')],
                          needsReview=[dict(id=r['id'], name=r['name'], path=r['path'], reason=r['reviewReason'])
                                       for r in data['skills'] if r['needsReview']], warnings=data['warnings'])
        else:
            result = render(read_json(args.data), args.output, check_updates=not args.skip_update_check,
                            network_retry=args.network_retry)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as exc:
        print(f'错误：{exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
