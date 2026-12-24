import hashlib
from datetime import timedelta
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from mzs.access.models import MemberAccess, Role
from mzs.access.services import seed_organization
from mzs.delivery.models import Delivery, DeliveryFile
from mzs.jobs.models import Job
from organizations.models import Organization, OrganizationMember
from projects.models import Project
from rest_framework.test import APIClient
from tasks.models import Annotation, Task

pytestmark = pytest.mark.django_db
BASE = "/api/mzs/v1"
TEXT_CONFIG = (
    '<View><Text name="text" value="$text"/><Choices name="choice" toName="text">'
    '<Choice value="A"/><Choice value="B"/></Choices></View>'
)


@pytest.fixture
def actor(settings, tmp_path):
    settings.MZS_ACCESS_ENFORCED = True
    settings.MZS_DELIVERY_ROOT = tmp_path / "private"
    org = Organization.objects.create(title="Delivery API")
    user = get_user_model().objects.create_user(
        email="delivery-api@example.test", password="delivery-api-test", active_organization=org
    )
    member = OrganizationMember.objects.create(organization=org, user=user)
    seed_organization(org.pk)
    access, _ = MemberAccess.objects.get_or_create(member=member)
    admin = Role.objects.get(organization=org, key="admin")
    access.roles.add(admin)
    project = Project.objects.create(
        title="Text delivery", organization=org, created_by=user, label_config=TEXT_CONFIG
    )
    client = APIClient()
    client.force_authenticate(user)
    return member, access, admin, project, client, user


def add_formal_task(project, user):
    task = Task.objects.create(project=project, data={"text": "hello"})
    Annotation.objects.create(
        project=project,
        task=task,
        result=[
            {
                "from_name": "choice",
                "to_name": "text",
                "type": "choices",
                "value": {"choices": ["A"]},
            }
        ],
        completed_by=user,
    )
    return task


def create_payload(project, name="Dataset", fmt="JSON", key="create-1"):
    return (
        {"project_id": project.pk, "name": name, "format": fmt, "scope": {"type": "all"}},
        {"HTTP_IDEMPOTENCY_KEY": key},
    )


def test_formats_and_unsupported_format_are_explicit(actor):
    _, _, _, project, client, _ = actor

    response = client.get(f"{BASE}/projects/{project.pk}/delivery-formats")
    assert response.status_code == 200
    formats = {item["key"]: item for item in response.json()["formats"]}
    assert formats["JSON"]["enabled"] is True
    assert formats["YOLO"]["enabled"] is False
    assert formats["YOLO"]["reason"] == "UNSUPPORTED_FORMAT"

    payload, headers = create_payload(project, fmt="YOLO", key="unsupported")
    response = client.post(f"{BASE}/deliveries", payload, format="json", **headers)
    assert response.status_code == 422, response.content
    assert response.json()["error"]["code"] == "UNSUPPORTED_FORMAT"
    assert Delivery.objects.count() == 0
    assert Job.objects.filter(kind="delivery").count() == 0


def test_create_list_filters_idempotency_and_terminal_delete(actor):
    member, access, _, project, client, user = actor
    add_formal_task(project, user)
    second = Project.objects.create(
        title="Second text delivery", organization=member.organization, created_by=user, label_config=TEXT_CONFIG
    )
    add_formal_task(second, user)

    payload, headers = create_payload(project, key="create-1")
    accepted = client.post(f"{BASE}/deliveries", payload, format="json", **headers)
    assert accepted.status_code == 202, accepted.content
    delivery_id = accepted.json()["delivery"]["id"]
    number = accepted.json()["delivery"]["number"]
    assert number.startswith("DL-")
    assert accepted.json()["job"]["kind"] == "delivery"
    assert accepted.json()["job"]["state"] == "queued"
    assert accepted.json()["job"]["allowed_actions"] == ["cancel"]

    replay = client.post(f"{BASE}/deliveries", payload, format="json", **headers)
    assert replay.status_code == 202 and replay.json() == accepted.json()
    conflict = client.post(
        f"{BASE}/deliveries",
        {**payload, "name": "Different"},
        format="json",
        **headers,
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"

    second_payload, second_headers = create_payload(second, name="CSV", fmt="CSV", key="create-2")
    second_accepted = client.post(f"{BASE}/deliveries", second_payload, format="json", **second_headers)
    assert second_accepted.status_code == 202, second_accepted.content
    second_id = second_accepted.json()["delivery"]["id"]

    listed = client.get(f"{BASE}/deliveries").json()
    assert listed["count"] == 2
    assert {item["number"] for item in listed["results"]} == {number, second_accepted.json()["delivery"]["number"]}
    assert client.get(f"{BASE}/deliveries?q={number}").json()["results"][0]["number"] == number
    by_project = client.get(f"{BASE}/deliveries?project_id={second.pk}").json()
    assert by_project["count"] == 1 and by_project["results"][0]["id"] == second_id
    by_format = client.get(f"{BASE}/deliveries?format=CSV").json()
    assert by_format["count"] == 1 and by_format["results"][0]["project_id"] == second.pk
    assert client.get(f"{BASE}/deliveries?status=queued").json()["count"] == 2
    assert client.get(f"{BASE}/deliveries?status=succeeded").json()["count"] == 0

    active_delete = client.delete(f"{BASE}/deliveries/{delivery_id}", HTTP_IDEMPOTENCY_KEY="delete-active")
    assert active_delete.status_code == 409
    assert active_delete.json()["error"]["code"] == "INVALID_JOB_STATE"

    Job.objects.filter(pk=second_accepted.json()["job"]["id"]).update(state="failed")
    deleted = client.delete(f"{BASE}/deliveries/{second_id}", HTTP_IDEMPOTENCY_KEY="delete-done")
    assert deleted.status_code == 204
    replay_delete = client.delete(f"{BASE}/deliveries/{second_id}", HTTP_IDEMPOTENCY_KEY="delete-done")
    assert replay_delete.status_code == 204
    assert client.get(f"{BASE}/deliveries/{second_id}").status_code == 404
    assert client.get(f"{BASE}/deliveries").json()["count"] == 1

    access.roles.set([Role.objects.get(organization=member.organization, key="annotator")])
    assert client.get(f"{BASE}/deliveries").status_code == 403


def test_download_requires_permission_and_live_project(actor):
    member, access, admin, project, client, user = actor
    job = Job.objects.create(
        org=member.organization,
        project_id=project.pk,
        actor_member=member,
        capability="deliveries.create",
        kind="delivery",
        title="Finished delivery",
        source="manual",
        state="succeeded",
        total=1,
        request_hash="a" * 64,
        idempotency_key="finished-key",
        snapshot_status="available",
        phase="publish",
    )
    delivery = Delivery.objects.create(
        org=member.organization,
        project_id=project.pk,
        job=job,
        created_by=user,
        name="Finished delivery",
        format="JSON",
        task_count=1,
        selection={"type": "all"},
        include_media=False,
        captured_at=timezone.now(),
        snapshot_expires_at=timezone.now() + timedelta(days=1),
    )
    content = b'{"schema_version": 1}\n'
    storage_key = f"{delivery.id.hex}/attempt-1-{uuid4().hex}/manifest.json"
    from mzs.delivery.storage import artifact_path

    path = artifact_path(storage_key)
    path.parent.mkdir(parents=True, mode=0o700)
    path.write_bytes(content)
    DeliveryFile.objects.create(
        delivery=delivery,
        kind="manifest",
        attempt=1,
        storage_key=storage_key,
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
        filename=f"{job.number}-manifest.json",
        content_type="application/json; charset=utf-8",
        expires_at=timezone.now() + timedelta(days=1),
    )
    detail_url = f"{BASE}/deliveries/{delivery.pk}"
    download_url = f"{detail_url}/files/manifest"

    detail = client.get(detail_url)
    assert detail.status_code == 200
    assert detail.json()["manifest"]["size_bytes"] == len(content)
    assert detail.json()["manifest"]["checksum"]["value"] == hashlib.sha256(content).hexdigest()
    downloaded = client.get(download_url)
    assert downloaded.status_code == 200
    assert b"".join(downloaded.streaming_content) == content
    assert downloaded["Cache-Control"] == "private, no-store"
    assert downloaded["X-Content-Type-Options"] == "nosniff"
    assert "attachment" in downloaded["Content-Disposition"]

    anonymous = APIClient()
    anonymous_response = anonymous.get(download_url)
    assert anonymous_response.status_code == 401
    assert anonymous_response.json()["error"]["code"] == "AUTHENTICATION_REQUIRED"

    viewer = Role.objects.create(
        organization=member.organization, key="delivery-viewer", permission_codes=["deliveries.view"]
    )
    access.roles.set([viewer])
    view_detail = client.get(detail_url)
    assert view_detail.status_code == 200
    assert "manifest" not in view_detail.json()
    forbidden = client.get(download_url)
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "PERMISSION_DENIED"

    access.roles.set([admin])
    assert client.get(download_url).status_code == 200
    Project.objects.filter(pk=project.pk).update(deleted_at=timezone.now())
    assert client.get(detail_url).status_code == 404
    assert client.get(download_url).status_code == 404
    Project.objects.filter(pk=project.pk).update(deleted_at=None)
    Delivery.objects.filter(pk=delivery.pk).update(deleted_at=timezone.now())
    assert client.get(detail_url).status_code == 404
    assert client.get(download_url).status_code == 404
