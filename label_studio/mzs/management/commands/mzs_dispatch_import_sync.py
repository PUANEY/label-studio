"""Recover durable MZS import_sync prelabel events that the on-commit fast path left pending."""

import logging
import signal
from threading import Event

from django.core.management.base import BaseCommand
from django.db import OperationalError, close_old_connections
from mzs.prelabel.service import drain_import_events

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Recover pending MZS import_sync prelabel events and queue the jobs they describe.'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true', help='Drain the events that are due and exit.')
        parser.add_argument('--project', type=int, help='Only drain the events of this project.')
        parser.add_argument('--limit', type=int, default=50, help='Maximum number of events per pass.')
        parser.add_argument('--interval', type=float, default=5.0, help='Seconds between passes.')

    def drain(self, options):
        counts = drain_import_events(options['limit'], project_id=options.get('project'))
        if any(counts.values()):
            logger.info('MZS import_sync recovery: %s', counts)
        return counts

    def handle(self, *args, **options):
        if options['once']:
            counts = self.drain(options)
            self.stdout.write(
                'import_sync events: {queued} queued, {deferred} deferred, {closed} closed.'.format(**counts)
            )
            return

        stopping = Event()
        previous = {sig: signal.signal(sig, lambda *_: stopping.set()) for sig in (signal.SIGTERM, signal.SIGINT)}
        try:
            while not stopping.is_set():
                close_old_connections()
                try:
                    self.drain(options)
                except OperationalError:
                    logger.exception('MZS import_sync recovery database operation failed')
                stopping.wait(options['interval'])
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)
