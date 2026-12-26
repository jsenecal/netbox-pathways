"""Columns showing a pathway or junction sort by what the cell shows.

The cell renders ``str(record)`` -- the label, or ``#<pk>`` without one -- so
sorting goes by label, then by ID among unlabelled records, which come first.

Regression for issue #226.
"""

import pytest
from dcim.models import Site
from django.core.exceptions import FieldDoesNotExist

from netbox_pathways import tables
from netbox_pathways.models import ConduitJunction, Pathway, PathwayLocation
from tests.helpers import make_conduit, make_pole

LABELLED = (Pathway, ConduitJunction)

RELATION_COLUMNS = []
for table in vars(tables).values():
    if getattr(table, "__module__", None) != tables.__name__ or not hasattr(table, "base_columns"):
        continue
    for name in table.base_columns:
        try:
            field = table._meta.model._meta.get_field(name)
        except FieldDoesNotExist:
            continue
        if field.many_to_one and field.related_model in LABELLED:
            RELATION_COLUMNS.append((table, name))


@pytest.fixture
def site(db):
    return Site.objects.create(name="Ordering", slug="ordering")


def _ordered(table, column):
    return [row.record for row in table(table._meta.model.objects.all(), order_by=column).rows]


@pytest.fixture
def conduits(db):
    """Created so that ID order differs from label order."""
    return [make_conduit([(0, 0), (10, 0)], label=label) for label in ("B", "", "A", "")]


def test_pathway_column_sorts_by_label_then_id(conduits):
    b, first_blank, a, second_blank = conduits

    assert _ordered(tables.PathwayTable, "pathway") == [first_blank, second_blank, a, b]
    assert _ordered(tables.PathwayTable, "-pathway") == [b, a, second_blank, first_blank]


def test_junction_column_sorts_by_label_then_id(conduits):
    trunk, branch = conduits[:2]
    facing = make_pole("Ordering-P1", 0, 0)
    b, blank, a = (
        ConduitJunction.objects.create(
            label=label,
            trunk_conduit=trunk,
            branch_conduit=branch,
            towards_structure=facing,
            position_on_trunk=position,
        )
        for label, position in (("B", 0.1), ("", 0.2), ("A", 0.3))
    )

    assert _ordered(tables.ConduitJunctionTable, "junction") == [blank, a, b]


def test_related_pathway_column_sorts_by_label_then_id(conduits, site):
    locations = [PathwayLocation.objects.create(pathway=conduit, site=site) for conduit in conduits]
    b, first_blank, a, second_blank = locations

    assert _ordered(tables.PathwayLocationTable, "pathway") == [first_blank, second_blank, a, b]


@pytest.mark.parametrize(("table", "column"), RELATION_COLUMNS, ids=lambda v: getattr(v, "__name__", v))
def test_every_relation_column_sorts_by_label(table, column):
    assert tuple(table.base_columns[column].order_by) == (f"{column}__label", f"{column}__pk")
