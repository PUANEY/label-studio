"""Fill the approved 8082 demo data gaps without adopting existing demo data."""

import json

from django.core.management.base import BaseCommand
from django.db import router, transaction
from mzs.demo_gap_builder import DemoGapBuilder
from organizations.models import Organization


class Command(BaseCommand):
    help = 'Add the four approved demo projects, reviewer role, timeline corrections and real deliveries.'

    def add_arguments(self, parser):
        parser.add_argument('--database', default=None)
        parser.add_argument('--organization', type=int, default=1)

    def handle(self, *args, **options):
        db = options['database'] or router.db_for_write(Organization)
        org = Organization.objects.using(db).get(pk=options['organization'])
        with transaction.atomic(using=db):
            result = DemoGapBuilder(org).build()
        result['database'] = db
        self.stdout.write(json.dumps(result, ensure_ascii=False, indent=2))
