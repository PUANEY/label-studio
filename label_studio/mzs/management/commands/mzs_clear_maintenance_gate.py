"""Release a project maintenance latch left behind by a terminal purge job."""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from mzs.access.models import AccessAudit, OrganizationAccess
from mzs.jobs.models import TERMINAL, Job
from mzs.project_ops.maintenance import ACTIVE
from mzs.project_ops.models import ProjectProfile
from organizations.models import Organization


class Command(BaseCommand):
    help = 'Clear the B2 maintenance latch of a project whose purge job already reached a terminal state.'

    def add_arguments(self, parser):
        parser.add_argument('--organization', type=int, required=True)
        parser.add_argument('--project', type=int, required=True)

    @transaction.atomic
    def handle(self, *args, **options):
        org_id, project_id = options['organization'], options['project']
        if not Organization.objects.select_for_update().filter(pk=org_id).exists():
            raise CommandError('Unknown organization.')
        profile = ProjectProfile.objects.select_for_update().filter(project_id=project_id).first()
        if profile is None or profile.maintenance_state not in ACTIVE:
            raise CommandError('No active maintenance latch for this project.')
        if profile.project.organization_id != org_id:
            raise CommandError('The project does not belong to this organization.')
        job = Job.objects.filter(pk=profile.maintenance_job_id).first()
        if job is not None and job.state not in TERMINAL:
            raise CommandError(f'Purge job {job.pk} is still {job.state}.')
        before = {'maintenance_state': profile.maintenance_state, 'job_id': str(profile.maintenance_job_id)}
        profile.maintenance_state = ''
        profile.maintenance_job = None
        profile.version += 1
        profile.save(update_fields=['maintenance_state', 'maintenance_job', 'version'])
        access, _ = OrganizationAccess.objects.get_or_create(organization_id=org_id)
        AccessAudit.objects.create(
            organization_id=org_id,
            actor=None,
            action='project.purge.latch_cleared',
            object_id=project_id,
            before=before,
            after=None,
            access_version=access.version,
        )
        self.stdout.write(f'Cleared the maintenance latch of project {project_id}.')
