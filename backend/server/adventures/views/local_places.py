"""Reading the server's own places table for the map: search outward, and one place's details."""

from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from adventures.models import LocalPlace
from adventures.serializers.places import PlaceSearchResultSerializer
from adventures.services.places import local_source
from adventures.services.places.search import parse_near
from adventures.services.places.step_search import search_step
from core.serializers import validated


class NearFirstQuerySerializer(serializers.Serializer):
    q = serializers.CharField(help_text='What to look for in place names.')
    near = serializers.CharField(help_text='The map centre, as `lat,lon`.')
    view = serializers.CharField(
        required=False, allow_blank=True,
        help_text='What the map shows, as `west,south,east,north`. It is searched before anything else.',
    )
    step = serializers.IntegerField(
        required=False, default=0, min_value=0, help_text='`next_step` of the previous answer; 0 starts at the view.'
    )

    def validate_near(self, value):
        point = parse_near(value)
        if point is None:
            raise serializers.ValidationError('Use `lat,lon`.')
        return point

    def validate_view(self, value):
        if not value:
            return None
        try:
            west, south, east, north = (float(part) for part in value.split(','))
        except ValueError:
            raise serializers.ValidationError('Use `west,south,east,north`.')
        if not (-90 <= south < north <= 90 and west < east):
            raise serializers.ValidationError('Use `west,south,east,north`.')
        return west, south, east, north


class NearFirstResponseSerializer(serializers.Serializer):
    results = PlaceSearchResultSerializer(many=True)
    next_step = serializers.IntegerField(
        allow_null=True, help_text='Ask again with this `step` for matches farther out; null when there is no more.'
    )


class LocalPlaceQuerySerializer(serializers.Serializer):
    id = serializers.CharField(help_text='The place id the map tiles carry.')


class LocalPlaceSerializer(serializers.ModelSerializer):
    class Meta:
        model = LocalPlace
        fields = [
            'place_id', 'name', 'category', 'category_group', 'layer', 'address', 'website', 'phone',
            'opening_hours', 'cuisine', 'wheelchair', 'source', 'unverified', 'latitude', 'longitude',
        ]
        read_only_fields = fields


class LocalPlacesMixin:
    """The `/api/places/` actions that only ever read ``LocalPlace``, so no provider throttle applies."""

    @extend_schema(parameters=[NearFirstQuerySerializer], responses=NearFirstResponseSerializer)
    @action(detail=False, methods=['get'], url_path='search-outward', throttle_classes=[])
    def search_outward(self, request):
        """
        Search for places, nearest area first

        Finds places by name in what the map shows, then in growing rings around it. Each answer
        covers only ground the earlier ones did not. Reads the local places dataset alone: with no
        results, use `GET /api/places/search/`, which also asks the map providers.
        """
        params = validated(NearFirstQuerySerializer, request.query_params)
        found = search_step(params['q'], params['near'], params.get('view'), params['step'])
        return Response({'results': found.results, 'next_step': found.next_step})

    @extend_schema(
        parameters=[LocalPlaceQuerySerializer],
        responses={200: LocalPlaceSerializer, 404: OpenApiResponse(description='Nothing was found (`not_found`).')},
    )
    @action(detail=False, methods=['get'], url_path='local', throttle_classes=[])
    def local(self, request):
        """
        Get a place from the local dataset

        The address, opening hours and contact details of a place drawn on the map.
        """
        params = validated(LocalPlaceQuerySerializer, request.query_params)
        place = LocalPlace.objects.filter(place_id=params['id']).first() if local_source.enabled() else None
        if place is None:
            raise NotFound('No such place.')
        return Response(LocalPlaceSerializer(place).data)
