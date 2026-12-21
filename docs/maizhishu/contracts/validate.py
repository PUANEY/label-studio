"""Validate W0 OpenAPI, fixture payloads, and cross-document references."""
import argparse
import hashlib
import io
import json
import re
from pathlib import Path
from zipfile import ZipFile

import yaml
from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator import validate

from mock import FIXTURES, PERMISSIONS, ROOT, example, render


def check(screenshot_dir):
    spec = yaml.safe_load((ROOT / 'openapi.yaml').read_text())
    validate(spec)
    codes = set(PERMISSIONS['codes'])
    methods = {'get', 'post', 'put', 'patch', 'delete'}
    operations = {op['operationId']: (path, method, op) for path, node in spec['paths'].items()
                  for method, op in node.items() if method in methods}
    for _, _, op in operations.values():
        assert set(op['x-permissions']) <= codes | {'member'}, op['operationId']
    defaults = spec['x-mzs-reference-defaults']
    assert PERMISSIONS['scope_status'] == 'frozen'
    assert PERMISSIONS['default_scope'] == defaults['project_visibility'] == 'org'
    assert PERMISSIONS['role_labels'] == {'admin': '管理员', 'manager': '任务管理员', 'annotator': '数据标注员'}
    assert PERMISSIONS['legacy_role_mapping'] == {
        'organization_admin': 'admin', 'project_creator_or_manager': 'manager',
        'other_member': 'annotator', 'unmapped': 'no_role', 'dry_run_required': True,
    }
    assert defaults['inference_runtime'] == 'onnxruntime_cpu'
    assert (defaults['max_task_ids_per_batch'], defaults['inference_batch_size'],
            defaults['max_concurrent_prelabel_batches_per_project']) == (10000, 16, 1)
    assert defaults['retention_configurable'] is True
    assert PERMISSIONS['system_menu_policy'] == {
        'built_in_field': 'system', 'can_delete': False, 'can_disable': False,
        'error_code': 'SYSTEM_MENU_PROTECTED',
    }
    schemas = spec['components']['schemas']
    assert schemas['Preferences']['allOf'][1]['properties']['locale']['default'] == FIXTURES['preferences']['locale'] == 'zh-CN'
    delivery = schemas['DeliveryCreate']
    assert 'include_media' not in delivery['required']
    assert delivery['properties']['include_media']['type'] == 'boolean'
    assert PERMISSIONS['roles']['no_role'] == []
    for role, grant in PERMISSIONS['roles'].items():
        assert grant == 'all' or set(grant) <= codes, role
    for node in FIXTURES['menu']:
        assert node['permission'] is None or node['permission'] in codes, node['key']
        assert node['route_key'] is None or node['route_key'] in PERMISSIONS['route_keys'], node['key']
    matrix = (ROOT / 'access-matrix.md').read_text()
    assert set(re.findall(r'`([a-z_]+(?:\.[a-z_]+)+)`', matrix)) <= codes
    legacy, actions = matrix.split('## DM 动作分派')
    legacy_count = len(re.findall(r'^\| `/.*', legacy, re.M))
    action_ids = set(re.findall(r'^\| `([a-z_]+)` \|', actions, re.M))
    actions_dir = ROOT.parents[2] / 'label_studio/data_manager/actions'
    registered = {action for file in actions_dir.glob('*.py') if file.name != '__init__.py'
                  for action in re.findall(r"'entry_point': ([a-z_]+),", file.read_text())}
    assert action_ids == registered, (action_ids, registered)
    screens = (ROOT / 'scenes.md').read_text()
    filenames = re.findall(r'^\| \d\d \| `([^`]+\.png)`', screens, re.M)
    assert [name[:2] for name in filenames] == [f'{i:02}' for i in range(1, 17)]
    if screenshot_dir:
        assert sorted(filenames) == sorted(file.name for file in screenshot_dir.glob('*.png'))
    assert set(re.findall(r'`([a-z]+[A-Z][a-zA-Z]+)`', screens)) <= operations.keys()
    job_doc = (ROOT / 'jobs-and-errors.md').read_text()
    job_states = spec['components']['schemas']['JobState']['enum']
    assert set(job_states) == set(re.findall(r'^\| `([a-z_]+)` \|', job_doc, re.M))
    error_codes = set(re.findall(r'^\| [^|]+ \| `([A-Z_]+)` \|', job_doc, re.M))

    def check_response(op_id, status, payload):
        response = operations[op_id][2]['responses'][str(status)]
        if status == 204:
            assert payload is None and 'content' not in response
            return
        if '$ref' in response:
            response = spec['components']['responses'][response['$ref'].rsplit('/', 1)[1]]
        shape = response['content']['application/json']['schema']
        schema = {'components': spec['components'], **shape}
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(payload)

    payload_count = 0
    file_count = 0
    for scope in PERMISSIONS['mock_scopes']:
        for role in FIXTURES['actors']:
            responses, files = render(scope, role)
            for route, payload in responses.items():
                matches = [op_id for op_id, (path, method, _) in operations.items()
                           if method == 'get' and re.fullmatch(re.sub(r'\{[^}]+\}', '[^/]+', path), route.split('?')[0])]
                assert len(matches) == 1, route
                check_response(matches[0], 200, payload)
                payload_count += 1
            access = responses['/me/access']
            assert all(node['permission'] is None or node['permission'] in access['permissions'] for node in access['menu_tree'])
            if role == 'admin':
                menus = responses['/system/menus']['results']
                assert menus and all(node['system'] and node['enabled'] for node in menus)
                members = responses['/system/users']['results']
                roles = responses['/system/roles']['results']
                assert {role['key'] for role in roles if role['system']} == set(PERMISSIONS['role_labels'])
                assert any(not member['enabled'] for member in members)
                assert any(not member['role_ids'] for member in members)
                for entry in roles:
                    assert entry['member_count'] == sum(entry['id'] in member['role_ids'] for member in members)
                    assert set(entry['permission_codes']) <= codes
            else:
                assert '/system/users' not in responses and '/system/roles' not in responses
            if role == 'no_role':
                assert access['permissions'] == access['menu_tree'] == []
                assert set(responses) == {'/me/access', '/me/preferences'}
            projects = responses.get('/projects', {}).get('results', [])
            assert 201 not in {project['id'] for project in projects}
            if '/overview' in responses:
                overview = responses['/overview']
                assert overview['task_count'] == sum(project['total'] for project in projects)
                assert overview['finished_task_count'] == sum(project['finished'] for project in projects)
                assert overview['task_count'] == sum(day['task_count'] for day in overview['trend'])
                assert any(day['task_count'] == 0 for day in overview['trend'])
            if role != 'admin':
                assert all('endpoint' not in model for model in responses.get('/models', {}).get('results', []))
            for job in responses.get('/jobs', {}).get('results', []):
                progress = job['progress']
                assert progress['processed'] == sum(progress[k] for k in ('succeeded', 'failed', 'skipped'))
                assert progress['processed'] <= progress['total']
                if job.get('snapshot_status') == 'expired':
                    assert 'retry' not in job['allowed_actions']
            for delivery in responses.get('/deliveries', {}).get('results', []):
                if 'package' not in delivery:
                    continue
                for kind in ('package', 'manifest'):
                    metadata = delivery[kind]
                    payload = files[metadata['download_path']]
                    assert len(payload) == metadata['size_bytes']
                    assert hashlib.sha256(payload).hexdigest() == metadata['checksum']['value']
                    file_count += 1
                manifest = json.loads(files[delivery['manifest']['download_path']])
                check_response('downloadDelivery', 200, manifest)
                package = files[delivery['package']['download_path']]
                assert manifest['package']['sha256'] == hashlib.sha256(package).hexdigest()
                with ZipFile(io.BytesIO(package)) as archive:
                    for item in manifest['files']:
                        assert hashlib.sha256(archive.read(item['relative_path'])).hexdigest() == item['sha256']
    for scope, expected in {'org': (3, 9, 2), 'project': (2, 9, 2), 'task': (2, 3, 1)}.items():
        overview = render(scope, 'manager')[0]['/overview']
        assert tuple(overview[key] for key in ('project_count', 'task_count', 'finished_task_count')) == expected
    assert {sample['operation'] for sample in FIXTURES['examples'].values()} >= {
        'listMembers', 'listRoles', 'createMember', 'updateMember', 'revokeMember',
        'createRole', 'updateRole', 'deleteRole', 'replaceRolePermissions',
    }
    for name in FIXTURES['examples']:
        sample = example(name)
        if 'body' not in sample:
            raise ValueError(f'Fixture {name!r} did not resolve to a response body')
        check_response(sample['operation'], sample['status'], sample['body'])
        if sample['status'] >= 400:
            assert sample['body']['error']['code'] in error_codes
    print(f'OpenAPI valid: {len(spec["paths"])} paths, {len(operations)} operations, {len(spec["components"]["schemas"])} schemas')
    print(f'{len(codes)} permission codes, {legacy_count} legacy route groups, {len(action_ids)} registered DM actions')
    print(f'{len(filenames)} screenshot scenes, {len(job_states)} Job states, {len(error_codes)} HTTP error codes')
    print(f'{len(PERMISSIONS["mock_scopes"]) * len(FIXTURES["actors"])} role/scope combinations, '
          f'{payload_count} read payloads, {len(FIXTURES["examples"])} response examples, {file_count} file integrity checks')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--screenshots', type=Path, help='Optional path to the original screenshot directory')
    check(parser.parse_args().screenshots)
