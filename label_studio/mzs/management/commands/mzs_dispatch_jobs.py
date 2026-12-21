import logging
import signal
from threading import Event

from django.core.management.base import BaseCommand
from django.db import OperationalError, close_old_connections
from mzs.jobs.dispatcher import dispatch, reconcile

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Continuously reconcile and dispatch persistent MZS jobs to dedicated RQ queues.'

    def add_arguments(self, parser):
        parser.add_argument('--once', action='store_true')

    def handle(self, *args, **options):
        if options['once']:
            reconcile()
            dispatch()
            return

        stopping = Event()
        previous = {sig: signal.signal(sig, lambda *_: stopping.set()) for sig in (signal.SIGTERM, signal.SIGINT)}
        try:
            while not stopping.is_set():
                close_old_connections()
                try:
                    reconcile()
                    dispatch()
                except OperationalError:
                    logger.exception('MZS dispatcher database operation failed')
                stopping.wait(1)
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)
