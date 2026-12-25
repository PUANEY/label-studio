"""B4 model registry tests: registry, checks, compatibility, binding and policy."""

import json
from urllib.parse import urlsplit

import pytest
from django.contrib.auth import get_user_model
from mzs.access.models import AccessAudit, MemberAccess, Role
from mzs.access.services import seed_organization
from mzs.model_registry import outbound
from mzs.model_registry.models import ModelEndpoint, ProjectModelBinding
from mzs.model_registry.services import ModelUnavailable, runnable_binding
from mzs.project_ops.models import PrelabelPolicy
from organizations.models import Organization, OrganizationMember
from projects.models import Project
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db
BASE = '/api/mzs/v1'
ORIGIN = 'http://inference.test:8090'
ENDPOINT = f'{ORIGIN}/'
IMAGE_CONFIG = (
    '<View><Image name="image" value="$image"/>'
    '<RectangleLabels name="bboxes" toName="image">'
    '<Label value="red"/><Label value="green"/><Label value="blue"/></RectangleLabels></View>'
)
TEXT_CONFIG = '<View><Text name="text" value="$text"/><Choices name="choice" toName="text"><Choice value="A"/></Choices></View>'
ENGLISH_CONFIG = (
    '<View><Image name="image" value="$image"/>'
    '<RectangleLabels name="bboxes" toName="image">'
    '<Label value="car"/><Label value="person"/></RectangleLabels></View>'
)
CHINESE_CONFIG = (
    '<View><Image name="image" value="$image"/>'
    '<RectangleLabels name="bboxes" toName="image">'
    '<Label value="汽车"/><Label value="行人"/></RectangleLabels></View>'
)
BILINGUAL_CONFIG = (
    '<View><Image name="image" value="$image"/>'
    '<RectangleLabels name="bboxes" toName="image">'
    '<Label value="汽车"/><Label value="行人"/><Label value="car"/><Label value="person"/>'
    '</RectangleLabels></View>'
)


class FakeResponse:
    def __init__(self, status=200, body=b'{}', headers=None):
        self.status_code = status
        self.body = body
        self.headers = headers or {}

    def iter_content(self, chunk_size=4096):
        for start in range(0, len(self.body), chunk_size):
            yield self.body[start : start + chunk_size]

    def close(self):
        pass


class FakeSession:
    """Records every outbound call and refuses anything the guards must forbid."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []
        self.headers = {}

    def mount(self, prefix, adapter):
        pass

    def request(self, method, url, headers=None, data=None, timeout=None, allow_redirects=None, stream=None):
        assert allow_redirects is False, 'redirects must never be followed'
        assert stream is True, 'responses must be streamed to stay bounded'
        assert timeout and len(timeout) == 2, 'connect and read timeouts are required'
        self.calls.append({'method': method, 'url': url, 'headers': headers or {}, 'data': data})
        path = urlsplit(url).path
        if path not in self.routes:
            return FakeResponse(404, b'{}')
        return self.routes[path]

    def close(self):
        pass


def version_body(model_key='synth-det', model_version='1.0.0', classes=('red', 'green', 'blue')):
    return json.dumps(
        {
            'service_version': '0.1.0',
            'protocol_version': '1',
            'adapter': 'native_v1',
            'model_key': model_key,
            'model_version': model_version,
            'runtime': {'provider': 'onnxruntime', 'device': 'cpu', 'arch': 'arm64'},
            'capabilities': {
                'modalities': ['image'],
                'control_types': ['RectangleLabels'],
                'modes': ['batch', 'interactive'],
            },
            'models': [
                {
                    'model_key': model_key,
                    'model_version': model_version,
                    'capabilities': {
                        'modalities': ['image'],
                        'control_types': ['RectangleLabels'],
                        'modes': ['batch', 'interactive'],
                    },
                    'classes': list(classes),
                }
            ],
        }
    ).encode()


def native_routes(model_version='1.0.0', classes=('red', 'green', 'blue')):
    return {
        '/health/ready': FakeResponse(200, b'{"status":"ready"}'),
        '/v1/version': FakeResponse(200, version_body(model_version=model_version, classes=classes)),
    }


@pytest.fixture
def routes(monkeypatch):
    """Install a fake transport and expose the recorded calls."""
    state = {'routes': native_routes(), 'sessions': []}

    def factory():
        session = FakeSession(state['routes'])
        state['sessions'].append(session)
        return session

    monkeypatch.setattr(outbound, '_session', factory)
    return state


def calls(routes):
    return [call for session in routes['sessions'] for call in session.calls]


@pytest.fixture
def actor(settings):
    settings.MZS_ACCESS_ENFORCED = True
    settings.MZS_MODEL_ALLOWED_ORIGINS = [ORIGIN]
    settings.MZS_MODEL_CREDENTIAL_ENV = ['MZS_TEST_INFERENCE_TOKEN']
    org = Organization.objects.create(title='B4')
    user = get_user_model().objects.create_user(email='b4@example.test', active_organization=org)
    member = OrganizationMember.objects.create(organization=org, user=user)
    seed_organization(org.pk)
    access, _ = MemberAccess.objects.get_or_create(member=member)
    access.roles.add(Role.objects.get(organization=org, key='admin'))
    client = APIClient()
    client.force_authenticate(user)
    return org, user, client


def manager_client(org):
    user = get_user_model().objects.create_user(email='b4-manager@example.test', active_organization=org)
    member = OrganizationMember.objects.create(organization=org, user=user)
    access, _ = MemberAccess.objects.get_or_create(member=member)
    access.roles.add(Role.objects.get(organization=org, key='manager'))
    client = APIClient()
    client.force_authenticate(user)
    return client


def create_model(client, **overrides):
    body = {
        'name': 'Detection',
        'endpoint': ENDPOINT,
        'adapter': 'native_v1',
        'model_key': 'synth-det',
        'enabled': True,
        **overrides,
    }
    return client.post(f'{BASE}/models', body, format='json', HTTP_IDEMPOTENCY_KEY=body['name'])


def make_project(org, user, label_config=IMAGE_CONFIG, title='Detection project'):
    return Project.objects.create(title=title, organization=org, created_by=user, label_config=label_config)


def project_version(client, project):
    return client.get(f'{BASE}/projects/{project.pk}').json()['project']['version']


def bind(client, project, model_id, label_map, revision, **extra):
    return client.put(
        f'{BASE}/projects/{project.pk}/model-binding',
        {'model_id': model_id, 'label_map': label_map, 'expected_endpoint_revision': revision, **extra},
        format='json',
        HTTP_IF_MATCH=f'"{project_version(client, project)}"',
    )


def test_create_checks_connectivity_and_scopes_the_endpoint(actor, routes):
    org, _, client = actor
    response = create_model(client)
    assert response.status_code == 201, response.content
    data = response.json()
    assert data['health'] == 'healthy'
    assert data['endpoint'] == ENDPOINT.rstrip('/')
    assert data['model_version'] == '1.0.0'
    assert data['runtime'] == {'provider': 'onnxruntime', 'device': 'cpu', 'arch': 'arm64'}
    assert data['capabilities']['control_types'] == ['RectangleLabels']
    assert data['bound_project_count'] == 0
    assert 'credential_ref' not in data
    assert [urlsplit(call['url']).path for call in calls(routes)] == ['/health/ready', '/v1/version']

    # Idempotent replay, then a different body with the same key.
    assert create_model(client).json() == data
    assert create_model(client, model_key='other').status_code == 409
    assert ModelEndpoint.objects.filter(organization=org).count() == 1

    # The endpoint address is only disclosed to models.manage.
    manager = manager_client(org)
    listed = manager.get(f'{BASE}/models').json()
    assert listed['count'] == 1
    assert 'endpoint' not in listed['results'][0]
    assert 'endpoint' not in manager.get(f"{BASE}/models/{data['id']}").json()
    assert manager.post(f'{BASE}/models', {}, format='json').status_code == 403


def test_model_list_reports_the_projects_bound_to_each_endpoint(actor, routes):
    org, user, client = actor
    endpoint = create_model(client).json()
    project = make_project(org, user)
    response = bind(client, project, endpoint['id'], {'red': 'red'}, 1)
    assert response.status_code == 200, response.content

    listed = client.get(f'{BASE}/models').json()['results']
    model = next(item for item in listed if item['id'] == endpoint['id'])
    assert model['bound_project_count'] == 1
    assert model['bound_projects'] == [{'id': project.pk, 'title': project.title}]


def test_ls_ml_adapter_probes_health_setup_versions_with_credentials(actor, routes, monkeypatch):
    _, _, client = actor
    monkeypatch.setenv('MZS_TEST_INFERENCE_TOKEN', 's3cr3t-value')
    text_config = (
        '<View><Text name="text" value="$text"/><Choices name="choice" toName="text">'
        '<Choice value="A"/><Choice value="B"/></Choices></View>'
    )
    routes['routes'] = {
        '/health': FakeResponse(200, b'{"status":"ok"}'),
        '/setup': FakeResponse(
            200,
            json.dumps(
                {
                    'version': '2.5',
                    'label_config': text_config,
                    'capabilities': {
                        'modalities': ['text'],
                        'control_types': ['Choices'],
                        'modes': ['batch', 'interactive'],
                    },
                }
            ).encode(),
        ),
        '/versions': FakeResponse(200, b'{"m1":"3.0"}'),
    }
    response = create_model(
        client,
        adapter='ls_ml',
        model_key='m1',
        credential_ref='MZS_TEST_INFERENCE_TOKEN',
    )
    assert response.status_code == 201, response.content
    data = response.json()
    assert data['adapter'] == 'ls_ml'
    assert data['health'] == 'healthy'
    assert data['model_version'] == '3.0'
    assert data['capabilities'] == {
        'modalities': ['text'],
        'control_types': ['Choices'],
        'modes': ['batch'],
    }
    recorded = [(urlsplit(call['url']).path, call['headers'].get('Authorization')) for call in calls(routes)]
    assert recorded == [
        ('/health', None),
        ('/setup', 'Bearer s3cr3t-value'),
        ('/versions', 'Bearer s3cr3t-value'),
    ]
    # ls_ml remains health-only unless model classes are known: it cannot be bound to a project.
    compatibility = client.post(
        f"{BASE}/models/{data['id']}/compatibility",
        {'label_config': text_config},
        format='json',
    ).json()
    assert compatibility['compatible'] is False
    assert {issue['code'] for issue in compatibility['issues']} == {'LABEL_CLASSES_UNKNOWN'}


def test_idempotent_replays_and_invalid_writes_do_not_contact_the_service(actor, routes):
    _, _, client = actor
    body = {
        'name': 'Detection',
        'endpoint': ENDPOINT,
        'adapter': 'native_v1',
        'model_key': 'synth-det',
        'enabled': True,
    }
    # A missing idempotency key is rejected before the outbound probe.
    missing = client.post(f'{BASE}/models', body, format='json')
    assert missing.status_code == 400
    assert calls(routes) == []

    first = create_model(client)
    assert first.status_code == 201
    after_create = len(calls(routes))
    assert after_create == 2

    # Identical replays return the stored response without probing again.
    replay = create_model(client)
    assert replay.status_code == 201
    assert replay.json() == first.json()
    assert len(calls(routes)) == after_create

    conflict = create_model(client, model_key='other')
    assert conflict.status_code == 409
    assert conflict.json()['error']['code'] == 'IDEMPOTENCY_CONFLICT'
    assert len(calls(routes)) == after_create

    duplicate = client.post(
        f'{BASE}/models',
        {**body, 'model_key': 'other'},
        format='json',
        HTTP_IDEMPOTENCY_KEY='duplicate-name',
    )
    assert duplicate.status_code == 400
    assert len(calls(routes)) == after_create

    # PATCH validates the resource version and name before probing.
    model = client.get(f"{BASE}/models/{first.json()['id']}").json()
    patch_body = {'name': 'Renamed'}
    assert client.patch(f"{BASE}/models/{model['id']}", patch_body, format='json').status_code == 400
    assert len(calls(routes)) == after_create
    assert (
        client.patch(
            f"{BASE}/models/{model['id']}", patch_body, format='json', HTTP_IF_MATCH='"999"'
        ).status_code
        == 409
    )
    assert len(calls(routes)) == after_create
    second = create_model(client, name='Second', model_key='second')
    assert second.status_code == 201
    after_second = len(calls(routes))
    duplicate_patch = client.patch(
        f"{BASE}/models/{second.json()['id']}",
        {'name': first.json()['name']},
        format='json',
        HTTP_IF_MATCH=f'"{second.json()["version"]}"',
    )
    assert duplicate_patch.status_code == 400
    assert len(calls(routes)) == after_second

    # Checks require a key and replay without another outbound call.
    model_id = model['id']
    assert client.post(f'{BASE}/models/{model_id}/checks', {}, format='json').status_code == 400
    assert len(calls(routes)) == after_second
    accepted = client.post(f'{BASE}/models/{model_id}/checks', {}, format='json', HTTP_IDEMPOTENCY_KEY='check-1')
    assert accepted.status_code == 202
    after_check = len(calls(routes))
    assert after_check == after_second + 2
    replay_check = client.post(f'{BASE}/models/{model_id}/checks', {}, format='json', HTTP_IDEMPOTENCY_KEY='check-1')
    assert replay_check.status_code == 202
    assert replay_check.json() == accepted.json()
    assert len(calls(routes)) == after_check


def test_modality_compatibility_covers_image_text_audio_video_and_timeseries():
    from mzs.model_registry.compatibility import describe_config, evaluate

    configs = {
        'image': (
            '<View><Image name="media" value="$media"/><RectangleLabels name="output" toName="media">'
            '<Label value="label"/></RectangleLabels></View>',
            'RectangleLabels',
        ),
        'text': (
            '<View><Text name="media" value="$media"/><Choices name="output" toName="media">'
            '<Choice value="label"/></Choices></View>',
            'Choices',
        ),
        'audio': (
            '<View><Audio name="media" value="$media"/><Choices name="output" toName="media">'
            '<Choice value="label"/></Choices></View>',
            'Choices',
        ),
        'video': (
            '<View><Video name="media" value="$media"/><Choices name="output" toName="media">'
            '<Choice value="label"/></Choices></View>',
            'Choices',
        ),
        'timeseries': (
            '<View><TimeSeries name="media" value="$media"/><Choices name="output" toName="media">'
            '<Choice value="label"/></Choices></View>',
            'Choices',
        ),
    }
    for modality, (config, control) in configs.items():
        described = describe_config(config)
        current = evaluate(
            capabilities={'modalities': [modality], 'control_types': [control], 'modes': ['batch']},
            model_classes=['label'],
            described=described,
        )
        assert current['compatible'] is True, (modality, current)
        other = 'text' if modality != 'text' else 'image'
        mismatch = evaluate(
            capabilities={'modalities': [other], 'control_types': [control], 'modes': ['batch']},
            model_classes=['label'],
            described=described,
        )
        assert mismatch['compatible'] is False, (modality, mismatch)
        assert any(issue['code'] in ('UNSUPPORTED_MODALITY', 'UNSUPPORTED_CONTROL_TYPE') for issue in mismatch['issues'])


def test_enabled_policy_mode_is_required_when_rebinding(actor, routes):
    org, user, client = actor
    interactive = {
        '/health/ready': FakeResponse(200, b'{"status":"ready"}'),
        '/v1/version': FakeResponse(
            200,
            json.dumps(
                {
                    'model_key': 'synth-det',
                    'model_version': '1.0.0',
                    'capabilities': {
                        'modalities': ['image'],
                        'control_types': ['RectangleLabels'],
                        'modes': ['batch', 'interactive'],
                    },
                    'models': [
                        {
                            'model_key': 'synth-det',
                            'model_version': '1.0.0',
                            'capabilities': {
                                'modalities': ['image'],
                                'control_types': ['RectangleLabels'],
                                'modes': ['batch', 'interactive'],
                            },
                            'classes': ['red'],
                        }
                    ],
                }
            ).encode(),
        ),
    }
    routes['routes'] = interactive
    model_id = create_model(client).json()['id']
    config = (
        '<View><Image name="image" value="$image"/>'
        '<RectangleLabels name="bboxes" toName="image"><Label value="red"/></RectangleLabels></View>'
    )
    project = make_project(org, user, label_config=config)
    assert bind(client, project, model_id, {'red': 'red'}, 1).status_code == 200
    policy = client.put(
        f'{BASE}/projects/{project.pk}/prelabel-policy',
        {
            'enabled': True,
            'trigger': 'on_open',
            'display_threshold': 0.35,
            'auto_accept': False,
            'accept_threshold': 0.9,
        },
        format='json',
        HTTP_IF_MATCH='"1"',
    )
    assert policy.status_code == 200, policy.content

    routes['routes'] = {'/health/ready': FakeResponse(503, b'{}')}
    client.post(f'{BASE}/models/{model_id}/checks', {}, format='json', HTTP_IDEMPOTENCY_KEY='down')
    assert client.get(f'{BASE}/projects/{project.pk}/model-binding').json()['requires_revalidation'] is True
    routes['routes'] = {
        '/health/ready': FakeResponse(200, b'{"status":"ready"}'),
        '/v1/version': FakeResponse(
            200,
            json.dumps(
                {
                    'model_key': 'synth-det',
                    'model_version': '2.0.0',
                    'capabilities': {
                        'modalities': ['image'],
                        'control_types': ['RectangleLabels'],
                        'modes': ['batch'],
                    },
                    'models': [
                        {
                            'model_key': 'synth-det',
                            'model_version': '2.0.0',
                            'capabilities': {
                                'modalities': ['image'],
                                'control_types': ['RectangleLabels'],
                                'modes': ['batch'],
                            },
                            'classes': ['red'],
                        }
                    ],
                }
            ).encode(),
        ),
    }
    client.post(f'{BASE}/models/{model_id}/checks', {}, format='json', HTTP_IDEMPOTENCY_KEY='up')
    refused = bind(client, project, model_id, {'red': 'red'}, 1)
    assert refused.status_code == 422
    assert refused.json()['error']['code'] == 'INCOMPATIBLE_CONFIG'
    assert client.get(f'{BASE}/projects/{project.pk}/model-binding').json()['requires_revalidation'] is True
    assert PrelabelPolicy.objects.get(project=project).enabled is True


def test_annotator_cannot_view_models_and_project_detail_hides_binding(actor, routes):
    org, user, client = actor
    model_id = create_model(client).json()['id']
    project = make_project(org, user)
    assert bind(client, project, model_id, {'red': 'red', 'green': 'green', 'blue': 'blue'}, 1).status_code == 200

    annotator_user = get_user_model().objects.create_user(email='b4-ann@example.test', active_organization=org)
    member = OrganizationMember.objects.create(organization=org, user=annotator_user)
    access, _ = MemberAccess.objects.get_or_create(member=member)
    access.roles.add(Role.objects.get(organization=org, key='annotator'))
    annotator = APIClient()
    annotator.force_authenticate(annotator_user)

    assert annotator.get(f'{BASE}/models').status_code == 403
    assert annotator.get(f'{BASE}/models/{model_id}').status_code == 403
    assert annotator.get(f'{BASE}/projects/{project.pk}/model-binding').status_code == 403
    detail = annotator.get(f'{BASE}/projects/{project.pk}')
    assert detail.status_code == 200
    assert detail.json()['model_binding'] is None


def test_only_operator_allowed_origins_are_contacted(actor, routes, settings):
    _, _, client = actor
    settings.MZS_MODEL_ALLOWED_ORIGINS = ['http://approved.test:9000']
    assert create_model(client, endpoint='http://evil.test:8090').status_code == 400
    assert create_model(client, endpoint='http://approved.test:9001').status_code == 400
    assert create_model(client, endpoint='http://approved.test:9000/../secret').status_code == 400
    assert create_model(client, endpoint='https://approved.test:9000').status_code == 400
    assert calls(routes) == []
    assert not ModelEndpoint.objects.exists()

    settings.MZS_MODEL_ALLOWED_ORIGINS = []
    assert create_model(client, endpoint=ENDPOINT).status_code == 400
    assert calls(routes) == []


def test_checks_never_follow_redirects_and_stay_bounded(actor, routes):
    _, _, client = actor
    model_id = create_model(client).json()['id']
    routes['routes'] = {'/health/ready': FakeResponse(302, b'', {'Location': 'http://elsewhere.test/'})}
    accepted = client.post(f'{BASE}/models/{model_id}/checks', {}, format='json', HTTP_IDEMPOTENCY_KEY='c1')
    assert accepted.status_code == 202
    report = client.get(f"{BASE}/models/{model_id}/checks/{accepted.json()['check_id']}").json()
    assert report['status'] == 'failed'
    assert 'REDIRECT' not in report['message'] or report['message']
    assert 'elsewhere.test' not in json.dumps(report)
    assert client.get(f'{BASE}/models/{model_id}').json()['health'] == 'unhealthy'

    routes['routes'] = {
        '/health/ready': FakeResponse(200, b'{}'),
        '/v1/version': FakeResponse(200, b'{"padding":"' + b'x' * 200000 + b'"}'),
    }
    accepted = client.post(f'{BASE}/models/{model_id}/checks', {}, format='json', HTTP_IDEMPOTENCY_KEY='c2')
    report = client.get(f"{BASE}/models/{model_id}/checks/{accepted.json()['check_id']}").json()
    assert report['status'] == 'failed'
    assert 'size' in report['message']
    assert client.get(f'{BASE}/models/{model_id}').json()['health'] == 'unhealthy'

    routes['routes'] = native_routes(model_version='1.1.0')
    accepted = client.post(f'{BASE}/models/{model_id}/checks', {}, format='json', HTTP_IDEMPOTENCY_KEY='c3')
    assert client.get(f"{BASE}/models/{model_id}/checks/{accepted.json()['check_id']}").json()['status'] == 'succeeded'
    assert client.get(f'{BASE}/models/{model_id}').json()['model_version'] == '1.1.0'
    assert client.get(f'{BASE}/models/{model_id}/checks/00000000-0000-0000-0000-000000000000').status_code == 404


def test_credentials_come_from_approved_environment_secret_names(actor, routes, monkeypatch):
    org, _, client = actor
    monkeypatch.setenv('MZS_TEST_INFERENCE_TOKEN', 's3cr3t-value')
    assert create_model(client, credential_ref='DJANGO_SECRET_KEY').status_code == 400
    assert create_model(client, credential_ref='not a name').status_code == 400
    assert calls(routes) == []

    response = create_model(client, credential_ref='MZS_TEST_INFERENCE_TOKEN')
    assert response.status_code == 201
    assert 's3cr3t-value' not in response.content.decode()
    assert 'credential_ref' not in response.json()
    version_call = [call for call in calls(routes) if urlsplit(call['url']).path == '/v1/version'][0]
    assert version_call['headers']['Authorization'] == 'Bearer s3cr3t-value'
    stored = ModelEndpoint.objects.get(pk=response.json()['id'])
    assert stored.credential_ref == 'MZS_TEST_INFERENCE_TOKEN'
    audit = json.dumps(list(AccessAudit.objects.filter(organization_id=org.pk).values('before', 'after')), default=str)
    assert 's3cr3t-value' not in audit
    assert 'MZS_TEST_INFERENCE_TOKEN' not in audit
    assert 'credential_ref' not in audit

    # A configured but unavailable secret fails the check closed, without leaking anything.
    monkeypatch.delenv('MZS_TEST_INFERENCE_TOKEN')
    accepted = client.post(
        f"{BASE}/models/{stored.pk}/checks", {}, format='json', HTTP_IDEMPOTENCY_KEY='c1'
    )
    report = client.get(f"{BASE}/models/{stored.pk}/checks/{accepted.json()['check_id']}").json()
    assert report['status'] == 'failed'
    assert 'credential' in report['message'].lower()


def test_compatibility_uses_config_modality_controls_and_labels(actor, routes):
    org, user, client = actor
    model_id = create_model(client).json()['id']
    image = make_project(org, user)
    text = make_project(org, user, label_config=TEXT_CONFIG, title='Text project')

    ok = client.post(
        f'{BASE}/models/{model_id}/compatibility', {'project_id': image.pk}, format='json'
    ).json()
    assert ok['compatible'] is True
    assert ok['issues'] == []
    assert ok['proposed_label_map'] == {'red': 'red', 'green': 'green', 'blue': 'blue'}
    assert ok['model_version'] == '1.0.0'
    assert ok['endpoint_revision'] == 1

    bad = client.post(f'{BASE}/models/{model_id}/compatibility', {'project_id': text.pk}, format='json').json()
    assert bad['compatible'] is False
    assert {issue['code'] for issue in bad['issues']} & {'UNSUPPORTED_CONTROL_TYPE', 'UNSUPPORTED_MODALITY'}

    draft = client.post(
        f'{BASE}/models/{model_id}/compatibility', {'label_config': IMAGE_CONFIG}, format='json'
    )
    assert draft.status_code == 200
    assert client.post(f'{BASE}/models/{model_id}/compatibility', {}, format='json').status_code == 400
    assert (
        client.post(
            f'{BASE}/models/{model_id}/compatibility',
            {'project_id': image.pk, 'label_config': IMAGE_CONFIG},
            format='json',
        ).status_code
        == 400
    )
    assert client.post(f'{BASE}/models/{model_id}/compatibility', {'label_config': '<bad'}, format='json').status_code == 400


def test_ambiguous_labels_are_flagged_and_never_proposed(actor, routes):
    org, user, client = actor
    model_id = create_model(client).json()['id']
    ambiguous_config = IMAGE_CONFIG.replace('<Label value="red"/>', '<Label value="red"/><Label value="Red"/>')
    project = make_project(org, user, label_config=ambiguous_config, title='Ambiguous')
    result = client.post(
        f'{BASE}/models/{model_id}/compatibility', {'project_id': project.pk}, format='json'
    ).json()
    assert 'red' not in result['proposed_label_map']
    assert any(issue['code'] == 'AMBIGUOUS_LABEL' for issue in result['issues'])


def test_bilingual_aliases_map_in_both_directions_and_reject_ambiguous_unknown(settings):
    from mzs.model_registry.compatibility import describe_config, evaluate, propose_label_map

    settings.MZS_MODEL_LABEL_ALIASES = {'汽车': 'car', '行人': 'person'}
    assert propose_label_map(['car', 'person'], ['汽车', '行人']) == ({'car': '汽车', 'person': '行人'}, [], [])
    assert propose_label_map(['汽车', '行人'], ['car', 'person']) == ({'汽车': 'car', '行人': 'person'}, [], [])
    settings.MZS_MODEL_LABEL_ALIASES = {'车辆': 'car', '汽车': 'car'}
    assert propose_label_map(['car'], ['车辆', '汽车']) == ({}, ['car'], [])
    assert propose_label_map(['unknown'], ['汽车']) == ({}, [], ['unknown'])
    settings.MZS_MODEL_LABEL_ALIASES = {'车辆': 'car', '汽车': 'car'}
    described = describe_config(IMAGE_CONFIG.replace('<Label value="red"/>', '<Label value="汽车"/><Label value="车辆"/>'))
    checked = evaluate(
        capabilities={'modalities': ['image'], 'control_types': ['RectangleLabels'], 'modes': ['batch']},
        model_classes=['car', 'alien'],
        described=described,
    )
    assert checked['compatible'] is False
    assert {issue['code'] for issue in checked['issues']} >= {'AMBIGUOUS_LABEL', 'UNMAPPED_LABEL'}


def test_explicit_mapping_is_accepted_and_invalid_mapping_is_rejected(actor, routes):
    org, user, client = actor
    model_id = create_model(client).json()['id']
    project = make_project(org, user, label_config=IMAGE_CONFIG.replace('<Label value="red"/>', '<Label value="Red"/>'))
    assert bind(client, project, model_id, {'red': 'Red'}, 1).status_code == 200
    assert bind(client, project, model_id, {'red': 'missing'}, 1).status_code == 422
    assert bind(client, project, model_id, {'unknown-class': 'red'}, 1).status_code == 422


def test_binding_revalidates_health_revision_and_config(actor, routes):
    org, user, client = actor
    model_id = create_model(client).json()['id']
    project = make_project(org, user)
    text = make_project(org, user, label_config=TEXT_CONFIG, title='Text project')

    assert client.get(f'{BASE}/projects/{project.pk}/model-binding').status_code == 200
    assert client.get(f'{BASE}/projects/{project.pk}/model-binding').json() is None

    bound = bind(client, project, model_id, {'red': 'red'}, 1)
    assert bound.status_code == 200, bound.content
    assert bound.json()['model_id'] == model_id
    assert bound.json()['endpoint_revision'] == 1
    assert bound.json()['requires_revalidation'] is False
    assert client.get(f'{BASE}/projects/{project.pk}/model-binding').json() == bound.json()
    assert ModelEndpoint.objects.get(pk=model_id).bindings.count() == 1

    assert bind(client, project, model_id, {'red': 'red'}, 2).json()['error']['code'] == 'MODEL_REVISION_CHANGED'
    assert bind(client, text, model_id, {'red': 'red'}, 1).json()['error']['code'] == 'INCOMPATIBLE_CONFIG'
    assert not ProjectModelBinding.objects.filter(project_id=text.pk).exists()

    # Stale If-Match and missing If-Match.
    stale = client.put(
        f'{BASE}/projects/{project.pk}/model-binding',
        {'model_id': model_id, 'label_map': {}, 'expected_endpoint_revision': 1},
        format='json',
        HTTP_IF_MATCH='"999"',
    )
    assert stale.json()['error']['code'] == 'VERSION_CONFLICT'
    missing = client.put(
        f'{BASE}/projects/{project.pk}/model-binding',
        {'model_id': model_id, 'label_map': {}, 'expected_endpoint_revision': 1},
        format='json',
    )
    assert missing.status_code == 400

    # Unhealthy and disabled models cannot be bound.
    routes['routes'] = {'/health/ready': FakeResponse(503, b'{}')}
    client.post(f'{BASE}/models/{model_id}/checks', {}, format='json', HTTP_IDEMPOTENCY_KEY='down')
    assert bind(client, project, model_id, {'red': 'red'}, 1).json()['error']['code'] == 'MODEL_UNAVAILABLE'
    routes['routes'] = native_routes()
    client.post(f'{BASE}/models/{model_id}/checks', {}, format='json', HTTP_IDEMPOTENCY_KEY='up')
    version = client.get(f'{BASE}/models/{model_id}').json()['version']
    client.patch(
        f'{BASE}/models/{model_id}', {'enabled': False}, format='json', HTTP_IF_MATCH=f'"{version}"'
    )
    assert bind(client, project, model_id, {'red': 'red'}, 1).json()['error']['code'] == 'MODEL_UNAVAILABLE'


def test_bound_models_cannot_be_deleted_and_drift_requires_revalidation(actor, routes):
    org, user, client = actor
    model_id = create_model(client).json()['id']
    project = make_project(org, user)
    assert bind(client, project, model_id, {'red': 'red'}, 1).status_code == 200

    version = client.get(f'{BASE}/models/{model_id}').json()['version']
    blocked = client.delete(
        f'{BASE}/models/{model_id}', HTTP_IDEMPOTENCY_KEY='del', HTTP_IF_MATCH=f'"{version}"'
    )
    assert blocked.status_code == 409
    assert blocked.json()['error']['code'] == 'MODEL_BOUND'

    # A new model version marks the binding as needing revalidation.
    routes['routes'] = native_routes(model_version='2.0.0')
    client.post(f'{BASE}/models/{model_id}/checks', {}, format='json', HTTP_IDEMPOTENCY_KEY='drift')
    binding = client.get(f'{BASE}/projects/{project.pk}/model-binding').json()
    assert binding['requires_revalidation'] is True
    assert binding['model_version'] == '1.0.0'

    # The prelabel worker gate refuses to run until the binding is revalidated.
    PrelabelPolicy.objects.update_or_create(project=project, defaults={'enabled': True})
    with pytest.raises(ModelUnavailable) as failure:
        runnable_binding(project, mode='batch')
    assert failure.value.code == 'MODEL_REVISION_CHANGED'

    # Rebinding against the current revision clears the flag.
    assert bind(client, project, model_id, {'red': 'red'}, 1).json()['requires_revalidation'] is False
    assert runnable_binding(project, mode='batch').model_version == '2.0.0'

    # Editing the connection bumps the revision and invalidates the binding again.
    routes['routes'] = {
        '/v2/health/ready': FakeResponse(200, b'{"status":"ready"}'),
        '/v2/v1/version': FakeResponse(200, version_body(model_version='2.0.0')),
    }
    version = client.get(f'{BASE}/models/{model_id}').json()['version']
    patched = client.patch(
        f'{BASE}/models/{model_id}', {'endpoint': f'{ORIGIN}/v2'}, format='json', HTTP_IF_MATCH=f'"{version}"'
    )
    assert patched.status_code == 200
    assert patched.json()['endpoint'] == f'{ORIGIN}/v2'
    assert patched.json()['health'] == 'healthy'
    assert client.get(f'{BASE}/projects/{project.pk}/model-binding').json()['requires_revalidation'] is True
    assert bind(client, project, model_id, {'red': 'red'}, 1).json()['error']['code'] == 'MODEL_REVISION_CHANGED'
    assert bind(client, project, model_id, {'red': 'red'}, 2).json()['requires_revalidation'] is False

    # Unbind, then delete.
    cleared = client.put(
        f'{BASE}/projects/{project.pk}/model-binding',
        {'model_id': None},
        format='json',
        HTTP_IF_MATCH=f'"{project_version(client, project)}"',
    )
    assert cleared.status_code == 200
    assert cleared.json() is None
    assert not PrelabelPolicy.objects.get(project=project).enabled
    version = client.get(f'{BASE}/models/{model_id}').json()['version']
    removed = client.delete(
        f'{BASE}/models/{model_id}', HTTP_IDEMPOTENCY_KEY='del', HTTP_IF_MATCH=f'"{version}"'
    )
    assert removed.status_code == 204
    assert not ModelEndpoint.objects.filter(pk=model_id).exists()


def test_failed_periodic_check_marks_existing_binding_stale(actor, routes):
    from django.core.management import call_command

    org, user, client = actor
    model_id = create_model(client).json()['id']
    project = make_project(org, user)
    assert bind(client, project, model_id, {'red': 'red'}, 1).status_code == 200
    routes['routes'] = {'/health/ready': FakeResponse(503, b'{"status":"down"}')}
    call_command('mzs_check_models', verbosity=0)
    binding = client.get(f'{BASE}/projects/{project.pk}/model-binding').json()
    assert binding['requires_revalidation'] is True
    assert client.get(f'{BASE}/models/{model_id}').json()['health'] == 'unhealthy'


def test_policy_requires_a_compatible_binding(actor, routes):
    org, user, client = actor
    model_id = create_model(client).json()['id']
    project = make_project(org, user)
    path = f'{BASE}/projects/{project.pk}/prelabel-policy'
    body = {
        'enabled': True,
        'trigger': 'manual',
        'display_threshold': 0.35,
        'auto_accept': False,
        'accept_threshold': 0.9,
    }

    policy = client.get(path).json()
    assert policy == {
        'enabled': False,
        'trigger': 'manual',
        'display_threshold': 0.35,
        'auto_accept': False,
        'accept_threshold': 1.0,
        'version': 1,
    }
    denied = client.put(path, body, format='json', HTTP_IF_MATCH='"1"')
    assert denied.status_code == 409
    assert denied.json()['error']['code'] == 'PRELABEL_UNAVAILABLE'

    assert bind(client, project, model_id, {'red': 'red'}, 1).status_code == 200
    invalid = client.put(
        path, {**body, 'accept_threshold': 0.1}, format='json', HTTP_IF_MATCH='"1"'
    )
    assert invalid.status_code == 400
    enabled = client.put(path, body, format='json', HTTP_IF_MATCH='"1"')
    assert enabled.status_code == 200
    assert enabled.json()['enabled'] is True
    assert enabled.json()['version'] == 2
    assert client.put(path, body, format='json', HTTP_IF_MATCH='"1"').json()['error']['code'] == 'VERSION_CONFLICT'

    # on_open needs the interactive mode the model reported.
    interactive = client.put(
        path, {**body, 'trigger': 'on_open'}, format='json', HTTP_IF_MATCH='"2"'
    )
    assert interactive.status_code == 200

    # A changed label config makes the validated binding unusable for an enabled policy.
    project.label_config = IMAGE_CONFIG.replace('green', 'yellow')
    project.save(update_fields=['label_config'])
    stale = client.put(path, body, format='json', HTTP_IF_MATCH='"3"')
    assert stale.json()['error']['code'] == 'INCOMPATIBLE_CONFIG'
    with pytest.raises(ModelUnavailable) as failure:
        runnable_binding(project, mode='batch')
    assert failure.value.code == 'INCOMPATIBLE_CONFIG'

    # Disabling keeps the configuration and stops new runs.
    disabled = client.put(path, {**body, 'enabled': False}, format='json', HTTP_IF_MATCH='"3"')
    assert disabled.json()['enabled'] is False
    assert disabled.json()['display_threshold'] == 0.35
    with pytest.raises(ModelUnavailable) as failure:
        runnable_binding(project, mode='batch')
    assert failure.value.code == 'PRELABEL_DISABLED'


def test_auto_accept_and_binding_need_their_own_capabilities(actor, routes):
    org, user, client = actor
    model_id = create_model(client).json()['id']
    project = make_project(org, user)
    manager = manager_client(org)
    assert manager.get(f'{BASE}/models').status_code == 200
    assert manager.post(f'{BASE}/models/{model_id}/checks', {}, format='json').status_code == 403

    version = project_version(manager, project)
    binding = manager.put(
        f'{BASE}/projects/{project.pk}/model-binding',
        {'model_id': model_id, 'label_map': {'red': 'red'}, 'expected_endpoint_revision': 1},
        format='json',
        HTTP_IF_MATCH=f'"{version}"',
    )
    assert binding.status_code == 200

    policy_path = f'{BASE}/projects/{project.pk}/prelabel-policy'
    body = {
        'enabled': True,
        'trigger': 'manual',
        'display_threshold': 0.35,
        'auto_accept': True,
        'accept_threshold': 0.9,
    }
    denied = manager.put(policy_path, body, format='json', HTTP_IF_MATCH='"1"')
    assert denied.status_code == 403
    assert manager.put(policy_path, {**body, 'auto_accept': False}, format='json', HTTP_IF_MATCH='"1"').status_code == 200


def test_models_and_bindings_are_tenant_scoped(actor, routes):
    org, user, client = actor
    model_id = create_model(client).json()['id']
    project = make_project(org, user)

    other = Organization.objects.create(title='Other')
    other_user = get_user_model().objects.create_user(email='other@example.test', active_organization=other)
    other_member = OrganizationMember.objects.create(organization=other, user=other_user)
    seed_organization(other.pk)
    access, _ = MemberAccess.objects.get_or_create(member=other_member)
    access.roles.add(Role.objects.get(organization=other, key='admin'))
    other_client = APIClient()
    other_client.force_authenticate(other_user)
    other_project = make_project(other, other_user, title='Other project')

    assert other_client.get(f'{BASE}/models').json()['count'] == 0
    assert other_client.get(f'{BASE}/models/{model_id}').status_code == 404
    assert other_client.patch(
        f'{BASE}/models/{model_id}', {'name': 'Stolen'}, format='json', HTTP_IF_MATCH='"1"'
    ).status_code == 404
    assert other_client.post(
        f'{BASE}/models/{model_id}/compatibility', {'project_id': project.pk}, format='json'
    ).status_code == 404
    assert bind(other_client, other_project, model_id, {'red': 'red'}, 1).status_code == 404
    assert client.post(
        f'{BASE}/models/{model_id}/compatibility', {'project_id': other_project.pk}, format='json'
    ).status_code == 404
    assert client.get(f'{BASE}/projects/{other_project.pk}/model-binding').status_code == 404


def test_m1_project_creation_still_refuses_an_enabled_policy(actor, routes):
    _, _, client = actor
    response = client.post(
        f'{BASE}/projects',
        {'title': 'M1', 'label_config': IMAGE_CONFIG, 'prelabel': {'enabled': True}},
        format='json',
        HTTP_IDEMPOTENCY_KEY='m1',
    )
    assert response.status_code == 409
    assert response.json()['error']['code'] == 'PRELABEL_UNAVAILABLE'
    # A disabled policy never binds a model either.
    refused = client.post(
        f'{BASE}/projects',
        {'title': 'M1', 'label_config': IMAGE_CONFIG, 'prelabel': {'enabled': False, 'model_id': 1}},
        format='json',
        HTTP_IDEMPOTENCY_KEY='m1-disabled',
    )
    assert refused.status_code == 400
    assert not ProjectModelBinding.objects.exists()


def test_create_project_binds_and_enables_in_one_transaction(actor, routes):
    org, user, client = actor
    model_id = create_model(client).json()['id']
    path = f'{BASE}/projects'
    body = {
        'title': 'Detection project',
        'label_config': IMAGE_CONFIG,
        'prelabel': {
            'enabled': True,
            'model_id': model_id,
            'label_map': {'red': 'red', 'green': 'green', 'blue': 'blue'},
            'expected_endpoint_revision': 1,
        },
    }
    created = client.post(path, body, format='json', HTTP_IDEMPOTENCY_KEY='bound')
    assert created.status_code == 201, created.content
    data = created.json()
    assert data['model_binding']['model_id'] == model_id
    assert data['model_binding']['endpoint_revision'] == 1
    assert data['model_binding']['requires_revalidation'] is False
    assert data['prelabel_policy']['enabled'] is True
    project = Project.objects.get(pk=data['project']['id'])
    assert client.get(f'{BASE}/projects/{project.pk}').json() == data
    assert client.get(f'{BASE}/projects/{project.pk}/model-binding').json() == data['model_binding']
    assert runnable_binding(project, mode='batch').model_version == '1.0.0'

    # A stale expected revision rejects the whole create: no project, no binding, no policy.
    stale = client.post(
        path,
        {**body, 'title': 'Stale', 'prelabel': {**body['prelabel'], 'expected_endpoint_revision': 2}},
        format='json',
        HTTP_IDEMPOTENCY_KEY='stale',
    )
    assert stale.status_code == 409
    assert stale.json()['error']['code'] == 'MODEL_REVISION_CHANGED'
    assert not Project.objects.filter(title='Stale').exists()
    assert ProjectModelBinding.objects.count() == 1
    assert PrelabelPolicy.objects.count() == 1


def compatibility_of(client, model_id, project):
    return client.post(
        f'{BASE}/models/{model_id}/compatibility', {'project_id': project.pk}, format='json'
    ).json()


def test_aliases_match_in_both_directions_and_ambiguity_is_never_proposed(actor, routes, settings):
    org, user, client = actor
    routes['routes'] = native_routes(classes=('car', 'person'))
    model_id = create_model(client).json()['id']
    chinese = make_project(org, user, label_config=CHINESE_CONFIG, title='Chinese labels')
    english = make_project(org, user, label_config=ENGLISH_CONFIG, title='English labels')
    bilingual = make_project(org, user, label_config=BILINGUAL_CONFIG, title='Both spellings')

    # Without a table only exact matches count; nothing is translated.
    settings.MZS_MODEL_LABEL_ALIASES = {}
    plain = compatibility_of(client, model_id, chinese)
    assert plain['proposed_label_map'] == {}
    assert {issue['code'] for issue in plain['issues']} == {'UNMAPPED_LABEL'}

    settings.MZS_MODEL_LABEL_ALIASES = {'汽车': 'car', '行人': 'person'}
    # Canonical class in the model, alias in the project.
    forward = compatibility_of(client, model_id, chinese)
    assert forward['proposed_label_map'] == {'car': '汽车', 'person': '行人'}
    assert forward['issues'] == []

    # Alias in the model, canonical label in the project: the table is read both ways.
    routes['routes'] = native_routes(classes=('汽车', '行人'))
    client.post(f'{BASE}/models/{model_id}/checks', {}, format='json', HTTP_IDEMPOTENCY_KEY='zh')
    reverse = compatibility_of(client, model_id, english)
    assert reverse['proposed_label_map'] == {'汽车': 'car', '行人': 'person'}
    assert reverse['issues'] == []

    # A project carrying both spellings stays ambiguous and is never resolved silently.
    ambiguous = compatibility_of(client, model_id, bilingual)
    assert ambiguous['proposed_label_map'] == {}
    assert {issue['code'] for issue in ambiguous['issues']} == {'AMBIGUOUS_LABEL'}
    # Only an explicit human mapping decides.
    assert bind(client, bilingual, model_id, {'汽车': '汽车', '行人': '行人'}, 1).status_code == 200


def test_alias_table_disagreement_and_one_hop_limit(settings):
    from mzs.model_registry.compatibility import propose_label_map

    # Two aliases for one class that both exist as labels are ambiguous, not a coin flip.
    settings.MZS_MODEL_LABEL_ALIASES = {'汽车': 'car', '轿车': 'car'}
    assert propose_label_map(['car'], ['汽车', '轿车']) == ({}, ['car'], [])

    # Canonical to alias is the reverse of the stored direction.
    settings.MZS_MODEL_LABEL_ALIASES = {'car': 'vehicle'}
    assert propose_label_map(['vehicle'], ['car']) == ({'vehicle': 'car'}, [], [])

    # One hop only: a chain never widens a match beyond the entries naming the class.
    settings.MZS_MODEL_LABEL_ALIASES = {'汽车': 'car', 'car': 'vehicle'}
    assert propose_label_map(['vehicle'], ['汽车']) == ({}, [], ['vehicle'])
    assert propose_label_map(['car'], ['汽车', 'vehicle']) == ({}, ['car'], [])
    # An entry that does not name the class contributes nothing.
    assert propose_label_map(['bus'], ['car']) == ({}, [], ['bus'])


def test_periodic_check_command_reuses_the_check_queue(actor, routes):
    from io import StringIO

    from django.core.management import call_command

    _, _, client = actor
    model_id = create_model(client).json()['id']
    version = client.get(f'{BASE}/models/{model_id}').json()['version']
    client.patch(f'{BASE}/models/{model_id}', {'enabled': False}, format='json', HTTP_IF_MATCH=f'"{version}"')

    out, err = StringIO(), StringIO()
    call_command('mzs_check_models', stdout=out, stderr=err)
    assert out.getvalue().strip() == 'checked=0 failed=0'

    routes['routes'] = {'/health/ready': FakeResponse(503, b'{}')}
    out, err = StringIO(), StringIO()
    call_command('mzs_check_models', '--include-disabled', stdout=out, stderr=err)
    assert out.getvalue().strip() == 'checked=1 failed=1'
    assert '503' in err.getvalue()
    assert ModelEndpoint.objects.get(pk=model_id).health_status == 'unhealthy'


def test_route_gate_covers_the_registry_routes(settings, rf):
    from django.urls import resolve

    from mzs.access.route_gate import RouteGateMiddleware

    settings.MZS_ACCESS_ENFORCED = True
    for method, path, allowed in [
        ('GET', f'{BASE}/models', True),
        ('POST', f'{BASE}/models', True),
        ('PUT', f'{BASE}/models', False),
        ('PATCH', f'{BASE}/models/1', True),
        ('GET', f'{BASE}/models/1/checks', False),
        ('POST', f'{BASE}/models/1/checks', True),
        ('GET', f'{BASE}/models/1/checks/00000000-0000-0000-0000-000000000001', True),
        ('POST', f'{BASE}/models/1/compatibility', True),
        ('GET', f'{BASE}/projects/1/model-binding', True),
        ('PUT', f'{BASE}/projects/1/model-binding', True),
        ('POST', f'{BASE}/projects/1/model-binding', False),
        ('GET', f'{BASE}/projects/1/prelabel-policy', True),
        ('PUT', f'{BASE}/projects/1/prelabel-policy', True),
        ('PATCH', f'{BASE}/projects/1/prelabel-policy', False),
    ]:
        request = rf.generic(method, path)
        match = request.resolver_match = resolve(path)
        result = RouteGateMiddleware(lambda request: None).process_view(request, match.func, match.args, match.kwargs)
        assert (result is None) is allowed, (method, path)
