from django.utils import timezone

from .models import OccupancySnapshot, Pallet

STORAGE_CAPACITY = 24


def current_occupied():
    return Pallet.objects.filter(status=Pallet.Status.STORED).count()


def record_today_snapshot():
    """Upsert today's row; the last write of the day becomes the end-of-day value."""
    occupied = current_occupied()
    OccupancySnapshot.objects.update_or_create(
        date=timezone.localdate(),
        defaults={"occupied": occupied, "free": STORAGE_CAPACITY - occupied},
    )