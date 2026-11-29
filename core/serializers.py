import re

from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from .models import Location, OccupancySnapshot, Pallet, Shuttle, StockMovement, User

PALLET_NUMBER_RE = re.compile(r"^[A-Za-z0-9-]{1,50}$")
BARCODE_RE = re.compile(r"^[A-Za-z0-9]{4,64}$")
MAX_QUANTITY = 10000


def check_password(value, user=None):
    if any(ch.isspace() for ch in value):
        raise serializers.ValidationError("Password must not contain whitespace.")
    validate_password(value, user)  # Django's built-in rules (length, common, numeric)
    return value


# ---------- Users ----------

class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "role", "is_active", "date_joined", "last_login"]


class UserCreateSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True)
    # Admin can create only auditors and technicians (brief: "assign auditor or technician roles")
    role = serializers.ChoiceField(choices=[User.Role.AUDITOR, User.Role.TECHNICIAN])

    class Meta:
        model = User
        fields = ["id", "username", "password", "role"]

    def validate_password(self, value):
        return check_password(value)

    def create(self, validated_data):
        password = validated_data.pop("password")
        user = User(**validated_data)
        user.set_password(password)
        user.save()
        return user


class UserUpdateSerializer(serializers.ModelSerializer):
    role = serializers.ChoiceField(choices=[User.Role.AUDITOR, User.Role.TECHNICIAN], required=False)

    class Meta:
        model = User
        fields = ["role", "is_active"]

    def validate(self, attrs):
        target = self.instance
        if target is not None and getattr(target, "role", None) == User.Role.ADMIN:
            # Protects against locking everyone out (no self-demotion, no last-admin removal)
            raise serializers.ValidationError("Admin accounts cannot be changed through this API.")
        return attrs


class PasswordResetSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True)

    def validate_password(self, value):
        return check_password(value, self.context.get("user"))


# ---------- Warehouse ----------

class PalletSerializer(serializers.ModelSerializer):
    location = serializers.CharField(source="location.code", default=None)
    loaded_by = serializers.CharField(source="loaded_by.username", default=None)
    unloaded_by = serializers.CharField(source="unloaded_by.username", default=None)

    class Meta:
        model = Pallet
        fields = [
            "id", "pallet_number", "barcode", "item_name", "quantity", "location",
            "status", "loaded_at", "unloaded_at", "loaded_by", "unloaded_by",
        ]


class LocationSerializer(serializers.ModelSerializer):
    state = serializers.SerializerMethodField()
    pallet = serializers.SerializerMethodField()

    class Meta:
        model = Location
        fields = ["code", "row", "column", "is_transfer_point", "state", "pallet"]

    def _stored_pallet(self, obj):
        # The view prefetches stored pallets into `stored_pallets` to avoid 25 extra queries
        pallets = getattr(obj, "stored_pallets", None)
        if pallets is None:
            pallets = list(obj.pallets.filter(status=Pallet.Status.STORED))
        return pallets[0] if pallets else None

    def get_state(self, obj):
        if obj.is_transfer_point:
            return "transfer"
        return "occupied" if self._stored_pallet(obj) else "free"

    def get_pallet(self, obj):
        pallet = self._stored_pallet(obj)
        return PalletSerializer(pallet).data if pallet else None


class LoadSerializer(serializers.Serializer):
    pallet_number = serializers.CharField(max_length=50)
    barcode = serializers.CharField(max_length=64)
    item_name = serializers.CharField(max_length=120)
    quantity = serializers.IntegerField(min_value=1, max_value=MAX_QUANTITY)
    location = serializers.CharField(max_length=2)

    def validate_pallet_number(self, value):
        value = value.strip().upper()
        if not PALLET_NUMBER_RE.match(value):
            raise serializers.ValidationError("Use letters, digits and hyphens only.")
        return value

    def validate_barcode(self, value):
        value = value.strip()
        if not BARCODE_RE.match(value):
            raise serializers.ValidationError("Barcode must be 4-64 letters or digits.")
        return value

    def validate_item_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Item name is required.")
        return value

    def validate_location(self, value):
        code = value.strip().upper()
        try:
            location = Location.objects.get(code=code)
        except Location.DoesNotExist:
            raise serializers.ValidationError(f"Location {code} does not exist.")
        if location.is_transfer_point:
            raise serializers.ValidationError("A1 is the transfer point and cannot store pallets.")
        return location  # returns the object, the view uses it directly
    # "Is the cell free?" and "Is the pallet number already stored?" are checked in the
    # view inside a locked transaction, so two simultaneous requests cannot both win.


class ShuttleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Shuttle
        fields = ["identifier", "status", "battery_percent", "updated_at"]


class OccupancySnapshotSerializer(serializers.ModelSerializer):
    class Meta:
        model = OccupancySnapshot
        fields = ["date", "occupied", "free"]


class StockMovementSerializer(serializers.ModelSerializer):
    pallet_number = serializers.CharField(source="pallet.pallet_number")
    location = serializers.CharField(source="location.code")
    performed_by = serializers.CharField(source="performed_by.username", default=None)

    class Meta:
        model = StockMovement
        fields = ["id", "action", "pallet_number", "location", "performed_by", "timestamp"]