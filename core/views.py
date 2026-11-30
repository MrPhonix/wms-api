from datetime import timedelta
from typing import Any, cast

from django.contrib.auth import authenticate
from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.decorators import action, api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from .services import current_occupied, record_today_snapshot
from .models import Location, OccupancySnapshot, Pallet, Shuttle, StockMovement, User
from .permissions import IsAdmin, IsAuditorOrAdmin, IsTechnicianOrAdmin
from .serializers import (
    LoadSerializer, LocationSerializer, PalletSerializer, PasswordResetSerializer,
    ShuttleSerializer, StockMovementSerializer, UserCreateSerializer, UserSerializer,
    UserUpdateSerializer,
)

STORAGE_CAPACITY = 24
STORED = Pallet.Status.STORED


def locations_queryset():
    """All locations with their stored pallet prefetched (2 queries instead of 26)."""
    return Location.objects.prefetch_related(
        Prefetch(
            "pallets",
            queryset=Pallet.objects.filter(status=STORED).select_related("loaded_by", "location"),
            to_attr="stored_pallets",
        )
    )


def location_payload(code):
    return LocationSerializer(locations_queryset().get(code=code)).data


def conflict(message):
    return Response({"detail": message}, status=status.HTTP_409_CONFLICT)


# ---------- Health ----------

@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def health(request):
    return Response({"status": "ok"})


# ---------- Auth ----------

class LoginView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        username = str(request.data.get("username", "")).strip()
        password = str(request.data.get("password", ""))
        user = authenticate(request, username=username, password=password)
        if user is None:  # wrong credentials OR deactivated account
            return Response({"detail": "Invalid username or password."}, status=status.HTTP_401_UNAUTHORIZED)
        token, _ = Token.objects.get_or_create(user=user)
        return Response({"token": token.key, "user": UserSerializer(user).data})


class LogoutView(APIView):
    def post(self, request):
        Token.objects.filter(user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    def get(self, request):
        return Response(UserSerializer(request.user).data)


# ---------- Warehouse map ----------

class LocationListView(APIView):
    def get(self, request):
        return Response(LocationSerializer(locations_queryset(), many=True).data)


class LocationDetailView(APIView):
    def get(self, request, code):
        location = get_object_or_404(locations_queryset(), code=code.upper())
        return Response(LocationSerializer(location).data)


# ---------- Load / Unload ----------

class LoadPalletView(APIView):
    permission_classes = [IsTechnicianOrAdmin]

    def post(self, request):
        serializer = LoadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)  # 400 with per-field errors
        # DRF's stubs do not infer the fields of a plain Serializer's validated_data.
        data = cast(dict[str, Any], serializer.validated_data)

        try:
            with transaction.atomic():
                # Lock the destination row so two loads to the same cell are handled one at a time
                location = Location.objects.select_for_update().get(pk=data["location"].pk)
                if Pallet.objects.filter(location=location, status=STORED).exists():
                    return conflict(f"Location {location.code} is already occupied.")
                if Pallet.objects.filter(pallet_number=data["pallet_number"], status=STORED).exists():
                    return conflict(f"Pallet {data['pallet_number']} is already stored in the warehouse.")

                pallet = Pallet.objects.create(
                    pallet_number=data["pallet_number"], barcode=data["barcode"],
                    item_name=data["item_name"], quantity=data["quantity"],
                    location=location, loaded_by=request.user,
                )
                StockMovement.objects.create(
                    action=StockMovement.Action.LOAD, pallet=pallet,
                    location=location, performed_by=request.user,
                    
                )
                record_today_snapshot()
        except IntegrityError:
            # Database constraint caught a race that slipped past the checks above
            return conflict("The location or pallet number was taken by another operation. Refresh and try again.")

        return Response(
            {"detail": f"Pallet {pallet.pallet_number} loaded into {location.code}.",
             "location": location_payload(location.code)},
            status=status.HTTP_201_CREATED,
        )


class UnloadView(APIView):
    permission_classes = [IsTechnicianOrAdmin]

    def post(self, request, code):
        code = code.upper()
        with transaction.atomic():
            location = get_object_or_404(Location.objects.select_for_update(), code=code)
            if location.is_transfer_point:
                return Response({"detail": "A1 is the transfer point; nothing is stored there."},
                                status=status.HTTP_400_BAD_REQUEST)
            pallet = Pallet.objects.select_for_update().filter(location=location, status=STORED).first()
            if pallet is None:
                return conflict(f"Location {code} is already empty.")

            # Keep the record for audit history instead of deleting it
            pallet.status = Pallet.Status.UNLOADED
            pallet.location = None
            pallet.unloaded_at = timezone.now()
            pallet.unloaded_by = request.user
            pallet.save()
            StockMovement.objects.create(
                action=StockMovement.Action.UNLOAD, pallet=pallet,
                location=location, performed_by=request.user,
            )
            record_today_snapshot()

        return Response({
            "detail": f"Pallet {pallet.pallet_number} unloaded from {code} via A1.",
            "location": location_payload(code),
            "pallet": PalletSerializer(pallet).data,
        })


class PalletListView(APIView):
    def get(self, request):
        qs = Pallet.objects.select_related("location", "loaded_by", "unloaded_by").order_by("-loaded_at")
        pallet_status = request.query_params.get("status", STORED)
        if pallet_status != "all":
            qs = qs.filter(status=pallet_status)
        search = request.query_params.get("q", "").strip()
        if search:
            qs = qs.filter(
                Q(pallet_number__icontains=search) | Q(barcode__icontains=search) | Q(item_name__icontains=search)
            )
        return Response(PalletSerializer(qs[:200], many=True).data)


# ---------- Shuttle ----------

class ShuttleView(APIView):
    def get(self, request):
        shuttle = Shuttle.objects.order_by("id").first()
        if shuttle is None:
            return Response({"detail": "No shuttle configured."}, status=status.HTTP_404_NOT_FOUND)
        return Response(ShuttleSerializer(shuttle).data)


# ---------- Dashboard ----------

class DashboardStatsView(APIView):
    permission_classes = [IsAuditorOrAdmin]

    def get(self, request):
        stored = Pallet.objects.filter(status=STORED)
        occupied = stored.count()
        recent = StockMovement.objects.select_related("pallet", "location", "performed_by")[:10]
        return Response({
            "capacity": STORAGE_CAPACITY,
            "occupied": occupied,
            "free": STORAGE_CAPACITY - occupied,
            "occupancy_percent": round(occupied * 100 / STORAGE_CAPACITY, 1),
            "total_quantity": stored.aggregate(total=Sum("quantity"))["total"] or 0,
            "recent_movements": StockMovementSerializer(recent, many=True).data,
        })


class DashboardHistoryView(APIView):
    permission_classes = [IsAuditorOrAdmin]

    def get(self, request):
        today = timezone.localdate()
        start = today - timedelta(days=6)
        snapshots = {s.date: s for s in OccupancySnapshot.objects.filter(date__gte=start, date__lt=today)}
        last_known = OccupancySnapshot.objects.filter(date__lt=start).order_by("-date").first()
        live = current_occupied()

        days = []
        for i in range(7):
            day = start + timedelta(days=i)
            if day == today:
                days.append({"date": day, "occupied": live, "free": STORAGE_CAPACITY - live, "source": "live"})
                continue
            snap = snapshots.get(day)
            if snap:
                last_known = snap
                days.append({"date": day, "occupied": snap.occupied, "free": snap.free, "source": "snapshot"})
            elif last_known:
                # No load/unload that day, so occupancy did not change
                days.append({"date": day, "occupied": last_known.occupied, "free": last_known.free,
                             "source": "carried"})
            else:
                days.append({"date": day, "occupied": None, "free": None, "source": "missing"})

        return Response({
            "definition": "Each bar is the end-of-day occupied/free storage count. Load and unload update "
                          "the day's snapshot; days with no movements carry the previous value forward. "
                          "Today is the live count.",
            "days": days,
        })


# ---------- User administration ----------

class UserViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.RetrieveModelMixin,
                  mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    permission_classes = [IsAdmin]
    queryset = User.objects.order_by("username")
    http_method_names = ["get", "post", "patch", "delete"]

    def get_serializer_class(self) -> Any:
        if self.action == "create":
            return UserCreateSerializer
        if self.action == "partial_update":
            return UserUpdateSerializer
        return UserSerializer

    def perform_update(self, serializer):
        user = serializer.save()
        if not user.is_active:
            Token.objects.filter(user=user).delete()  # deactivated users are logged out immediately

    def destroy(self, request, *args, **kwargs):
        """Remove access = deactivate (soft delete), so audit history keeps the username."""
        user = self.get_object()
        if user.role == User.Role.ADMIN:
            return Response({"detail": "Admin accounts cannot be removed through this API."},
                            status=status.HTTP_400_BAD_REQUEST)
        user.is_active = False
        user.save(update_fields=["is_active"])
        Token.objects.filter(user=user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"], url_path="reset-password")
    def reset_password(self, request, pk=None):
        user = self.get_object()
        serializer = PasswordResetSerializer(data=request.data, context={"user": user})
        serializer.is_valid(raise_exception=True)
        user.set_password(serializer.validated_data["password"])
        user.save(update_fields=["password"])
        Token.objects.filter(user=user).delete()  # old sessions stop working
        return Response({"detail": f"Password reset for {user.username}."})
