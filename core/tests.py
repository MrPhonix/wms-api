from io import StringIO
from typing import Any
from datetime import timedelta

from django.utils import timezone

from .models import Location, OccupancySnapshot, Pallet, User
from django.core.management import call_command
from rest_framework.test import APITestCase

from .models import Location, Pallet, User

PASSWORD = "Test-Pass-12345"


class WarehouseApiTests(APITestCase):
    # Django's test stubs type this as Client, but DRF supplies APIClient here.
    client: Any

    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo", stdout=StringIO())  # locations, shuttle, demo pallets, history
        cls.admin = User.objects.create_user("t_admin", password=PASSWORD, role=User.Role.ADMIN)
        cls.auditor = User.objects.create_user("t_auditor", password=PASSWORD, role=User.Role.AUDITOR)
        cls.tech = User.objects.create_user("t_tech", password=PASSWORD, role=User.Role.TECHNICIAN)

    def as_user(self, user):
        self.client.force_authenticate(user=user)

    def load(self, location="B2", number="TEST-001"):
        return self.client.post("/api/pallets/load/", {
            "pallet_number": number, "barcode": "12345678",
            "item_name": "Test item", "quantity": 10, "location": location,
        }, format="json")

    # --- basics ---
    def test_health_needs_no_auth(self):
        self.assertEqual(self.client.get("/health/").status_code, 200)

    def test_api_requires_login(self):
        self.assertEqual(self.client.get("/api/locations/").status_code, 401)

    def test_login_returns_token_and_role(self):
        res = self.client.post("/api/auth/login/", {"username": "t_tech", "password": PASSWORD}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertIn("token", res.data)
        self.assertEqual(res.data["user"]["role"], "technician")

    def test_map_has_25_cells_and_a1_is_transfer(self):
        self.as_user(self.auditor)
        cells = self.client.get("/api/locations/").data
        self.assertEqual(len(cells), 25)
        a1 = next(c for c in cells if c["code"] == "A1")
        self.assertEqual(a1["state"], "transfer")

    # --- load ---
    def test_technician_can_load_into_free_cell(self):
        self.as_user(self.tech)
        res = self.load("B2")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data["location"]["state"], "occupied")

    def test_load_into_occupied_cell_is_conflict(self):
        self.as_user(self.tech)
        self.assertEqual(self.load("B1").status_code, 409)  # B1 holds DEMO-P001

    def test_load_into_a1_is_rejected(self):
        self.as_user(self.tech)
        self.assertEqual(self.load("A1").status_code, 400)

    def test_duplicate_stored_pallet_number_is_conflict(self):
        self.as_user(self.tech)
        self.assertEqual(self.load("B2", number="DEMO-P001").status_code, 409)

    def test_auditor_cannot_load(self):
        self.as_user(self.auditor)
        self.assertEqual(self.load("B2").status_code, 403)

    # --- unload ---
    def test_unload_frees_cell_and_keeps_history(self):
        self.as_user(self.tech)
        res = self.client.post("/api/locations/B1/unload/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["location"]["state"], "free")
        self.assertTrue(Pallet.objects.filter(pallet_number="DEMO-P001", status="unloaded").exists())
        # Second unload of the same (now empty) cell
        self.assertEqual(self.client.post("/api/locations/B1/unload/").status_code, 409)

    # --- dashboard ---
    def test_dashboard_for_auditor_not_technician(self):
        self.as_user(self.auditor)
        self.assertEqual(self.client.get("/api/dashboard/stats/").status_code, 200)
        self.as_user(self.tech)
        self.assertEqual(self.client.get("/api/dashboard/stats/").status_code, 403)

    def test_history_has_7_days_with_live_today(self):
        self.as_user(self.auditor)
        days = self.client.get("/api/dashboard/history/").data["days"]
        self.assertEqual(len(days), 7)
        self.assertEqual(days[-1]["source"], "live")

    # --- users ---
    def test_admin_creates_user_and_deactivation_revokes_token(self):
        self.as_user(self.admin)
        res = self.client.post("/api/users/", {"username": "new_tech", "password": PASSWORD,
                                               "role": "technician"}, format="json")
        self.assertEqual(res.status_code, 201)
        user_id = res.data["id"]

        self.client.force_authenticate(user=None)
        token = self.client.post("/api/auth/login/", {"username": "new_tech", "password": PASSWORD},
                                 format="json").data["token"]

        self.as_user(self.admin)
        self.assertEqual(self.client.delete(f"/api/users/{user_id}/").status_code, 204)

        self.client.force_authenticate(user=None)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token}")
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)

    def test_admin_accounts_are_protected(self):
        self.as_user(self.admin)
        res = self.client.patch(f"/api/users/{self.admin.pk}/", {"role": "auditor"}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_non_admin_cannot_manage_users(self):
        self.as_user(self.tech)
        self.assertEqual(self.client.get("/api/users/").status_code, 403)
    def test_day_without_snapshot_carries_previous_value(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        OccupancySnapshot.objects.filter(date=yesterday).delete()
        self.as_user(self.auditor)
        days = self.client.get("/api/dashboard/history/").data["days"]
        self.assertEqual(days[-2]["source"], "carried")
        self.assertEqual(days[-2]["occupied"], days[-3]["occupied"])

    def test_load_updates_today_snapshot(self):
        self.as_user(self.tech)
        self.load("B2")
        snap = OccupancySnapshot.objects.get(date=timezone.localdate())
        self.assertEqual(snap.occupied, Pallet.objects.filter(status="stored").count())