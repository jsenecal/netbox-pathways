"""Plugin forms drop their quick-add buttons when shown in a quick-add modal.

NetBox renders a quick-add form with the ``quickadd`` prefix into the one
shared modal. A quick-add button inside it would load a second form over the
first and throw away what the user typed (issue #198).
"""

import pytest

from netbox_pathways.forms import (
    ConduitJunctionForm,
    PathwayForm,
    PathwayLocationForm,
    SiteGeometryForm,
    StructureForm,
)

FORMS = [
    (StructureForm, {}, {"site", "location", "tenant", "installed_by"}),
    (
        PathwayForm,
        {"initial": {"pathway_type": "conduit"}},
        {"start_structure", "end_structure", "start_location", "end_location", "tenant", "installed_by"},
    ),
    (ConduitJunctionForm, {}, {"towards_structure"}),
    (PathwayLocationForm, {}, {"site", "location"}),
    (SiteGeometryForm, {}, {"site", "structure"}),
]


def _quick_add_fields(form):
    return {name for name in form.fields if hasattr(form[name].field.widget, "quick_add_context")}


@pytest.mark.django_db
@pytest.mark.parametrize(("form_class", "kwargs", "expected"), FORMS)
def test_quick_add_offered_on_a_full_page_form(form_class, kwargs, expected):
    assert _quick_add_fields(form_class(**kwargs)) == expected


@pytest.mark.django_db
@pytest.mark.parametrize(("form_class", "kwargs", "expected"), FORMS)
def test_no_nested_quick_add_inside_a_quick_add_modal(form_class, kwargs, expected):
    assert _quick_add_fields(form_class(prefix="quickadd", **kwargs)) == set()
