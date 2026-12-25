"""Dawarich integration views: connect, review detected stops, confirm choices."""

import logging
from datetime import date

from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.exceptions import APIError
from core.serializers import validated
from integrations.errors import IntegrationError
from integrations.models import DawarichIntegration, DawarichStop
from integrations.serializers import DawarichIntegrationSerializer
from integrations.services.dawarich import (
    CHOICES,
    DawarichClient,
    StopConfirmError,
    StopDuplicateError,
    candidates_response,
    clamp_radius,
    confirm_all_preselected,
    confirm_stop,
    day_entries,
    list_pending_stops,
    parse_limit,
    sync_integration,
    validate_dawarich_connection,
)

logger = logging.getLogger(__name__)

_NOT_CONNECTED = OpenApiResponse(description='You have not connected Dawarich (`dawarich.not_connected`).')
_CHECK_FAILED = OpenApiResponse(description='The server could not be reached with these details '
                                '(`dawarich.connection_failed`).')
DAY_PARAM = OpenApiParameter('day', date, OpenApiParameter.PATH, description='The local day, like 2026-12-19.')
STOP_ID_PARAM = OpenApiParameter('stop_id', str, OpenApiParameter.PATH, description='The detected stop id.')


class DawarichConfirmSerializer(serializers.Serializer):
    choice = serializers.ChoiceField(choices=[(choice, choice) for choice in CHOICES])
    location_id = serializers.UUIDField(required=False, help_text='For `location`: the existing place.')
    place_id = serializers.CharField(required=False, help_text='For `local`: the LocalPlace id.')
    name = serializers.CharField(required=False, help_text='For `new`: the place name at the stop.')
    create_anyway = serializers.BooleanField(
        required=False, default=False,
        help_text='For `new`: create the place even when a similar one exists nearby.',
    )
    radius_m = serializers.FloatField(required=False, min_value=1, max_value=5000,
                                      help_text='For `ignore`: how wide the ignored spot is.')
    timezone = serializers.CharField(required=False, help_text='Defaults to America/Chicago.')


class DawarichDayEntrySerializer(serializers.Serializer):
    key = serializers.CharField(help_text='Unique within the day.')
    status = serializers.ChoiceField(
        choices=['visited', 'pending', 'skipped', 'ignored'],
        help_text='`visited` is a visit; the others are Dawarich stops that did not become one.',
    )
    stop_id = serializers.UUIDField(allow_null=True)
    location_id = serializers.UUIDField(allow_null=True)
    name = serializers.CharField(allow_blank=True, help_text='The visited place; blank for a stop.')
    start_at = serializers.DateTimeField()
    end_at = serializers.DateTimeField(allow_null=True)
    all_day = serializers.BooleanField()
    latitude = serializers.FloatField(allow_null=True)
    longitude = serializers.FloatField(allow_null=True)


class DawarichDaySerializer(serializers.Serializer):
    date = serializers.DateField()
    entries = DawarichDayEntrySerializer(many=True)


class DawarichViewSet(viewsets.GenericViewSet):
    """
    Your connection to Dawarich, for turning its location history into visits.

    Routed as a singleton. The API key is never returned.
    """

    openapi_tags = ['Integrations']
    queryset = DawarichIntegration.objects.none()
    serializer_class = DawarichIntegrationSerializer
    client_class = DawarichClient

    def make_client(self, integration):
        return self.client_class(integration.server_url, integration.api_key)

    def get_integration(self):
        integration = DawarichIntegration.objects.filter(user=self.request.user).first()
        if integration is None:
            raise APIError('Connect Dawarich first.', code='dawarich.not_connected', status=status.HTTP_404_NOT_FOUND)
        return integration

    def get_stop(self, stop_id):
        stop = DawarichStop.objects.filter(pk=stop_id, user=self.request.user).first()
        if stop is None:
            raise APIError('Stop not found.', code='not_found', status=status.HTTP_404_NOT_FOUND)
        return stop

    @staticmethod
    def _checked_url(server_url, api_key):
        try:
            return validate_dawarich_connection(server_url, api_key)
        except IntegrationError as exc:
            logger.warning('Dawarich connection check failed: %s', exc.user_message)
            raise APIError(exc.user_message, code='dawarich.connection_failed')

    @extend_schema(responses={200: DawarichIntegrationSerializer, 404: _NOT_CONNECTED})
    def retrieve(self, request):
        """Get your Dawarich connection"""
        return Response(self.get_serializer(self.get_integration()).data)

    @extend_schema(
        request=DawarichIntegrationSerializer,
        responses={201: DawarichIntegrationSerializer, 400: _CHECK_FAILED,
                   409: OpenApiResponse(description='Already connected. Use PATCH.')},
    )
    def create(self, request):
        """
        Connect Dawarich

        Paste your existing Dawarich API key: Dawarich has one key per user and generating a
        new one stops the phone's uploads. The address and key are checked before saving.
        """
        if DawarichIntegration.objects.filter(user=request.user).exists():
            raise APIError('Dawarich is already connected. Change it instead.', code='conflict', status=409)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        api_key = (serializer.validated_data.get('api_key') or '').strip()
        if not api_key:
            raise serializers.ValidationError({'api_key': ['This field is required.']})
        server_url = self._checked_url(serializer.validated_data['server_url'], api_key)
        integration = DawarichIntegration.objects.create(user=request.user, server_url=server_url, api_key=api_key)
        return Response(self.get_serializer(integration).data, status=status.HTTP_201_CREATED)

    @extend_schema(
        request=DawarichIntegrationSerializer,
        responses={200: DawarichIntegrationSerializer, 400: _CHECK_FAILED, 404: _NOT_CONNECTED},
    )
    def partial_update(self, request):
        """Change your Dawarich connection; leave out `api_key` to keep the current one."""
        integration = self.get_integration()
        serializer = self.get_serializer(integration, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        api_key = (serializer.validated_data.get('api_key') or '').strip() or integration.api_key
        integration.server_url = self._checked_url(
            serializer.validated_data.get('server_url', integration.server_url), api_key
        )
        integration.api_key = api_key
        integration.save(update_fields=['server_url', 'api_key', 'updated_at'])
        return Response(self.get_serializer(integration).data)

    @extend_schema(responses={204: OpenApiResponse(description='Disconnected.'), 404: _NOT_CONNECTED})
    def destroy(self, request):
        """Disconnect Dawarich"""
        self.get_integration().delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        responses={
            200: OpenApiResponse({'type': 'object'}, description='Pending stops, each with its best guess, a '
                                 'candidate place or null.'),
            404: _NOT_CONNECTED,
            502: OpenApiResponse(description='Dawarich failed (`dawarich.upstream_error`).'),
        },
    )
    @action(detail=False, methods=['get'], url_path='stops')
    def stops(self, request):
        """List the pending review queue from the last sync."""
        integration = self.get_integration()
        radius = clamp_radius(request.query_params.get('radius'))
        return Response({
            'stops': list_pending_stops(request.user, radius),
            'last_synced_at': integration.last_synced_at.isoformat() if integration.last_synced_at else None,
            'last_sync_error': integration.last_sync_error or '',
        })

    @extend_schema(
        responses={
            200: OpenApiResponse({'type': 'object'}, description='What the sync read and queued.'),
            404: _NOT_CONNECTED,
            502: OpenApiResponse(description='Dawarich failed (`dawarich.upstream_error`).'),
        },
    )
    @action(detail=False, methods=['post'], url_path='sync')
    def sync_now(self, request):
        """Sync with Dawarich now: read new points and queue any stops that have closed."""
        integration = self.get_integration()
        try:
            client = self.make_client(integration)
        except IntegrationError as exc:
            integration.last_sync_error = exc.user_message
            integration.save(update_fields=['last_sync_error', 'updated_at'])
            raise APIError(exc.user_message, code='dawarich.upstream_error', status=502)
        result = sync_integration(integration, client)
        if result.error:
            raise APIError(result.error, code='dawarich.upstream_error', status=502)
        integration.refresh_from_db(fields=['last_synced_at', 'last_sync_error'])
        return Response({
            'scanned_points': result.scanned_points,
            'new_stops': result.new_stops,
            'new_visits': result.new_visits,
            'last_synced_at': integration.last_synced_at.isoformat() if integration.last_synced_at else None,
            'last_sync_error': integration.last_sync_error or '',
        })

    @extend_schema(
        parameters=[DAY_PARAM],
        responses={200: DawarichDaySerializer, 400: OpenApiResponse(description='Not a date.')},
    )
    @action(detail=False, methods=['get'], url_path=r'days/(?P<day>[^/.]+)')
    def day(self, request, day=None):
        """
        List what is already known about one day

        Your visits on that local day and the Dawarich stops that did not become one, in time
        order. Dawarich itself is not asked.
        """
        try:
            parsed = date.fromisoformat(day)
        except ValueError:
            raise APIError('Use a date like 2026-12-19.', code='invalid', status=status.HTTP_400_BAD_REQUEST)
        entries = day_entries(request.user, parsed)
        return Response(DawarichDaySerializer({'date': parsed, 'entries': entries}).data)

    @extend_schema(
        parameters=[STOP_ID_PARAM],
        responses={200: OpenApiResponse({'type': 'object'}, description='`candidates` near the stop or search '
                                 'matches, the best `guess`, and whether `limit` left places out (`has_more`).')},
    )
    @action(detail=False, methods=['get'], url_path=r'stops/(?P<stop_id>[^/.]+)/candidates')
    def stop_candidates(self, request, stop_id=None):
        """
        List candidate places for one stop

        `radius` widens the list and `q` searches by name. In a dense city a circle holds
        thousands of places: `limit` answers sooner with only that many of the closest.
        """
        stop = self.get_stop(stop_id)
        radius = clamp_radius(request.query_params.get('radius'))
        query = (request.query_params.get('q') or '').strip() or None
        limit = parse_limit(request.query_params.get('limit'))
        return Response(candidates_response(request.user, stop, radius_m=radius, query=query, limit=limit))

    @extend_schema(
        parameters=[STOP_ID_PARAM],
        request=DawarichConfirmSerializer,
        responses={200: OpenApiResponse({'type': 'object'}, description='The confirmed stop, its place and visit.')},
    )
    @action(detail=False, methods=['post'], url_path=r'stops/(?P<stop_id>[^/.]+)/confirm')
    def stop_confirm(self, request, stop_id=None):
        """Confirm, skip, ignore, or create a new place for one stop."""
        stop = self.get_stop(stop_id)
        data = validated(DawarichConfirmSerializer, request.data)
        try:
            result = confirm_stop(
                request.user,
                stop,
                data['choice'],
                location_id=data.get('location_id'),
                place_id=data.get('place_id'),
                name=data.get('name'),
                radius_m=data.get('radius_m'),
                timezone=data.get('timezone'),
                create_anyway=data.get('create_anyway', False),
            )
        except StopDuplicateError as exc:
            return Response(
                {
                    'detail': exc.message,
                    'code': 'duplicate_location',
                    'duplicate': exc.duplicate.to_dict(),
                },
                status=status.HTTP_409_CONFLICT,
            )
        except StopConfirmError as exc:
            raise APIError(exc.message, code=exc.code, status=exc.status)
        return Response({
            'stop_id': str(result.stop.id),
            'status': result.stop.status,
            'location': {'id': str(result.location.id), 'name': result.location.name} if result.location else None,
            'visit': {
                'id': str(result.visit.id),
                'start_date': result.visit.start_date.isoformat() if result.visit.start_date else None,
                'end_date': result.visit.end_date.isoformat() if result.visit.end_date else None,
                'timezone': result.visit.timezone,
            } if result.visit else None,
            'location_created': result.location_created,
        })

    @extend_schema(
        responses={200: OpenApiResponse({'type': 'object'}, description='How many stops were confirmed.')},
    )
    @action(detail=False, methods=['post'], url_path='stops/confirm-all')
    def confirm_all(self, request):
        """Confirm every pending stop that has a preselected candidate."""
        radius = clamp_radius(request.data.get('radius') if isinstance(request.data, dict) else None)
        return Response(confirm_all_preselected(request.user, radius))
