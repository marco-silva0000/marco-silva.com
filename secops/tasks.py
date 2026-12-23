from celery import shared_task

from .services import prune_old_telemetry


@shared_task(name="secops.tasks.prune_old_telemetry")
def prune_old_telemetry_task() -> dict[str, int]:
    return prune_old_telemetry()
