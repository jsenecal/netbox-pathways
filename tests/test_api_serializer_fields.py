"""Every model serializer names the standard fields its base class declares.

DRF silently drops an inherited declared field that ``Meta.fields`` does not
name, so an omission is invisible: reads lack the field and writes are ignored.
"""

import inspect

import pytest
from core.models import ObjectType
from django.urls import reverse
from extras.models import CustomField
from netbox.api.serializers import NetBoxModelSerializer

from netbox_pathways.api import serializers
from netbox_pathways.models import Structure
from tests.helpers import make_pole
from tests.request_helpers import api_client_for

MODEL_SERIALIZERS = [
    cls
    for _, cls in inspect.getmembers(serializers, inspect.isclass)
    if issubclass(cls, NetBoxModelSerializer) and cls.__module__ == serializers.__name__
]


@pytest.mark.parametrize("serializer", MODEL_SERIALIZERS, ids=lambda s: s.__name__)
def test_serializer_exposes_custom_fields(serializer):
    """Regression for issue #214."""
    assert "custom_fields" in serializer.Meta.fields


@pytest.mark.parametrize("serializer", MODEL_SERIALIZERS, ids=lambda s: s.__name__)
def test_brief_fields_are_all_exposed(serializer):
    """A brief field missing from ``Meta.fields`` is silently left out of nested representations."""
    assert set(serializer.Meta.brief_fields) <= set(serializer.Meta.fields)


def test_api_writes_and_returns_custom_fields(admin_user):
    """Regression for issue #214: the value was accepted and discarded."""
    custom_field = CustomField.objects.create(name="asset_tag", type="text")
    custom_field.object_types.set([ObjectType.objects.get_for_model(Structure)])
    pole = make_pole("CF-P1", 0, 0)

    response = api_client_for(admin_user).patch(
        reverse("plugins-api:netbox_pathways-api:structure-detail", args=[pole.pk]),
        {"custom_fields": {"asset_tag": "A-1"}},
        format="json",
    )

    assert response.status_code == 200, response.data
    assert response.data["custom_fields"] == {"asset_tag": "A-1"}
    pole.refresh_from_db()
    assert pole.custom_field_data == {"asset_tag": "A-1"}
