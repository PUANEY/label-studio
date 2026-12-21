"""Render local W0 fixture responses for a chosen scope and role."""
import argparse
import hashlib
import io
import json
from datetime import date, timedelta
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import yaml

ROOT = Path(__file__).resolve().parent
PREFIX = '/api/mzs/v1'
FIXTURES = yaml.safe_load((ROOT / 'fixtures.yaml').read_text())
PERMISSIONS = yaml.safe_load((ROOT / 'permissions.yaml').read_text())


def permissions_for(role):
    role_codes = PERMISSIONS['roles'][role]
    return list(PERMISSIONS['codes']) if role_codes == 'all' else role_codes


def page(rows):
    return dict(count=len(rows), results=rows, next=None, previous=None)


def scope_projects(scope, role, codes):
    assignments = FIXTURES['assignments'][role]
    projects = []
    if 'projects.view' not in codes:
        return projects
    for item in FIXTURES['projects']:
        project = item['summary'].copy()
        if item['organization_id'] != FIXTURES['organization_id']:
            continue
        if scope == 'project' and project['id'] not in assignments['project']:
            continue
        tasks = [task for task in FIXTURES['tasks'] if task[1] == project['id']]
        if scope == 'task':
            tasks = [task for task in tasks if task[0] in assignments['task']]
            if not tasks:
                continue
        project['total'] = len(tasks)
        project['finished'] = sum(task[3] for task in tasks)
        if tasks and project['finished'] == project['total']:
            project['status'] = 'completed'
        else:
            project['status'] = 'in_progress' if item['started'] else 'pending'
        projects.append((item, project, tasks))
    return projects


def artifact_bytes(delivery):
    source = b'[{"id":2001,"annotations":[{"result":[{"from_name":"transcript","to_name":"audio","type":"textarea","value":{"text":["demo"]}}]}]},{"id":2002,"annotations":[{"result":[{"from_name":"transcript","to_name":"audio","type":"textarea","value":{"text":["sample"]}}]}]}]\n'
    package = io.BytesIO()
    with ZipFile(package, 'w') as archive:
        archive.writestr(ZipInfo('annotations.json'), source)
    package_bytes = package.getvalue()
    digest = lambda data: hashlib.sha256(data).hexdigest()
    manifest = dict(schema_version=1, delivery_id=delivery['id'], project_id=delivery['project_id'],
                    format=delivery['format'], captured_at=delivery['captured_at'],
                    config_digest='fixture-audio-xml', task_count=delivery['task_count'],
                    package=dict(filename='audio.zip', size_bytes=len(package_bytes), sha256=digest(package_bytes)),
                    files=[dict(relative_path='annotations.json', content_type='application/json',
                                size_bytes=len(source), sha256=digest(source))])
    payloads = {'package': package_bytes, 'manifest': json.dumps(manifest, sort_keys=True).encode() + b'\n'}
    metadata = {}
    for kind, payload in payloads.items():
        metadata[kind] = dict(filename='audio.zip' if kind == 'package' else 'manifest.json',
                              size_bytes=len(payload), checksum=dict(algorithm='sha256', value=digest(payload)),
                              download_path=f'{PREFIX}/deliveries/{delivery["id"]}/files/{kind}')
    return metadata, payloads


def render(scope, role):
    codes = permissions_for(role)
    catalog = FIXTURES['menu']
    permitted = [node for node in catalog if node['permission'] in codes]
    parents = {node['parent_id'] for node in permitted}
    menu = [node for node in catalog if node in permitted or node['id'] in parents]
    scoped = scope_projects(scope, role, codes)
    summaries = [project for _, project, _ in scoped]
    project_ids = {project['id'] for project in summaries}
    tasks = [task for _, _, rows in scoped for task in rows]
    task_ids = {task[0] for task in tasks}
    responses = {
        '/me/access': dict(organization_id=FIXTURES['organization_id'], user_id=FIXTURES['actors'][role]['user_id'],
                           permissions=codes, menu_tree=menu, access_version=1),
        '/me/preferences': FIXTURES['preferences'],
    }
    files = {}
    if 'projects.view' in codes:
        responses['/projects'] = page(summaries)
        for item, project, _ in scoped:
            path = f'/projects/{project["id"]}'
            binding = item['binding'] if 'models.view' in codes else None
            responses[path] = dict(project=project, model_binding=binding, prelabel_policy=item['policy'])
            responses[path + '/prelabel-policy'] = item['policy']
            if 'models.view' in codes:
                responses[path + '/model-binding'] = binding
            if 'deliveries.create' in codes:
                responses[path + '/delivery-formats'] = dict(formats=FIXTURES['formats'].get(project['id'], []))
    if 'dashboard.view' in codes:
        finished = sum(task[3] for task in tasks)
        end = date.fromisoformat(FIXTURES['as_of'][:10])
        days = [(end - timedelta(days=offset)).isoformat() for offset in range(13, -1, -1)]
        responses['/overview'] = dict(project_count=len(summaries), active_project_count=len(summaries),
                                      task_count=len(tasks), finished_task_count=finished,
                                      completion_rate=finished / len(tasks) if tasks else None,
                                      storage=dict(bytes=None, file_count=None, as_of=None, coverage='unavailable'),
                                      recent_projects=list(reversed(summaries)), as_of=FIXTURES['as_of'], timezone='UTC',
                                      trend=[dict(date=day, task_count=sum(task[2] == day for task in tasks)) for day in days])
    if 'models.view' in codes:
        models = [model.copy() for model in FIXTURES['models']]
        for model in models:
            if 'models.manage' not in codes:
                model.pop('endpoint', None)
            model['bound_project_count'] = sum(item['binding'] is not None and item['binding']['model_id'] == model['id']
                                               for item, _, _ in scoped)
            responses[f'/models/{model["id"]}'] = model
        responses['/models'] = page(models)
    jobs = []
    deliveries = []
    for original in FIXTURES['jobs']:
        if original['project_id'] not in project_ids:
            continue
        if scope == 'task' and not set(FIXTURES['job_tasks'][original['number']]) <= task_ids:
            continue
        domain = original['kind']
        read, control = {'prelabel': ('projects.view', 'prelabel.run'),
                         'delivery': ('deliveries.view', 'deliveries.manage'),
                         'maintenance': ('projects.purge', 'projects.purge')}[domain]
        if 'jobs.view' in codes and read in codes:
            job = original.copy()
            if control not in codes:
                job['allowed_actions'] = [action for action in job['allowed_actions'] if action == 'dismiss']
            jobs.append(job)
            responses[f'/jobs/{job["id"]}'] = job
        if domain == 'delivery' and 'deliveries.view' in codes:
            delivery = next(item.copy() for item in FIXTURES['deliveries'] if item['job_id'] == original['id'])
            if delivery['status'] == 'succeeded' and 'deliveries.download' in codes:
                metadata, payloads = artifact_bytes(delivery)
                delivery.update(metadata)
                for kind, payload in payloads.items():
                    files[metadata[kind]['download_path']] = payload
            deliveries.append(delivery)
            responses[f'/deliveries/{delivery["id"]}'] = delivery
    if 'jobs.view' in codes:
        responses['/jobs'] = page([job for job in jobs if job['kind'] != 'maintenance'])
        responses['/jobs?kind=maintenance'] = page([job for job in jobs if job['kind'] == 'maintenance'])
    if 'deliveries.view' in codes:
        responses['/deliveries'] = page(deliveries)
    if 'system.users.manage' in codes:
        members = FIXTURES['members']
        responses['/system/users'] = page(members)
        for member in members:
            responses[f'/system/users/{member["member_id"]}'] = member
    if 'system.roles.manage' in codes:
        roles = []
        for role_id, (key, name) in enumerate(PERMISSIONS['role_labels'].items(), start=1):
            roles.append(dict(id=role_id, key=key, name=name, description='', enabled=True, system=True,
                              permission_codes=sorted(permissions_for(key)), version=1,
                              member_count=sum(role_id in member['role_ids'] for member in FIXTURES['members'])))
        roles.append(dict(id=4, key='review_reader', name='复核查看员', description='', enabled=False, system=False,
                          permission_codes=['projects.view'], version=1, member_count=0))
        responses['/system/roles'] = page(roles)
        for entry in roles:
            responses[f'/system/roles/{entry["id"]}'] = entry
    if 'system.menus.manage' in codes:
        responses['/system/menus'] = page([dict(node, enabled=True, version=1, system=True) for node in catalog])
    return responses, files


def example(name):
    response = FIXTURES['examples'][name].copy()
    if 'job' in response:
        response['body'] = next(job for job in FIXTURES['jobs'] if job['number'] == response.pop('job'))
    if 'route' in response:
        response['body'] = render(PERMISSIONS['default_scope'], 'admin')[0][response.pop('route')]
    if response.pop('empty_overview', False):
        overview = render('org', 'admin')[0]['/overview']
        response['body'] = dict(overview, project_count=0, active_project_count=0,
                                task_count=0, finished_task_count=0, completion_rate=None,
                                recent_projects=[], trend=[dict(day, task_count=0) for day in overview['trend']])
    return response


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scope', default=PERMISSIONS['default_scope'], choices=PERMISSIONS['mock_scopes'])
    parser.add_argument('--role', required=True, choices=FIXTURES['actors'])
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--example', choices=FIXTURES['examples'])
    selection.add_argument('--file', choices=('package', 'manifest'))
    args = parser.parse_args()
    responses, files = render(args.scope, args.role)
    if args.example:
        result = example(args.example)
    elif args.file:
        import sys

        file = next((payload for path, payload in files.items() if path.endswith('/' + args.file)), None)
        if file is None:
            parser.error('The chosen role and scope cannot download this sample.')
        sys.stdout.buffer.write(file)
        return
    else:
        result = {PREFIX + path: payload for path, payload in responses.items()}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
