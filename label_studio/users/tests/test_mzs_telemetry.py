import gzip
import json

import pytest
import responses
from core.utils import contextlog
from django.urls import reverse
from organizations.tests.factories import OrganizationFactory
from users.models import User


def _decode_body(request):
    body = request.body
    if request.headers.get('Content-Encoding') == 'gzip':
        body = gzip.decompress(body)
    return json.loads(body)


@responses.activate
@pytest.mark.django_db
@pytest.mark.parametrize('enabled', [False, True])
def test_signup_and_profile_update_telemetry_contains_no_personal_data(client, settings, enabled):
    settings.TEST_ENVIRONMENT = False
    settings.CONTEXTLOG_SYNC = True
    settings.DEBUG_CONTEXTLOG = False
    settings.COLLECT_ANALYTICS = enabled
    organization = OrganizationFactory()
    email = 'telemetry-person@example.test'
    responses.add(responses.POST, contextlog.CONTEXTLOG_URL, status=200)
    signup = client.post(
        reverse('user-signup'),
        {'email': email, 'password': 'OnlyUsedInTest123!', 'how_find_us': 'Other', 'elaborate': 'PrivateReferral'},
        query_params={'token': organization.token},
    )
    assert signup.status_code == 302

    user = User.objects.get(email=email)
    client.force_login(user)
    patch = client.patch(
        reverse('user-detail', args=[user.pk]),
        {'first_name': 'PrivateFirst', 'last_name': 'PrivateLast', 'phone': '13912345678', 'allow_newsletters': True},
        content_type='application/json',
        query_params={'keyword': email},
    )
    assert patch.status_code == 200
    user.refresh_from_db()
    assert user.first_name == 'PrivateFirst'
    assert len(responses.calls) == (2 if enabled else 0)
    if enabled:
        assert [payload['view_name'] for payload in map(lambda call: _decode_body(call.request), responses.calls)] == [
            'user-signup',
            'user-detail',
        ]
        for call in responses.calls:
            payload = _decode_body(call.request)
            assert payload.keys().isdisjoint(
                {'user_email', 'user_id', 'advanced_json', 'json', 'response', 'values', 'url', 'client_ip', 'session_id'}
            )
            serialized = json.dumps(payload)
            for secret in (email, 'OnlyUsedInTest123!', 'PrivateReferral', 'PrivateFirst', 'PrivateLast', '13912345678'):
                assert secret not in serialized
