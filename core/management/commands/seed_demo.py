import os
from datetime import timedelta
from core.services import record_today_snapshot
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core.models import Location, OccupancySnapshot, Pallet, Shuttle, StockMovement, User

COLUMNS = "ABCDE"
ROWS = range(1, 6)
STORAGE_CAPACITY = 24  # 25 cells minus A1

# (role, username env var, password env var, default username)
DEMO_USERS = [
    (User.Role.ADMIN, "EVAL_ADMIN_USERNAME", "EVAL_ADMIN_PASSWORD", "demo_admin"),
    (User.Role.AUDITOR, "EVAL_AUDITOR_USERNAME", "EVAL_AUDITOR_PASSWORD", "demo_auditor"),
    (User.Role.TECHNICIAN, "EVAL_TECHNICIAN_USERNAME", "EVAL_TECHNICIAN_PASSWORD", "demo_technician"),
]

# (pallet_number, barcode, item_name, quantity, location)
DEMO_PALLETS = [
    ("DEMO-P001", "8901000000011", "Steel Bolts M8", 500, "B1"),
    ("DEMO-P002", "8901000000028", "Copper Wire Roll", 40, "C2"),
    ("DEMO-P003", "8901000000035", "Packing Boxes", 200, "D3"),
    ("DEMO-P004", "8901000000042", "Hydraulic Oil 5L", 60, "E4"),
    ("DEMO-P005", "8901000000059", "Safety Gloves", 300, "A5"),
    ("DEMO-P006", "8901000000066", "LED Panels", 25, "C5"),
]

# End-of-day occupied count for the previous 6 days (oldest -> newest).
# Fixed values = reproducible. Today's value is computed live by the API.
HISTORY_OCCUPIED = [9, 11, 10, 13, 12, 8]


class Command(BaseCommand):
    help = "Seed demo locations, shuttle, users, pallets and history. Safe to re-run."

    @transaction.atomic
    def handle(self, *args, **options):
        self.seed_locations()
        self.seed_shuttle()
        self.seed_users()
        self.seed_pallets()
        self.seed_history()
        self.stdout.write(self.style.SUCCESS("Demo seed complete."))

    def seed_locations(self):
        for row in ROWS:
            for col in COLUMNS:
                code = f"{col}{row}"
                Location.objects.update_or_create(
                    code=code,
                    defaults={"column": col, "row": row, "is_transfer_point": code == "A1"},
                )

    def seed_shuttle(self):
        Shuttle.objects.get_or_create(
            identifier="SHUTTLE-01",
            defaults={"status": Shuttle.Status.IDLE, "battery_percent": 87},
        )

    def seed_users(self):
        for role, user_env, pass_env, default_username in DEMO_USERS:
            username = os.environ.get(user_env, default_username).strip()
            password = os.environ.get(pass_env)
            if not password:
                self.stdout.write(self.style.WARNING(f"{pass_env} not set, skipping '{username}'"))
                continue

            user, created = User.objects.get_or_create(username=username)
            user.role = role
            user.is_active = True
            user.is_staff = user.is_superuser = role == User.Role.ADMIN
            user.set_password(password)  # stores a hash, never plain text
            user.save()
            self.stdout.write(f"{'Created' if created else 'Updated'} {role}: {username}")

    def seed_pallets(self):
        admin = User.objects.filter(role=User.Role.ADMIN).first()
        for number, barcode, item, qty, code in DEMO_PALLETS:
            location = Location.objects.get(code=code)
            clash = Pallet.objects.filter(status=Pallet.Status.STORED).filter(
                Q(pallet_number=number) | Q(location=location)
            )
            if clash.exists():
                continue  # already there, or cell used by someone else -> don't touch
            pallet = Pallet.objects.create(
                pallet_number=number, barcode=barcode, item_name=item,
                quantity=qty, location=location, loaded_by=admin,
            )
            StockMovement.objects.create(
                action=StockMovement.Action.LOAD, pallet=pallet,
                location=location, performed_by=admin,
            )

    def seed_history(self):
        today = timezone.localdate()
        days = len(HISTORY_OCCUPIED)
        for i, occupied in enumerate(HISTORY_OCCUPIED):
            day = today - timedelta(days=days - i)
            OccupancySnapshot.objects.get_or_create(
                date=day,
                defaults={"occupied": occupied, "free": STORAGE_CAPACITY - occupied},
            )
        record_today_snapshot()