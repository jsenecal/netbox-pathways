"""Submitting a bulk edit form untouched must not change any object.

A browser submits the first option of a select nobody touched, and NetBox
writes any submitted value to every selected object, so each choice field has
to lead with a blank option.

Regression for issue #231.
"""

import inspect

import pytest
from django import forms as django_forms
from netbox.forms import NetBoxModelBulkEditForm

from netbox_pathways import forms

BULK_EDIT_FORMS = [
    cls
    for _, cls in inspect.getmembers(forms, inspect.isclass)
    if issubclass(cls, NetBoxModelBulkEditForm) and cls.__module__ == forms.__name__
]


@pytest.mark.parametrize("form", BULK_EDIT_FORMS, ids=lambda f: f.__name__)
def test_choice_fields_default_to_blank(form):
    preselected = [
        name
        for name, field in form.base_fields.items()
        if type(field) is django_forms.ChoiceField and next(iter(field.choices))[0] not in (None, "")
    ]

    assert preselected == []


def test_structure_type_can_be_cleared():
    """The model allows a blank type, so bulk edit offers "Set null" for it."""
    assert "structure_type" in forms.StructureBulkEditForm.nullable_fields
