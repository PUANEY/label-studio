from uuid import UUID

from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404
from django.utils import timezone
from mzs.access.api_base import AccessError, AccessView, StrictInput, validated
from mzs.jobs.api import delivery_state, persistent
from mzs.jobs.api import serialize as serialize_job
from mzs.jobs.models import TERMINAL, IdempotencyRecord, State
from mzs.jobs.service import audit, checked_key, replay_entry, request_hash, submit
from mzs.project_ops.maintenance import require_open
from mzs.project_ops.services import scoped_projects
from organizations.models import Organization
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.negotiation import DefaultContentNegotiation
from rest_framework.response import Response

from .formats import DEFAULT_MEDIA, check_format, formats_for
from .models import Delivery
from .snapshot import freeze_ids
from .storage import artifact_path


class ScopeInput(StrictInput):
    type = serializers.ChoiceField(choices=("all", "selected"))
    task_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1, max_value=2**63 - 1),
        required=False,
        allow_empty=False,
    )

    def validate(self, data):
        if (data["type"] == "selected") != ("task_ids" in data):
            raise serializers.ValidationError({"task_ids": "Only selected scope requires task IDs."})
        ids = data.get("task_ids", [])
        if len(set(ids)) != len(ids):
            raise serializers.ValidationError({"task_ids": "Task IDs must be unique."})
        return data


class CreateInput(StrictInput):
    project_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    name = serializers.CharField(max_length=255)
    format = serializers.CharField(max_length=32)
    scope = ScopeInput()
    include_media = serializers.BooleanField(required=False)


class FilterInput(StrictInput):
    project_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    q = serializers.CharField(max_length=255, allow_blank=True, required=False)
    format = serializers.ChoiceField(choices=tuple(DEFAULT_MEDIA), required=False)
    status = serializers.ChoiceField(choices=State.values, required=False)


def serialize(delivery, codes):
    job = delivery.job
    data = dict(
        id=str(delivery.pk),
        number=job.number,
        name=delivery.name,
        project_id=delivery.project_id,
        format=delivery.format,
        task_count=delivery.task_count,
        status=job.state,
        snapshot_status=delivery_state(job),
        job_id=str(job.pk),
        created_at=delivery.created_at.isoformat(),
    )
    if delivery.captured_at:
        data["captured_at"] = delivery.captured_at.isoformat()
    if job.state == State.SUCCEEDED and "deliveries.download" in codes:
        for file in delivery.files.all():
            if file.attempt == job.attempt and file.expires_at > timezone.now():
                data[file.kind] = dict(
                    size_bytes=file.size_bytes,
                    checksum={"algorithm": "sha256", "value": file.sha256},
                    filename=file.filename,
                    download_path=f"/api/mzs/v1/deliveries/{delivery.pk}/files/{file.kind}",
                )
    return data


class DeliveryView(AccessView):
    def require(self, *codes):
        if not set(codes) <= self.codes:
            raise PermissionDenied()

    def lock_org(self):
        org_id = self.org_id
        if not Organization.objects.select_for_update().filter(pk=org_id).exists():
            raise PermissionDenied()
        self.authorize()
        if self.org_id != org_id:
            raise PermissionDenied()

    def projects(self):
        return scoped_projects(self.org_id)

    def visible(self):
        return Delivery.objects.filter(org_id=self.org_id, project_id__in=self.projects().values("pk")).select_related(
            "job"
        )

    def find(self, pk, *, withdrawn=False):
        try:
            pk = UUID(pk)
        except ValueError as exc:
            raise Http404 from exc
        rows = self.visible()
        if not withdrawn:
            rows = rows.filter(deleted_at__isnull=True)
        delivery = rows.filter(pk=pk).first()
        if delivery is None:
            raise Http404
        return delivery


class DeliveryFormats(DeliveryView):
    @persistent
    def get(self, request, pk):
        self.require("projects.view", "deliveries.create")
        return Response({"formats": formats_for(self.lookup(self.projects(), pk).label_config)})


class DeliveryFilterNegotiation(DefaultContentNegotiation):
    """The delivery list uses ?format= as a domain filter, not a DRF renderer override."""

    def select_renderer(self, request, renderers, format_suffix=None):
        if format_suffix is None and renderers:
            format_suffix = renderers[0].format
        return super().select_renderer(request, renderers, format_suffix)


class DeliveryList(DeliveryView):
    content_negotiation_class = DeliveryFilterNegotiation

    @persistent
    def get(self, request):
        self.require("deliveries.view")
        query = validated(
            FilterInput,
            {k: v for k, v in request.query_params.items() if k not in ("page", "page_size")},
        )
        rows = self.visible().filter(deleted_at__isnull=True)
        for field, value in query.items():
            if field == "q":
                rows = rows.filter(Q(name__icontains=value) | Q(job__number__icontains=value))
            else:
                rows = rows.filter(**{("job__state" if field == "status" else field): value})
        return self.page(
            rows.prefetch_related("files").order_by("-created_at", "-pk"),
            lambda row: serialize(row, self.codes),
        )

    @persistent
    @transaction.atomic
    def post(self, request):
        self.lock_org()
        self.require("projects.view", "deliveries.create")
        data = validated(CreateInput, request.data)
        project = self.lookup(self.projects(), data["project_id"])
        key = checked_key(request.headers.get("Idempotency-Key"), required=True)
        record, entry = replay_entry(self.member, "delivery:create", key, request_hash(request.data))
        if record:
            return Response(record.response, status=202)
        require_open(project.pk)
        media = check_format(project.label_config, data["format"], data.get("include_media"))
        ids = freeze_ids(project.pk, data["scope"])
        job = submit(
            member=self.member,
            project=project,
            kind="delivery",
            title=data["name"],
            key=key,
            items=dict.fromkeys(ids, ""),
        )
        delivery = Delivery.objects.create(
            org_id=self.org_id,
            project_id=project.pk,
            job=job,
            created_by=request.user,
            name=data["name"],
            format=data["format"],
            task_count=len(ids),
            selection=data["scope"],
            include_media=media,
        )
        result = {
            "delivery": serialize(delivery, self.codes),
            "job": serialize_job(job, self.codes),
        }
        IdempotencyRecord.objects.create(**entry, job=job, response=result)
        return Response(result, status=202)


class DeliveryDetail(DeliveryView):
    @persistent
    def get(self, request, pk):
        self.require("deliveries.view")
        return Response(serialize(self.find(pk), self.codes))

    @persistent
    @transaction.atomic
    def delete(self, request, pk):
        self.lock_org()
        self.require("deliveries.manage")
        delivery = self.find(pk, withdrawn=True)
        key = checked_key(request.headers.get("Idempotency-Key"), required=True)
        record, entry = replay_entry(
            self.member,
            "delivery:delete",
            key,
            request_hash([str(delivery.pk), request.data]),
        )
        if record:
            return Response(status=204)
        if delivery.deleted_at:
            raise Http404
        if delivery.job.state not in TERMINAL:
            raise AccessError("INVALID_JOB_STATE", "Only terminal deliveries can be withdrawn.")
        delivery.deleted_at = timezone.now()
        delivery.save(update_fields=["deleted_at"])
        audit(delivery.job, "delivery.delete", member_id=self.member.pk)
        IdempotencyRecord.objects.create(**entry, job=delivery.job)
        return Response(status=204)


class DeliveryDownload(DeliveryView):
    capability = "deliveries.download"

    @persistent
    @transaction.atomic
    def get(self, request, pk, kind):
        self.lock_org()
        delivery = self.find(pk)
        if kind not in ("package", "manifest") or delivery.job.state != State.SUCCEEDED:
            raise Http404
        file = delivery.files.filter(kind=kind, attempt=delivery.job.attempt, expires_at__gt=timezone.now()).first()
        if file is None:
            raise Http404
        try:
            stream = artifact_path(file.storage_key).open("rb")
        except FileNotFoundError as exc:
            raise Http404 from exc
        response = FileResponse(
            stream,
            as_attachment=True,
            filename=file.filename,
            content_type=file.content_type,
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
