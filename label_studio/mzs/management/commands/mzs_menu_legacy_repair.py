import json

from django.core.management.base import BaseCommand, CommandError

from mzs.management.commands._mzs_menu_repair import (
    audit_legacy_menu_state,
    rollback_menu_repair_journals,
    run_menu_repair_plan,
)


class Command(BaseCommand):
    help = (
        'Audit, apply confirmed row-ID repairs for, or roll back journaled legacy '
        'menu migration damage. Audit is read-only; repair requires an explicit plan.'
    )

    def add_arguments(self, parser):
        parser.add_argument('action', choices=('audit', 'repair', 'rollback'))
        parser.add_argument('--database', default='default')
        parser.add_argument('--organization-id', type=int, default=None)
        parser.add_argument('--plan-file', default=None)
        parser.add_argument('--journal-id', action='append', type=int, default=None)
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **options):
        using = options['database']
        action = options['action']
        if action == 'audit':
            result = audit_legacy_menu_state(using, organization_id=options['organization_id'])
        elif action == 'repair':
            if not options['plan_file']:
                raise CommandError('--plan-file is required for repair')
            with open(options['plan_file'], encoding='utf-8') as handle:
                plan = json.load(handle)
            try:
                result = run_menu_repair_plan(using, plan, dry_run=options['dry_run'])
            except ValueError as exc:
                raise CommandError(str(exc)) from exc
        else:
            if not options['journal_id']:
                raise CommandError('--journal-id is required for rollback')
            try:
                result = rollback_menu_repair_journals(
                    using, options['journal_id'], dry_run=options['dry_run']
                )
            except ValueError as exc:
                raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(result, ensure_ascii=False, indent=2, default=str))
