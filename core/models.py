from django.contrib.auth.models import AbstractUser
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        AUDITOR = "auditor", "Auditor"
        TECHNICIAN = "technician", "Technician"

    role = models.CharField(max_length=20, choices=Role.choices, default=Role.TECHNICIAN)


class Location(models.Model):
    code = models.CharField(max_length=2, unique=True)  
    column = models.CharField(max_length=1)            
    row = models.PositiveSmallIntegerField()             
    is_transfer_point = models.BooleanField(default=False)

    class Meta:
        ordering = ["row", "column"]

    def __str__(self):
        return self.code


class Pallet(models.Model):
    class Status(models.TextChoices):
        STORED = "stored", "Stored"
        UNLOADED = "unloaded", "Unloaded"

    pallet_number = models.CharField(max_length=50)
    barcode = models.CharField(max_length=64)
    item_name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    location = models.ForeignKey(
        Location, null=True, blank=True, on_delete=models.PROTECT, related_name="pallets"
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.STORED)
    loaded_at = models.DateTimeField(auto_now_add=True)
    unloaded_at = models.DateTimeField(null=True, blank=True)
    loaded_by = models.ForeignKey(
        User, null=True, on_delete=models.SET_NULL, related_name="pallets_loaded"
    )
    unloaded_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="pallets_unloaded"
    )

    class Meta:
        constraints = [
           
            models.UniqueConstraint(
                fields=["location"], condition=Q(status="stored"),
                name="one_stored_pallet_per_location",
            ),
           
            models.UniqueConstraint(
                fields=["pallet_number"], condition=Q(status="stored"),
                name="unique_stored_pallet_number",
            ),
        ]

    def __str__(self):
        return f"{self.pallet_number} @ {self.location}"


class Shuttle(models.Model):
    class Status(models.TextChoices):
        IDLE = "idle", "Idle"
        BUSY = "busy", "Busy"
        CHARGING = "charging", "Charging"
        ERROR = "error", "Error"

    identifier = models.CharField(max_length=30, unique=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.IDLE)
    battery_percent = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    updated_at = models.DateTimeField(auto_now=True)


class OccupancySnapshot(models.Model):
    date = models.DateField(unique=True)
    occupied = models.PositiveSmallIntegerField()
    free = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["date"]


class StockMovement(models.Model):
    class Action(models.TextChoices):
        LOAD = "load", "Load"
        UNLOAD = "unload", "Unload"

    action = models.CharField(max_length=10, choices=Action.choices)
    pallet = models.ForeignKey(Pallet, on_delete=models.CASCADE, related_name="movements")
    location = models.ForeignKey(Location, on_delete=models.PROTECT)
    performed_by = models.ForeignKey(User, null=True, on_delete=models.SET_NULL)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-timestamp"]