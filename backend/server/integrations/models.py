from django.db import models
from django.contrib.auth import get_user_model
import uuid

User = get_user_model()

class ImmichIntegration(models.Model):
    server_url = models.CharField(max_length=255)
    api_key = models.CharField(max_length=255)
    user = models.ForeignKey(
        User, on_delete=models.CASCADE)
    copy_locally = models.BooleanField(default=True, help_text="Copy image to local storage, instead of just linking to the remote URL.")
    id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True, primary_key=True)

    def __str__(self):
        return self.user.username + ' - ' + self.server_url
    
class StravaToken(models.Model):
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='strava_tokens')
    access_token = models.CharField(max_length=255)
    refresh_token = models.CharField(max_length=255)
    expires_at = models.BigIntegerField()  # Unix timestamp
    athlete_id = models.BigIntegerField(null=True, blank=True)
    scope = models.CharField(max_length=255, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

class WandererIntegration(models.Model):
    server_url = models.CharField(max_length=255)
    api_key = models.CharField(max_length=512)
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='wanderer_integrations')
    id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True, primary_key=True)

    def __str__(self):
        return self.user.username + ' - ' + self.server_url
    
    class Meta:
        verbose_name = "Wanderer Integration"
        verbose_name_plural = "Wanderer Integrations"


class EndurainIntegration(models.Model):
    AUTH_PASSWORD = 'password'
    AUTH_METHOD_CHOICES = [
        (AUTH_PASSWORD, 'Password'),
    ]

    server_url = models.CharField(max_length=255)
    access_token = models.CharField(max_length=2048)
    refresh_token = models.CharField(max_length=2048)
    access_token_expires_at = models.BigIntegerField()
    refresh_token_expires_at = models.BigIntegerField(null=True, blank=True)
    endurain_user_id = models.BigIntegerField()
    username = models.CharField(max_length=255, blank=True, default='')
    auth_method = models.CharField(max_length=16, choices=AUTH_METHOD_CHOICES, default=AUTH_PASSWORD)
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='endurain_integrations')
    id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True, primary_key=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'{self.user.username} - {self.server_url}'

    class Meta:
        verbose_name = 'Endurain Integration'
        verbose_name_plural = 'Endurain Integrations'

class DawarichIntegration(models.Model):
    server_url = models.CharField(max_length=255)
    api_key = models.CharField(max_length=255)
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='dawarich_integrations')
    id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True, primary_key=True)
    last_scanned_point_at = models.DateTimeField(null=True, blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    last_sync_error = models.TextField(blank=True, default='')
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.user.username + ' - ' + self.server_url

    class Meta:
        verbose_name = 'Dawarich Integration'
        verbose_name_plural = 'Dawarich Integrations'


class DawarichStop(models.Model):
    """One stop detected in Dawarich's raw points, and what the user decided about it."""

    PENDING = 'pending'
    CONFIRMED = 'confirmed'
    SKIPPED = 'skipped'
    IGNORED = 'ignored'
    STATUS_CHOICES = [
        (PENDING, 'Pending'),
        (CONFIRMED, 'Confirmed'),
        (SKIPPED, 'Skipped'),
        (IGNORED, 'Ignored'),
    ]

    id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True, primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='dawarich_stops')
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    latitude = models.FloatField()
    longitude = models.FloatField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=PENDING)
    location_id = models.UUIDField(null=True, blank=True)
    visit_id = models.UUIDField(null=True, blank=True)
    daily_date = models.DateField(
        null=True, blank=True,
        help_text='The local day this stop was created for as a daily place visit.',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'start_at', 'end_at'],
                name='unique_dawarich_stop_per_user_window',
            ),
            models.UniqueConstraint(
                fields=['user', 'location_id', 'daily_date'],
                condition=models.Q(daily_date__isnull=False, location_id__isnull=False),
                name='unique_daily_place_visit_per_day',
            ),
        ]
        indexes = [
            models.Index(fields=['user', 'status'], name='integrations_user_status_idx'),
        ]

    def __str__(self):
        return f'{self.user.username} {self.start_at} - {self.end_at} ({self.status})'


class DawarichIgnoredSpot(models.Model):
    """A place (usually home or work) whose stops should never be proposed again."""

    id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True, primary_key=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='dawarich_ignored_spots')
    latitude = models.FloatField()
    longitude = models.FloatField()
    radius_m = models.FloatField(default=100)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.user.username} ({self.latitude}, {self.longitude}) r={self.radius_m}m'
