"""Activity.activity_type_name / category are copies of activity_type.name /
activity_type.category.name that the API serves directly. Blank copies crashed the
assignment list (Backend #45) and the frontend activity picker (#181)."""

import importlib

import pytest
from django.apps import apps as django_apps

from teleband.assignments.models import Activity
from teleband.assignments.tests.factories import (
    ActivityCategoryFactory,
    ActivityFactory,
    ActivityTypeFactory,
)
from teleband.musics.tests.factories import PartTypeFactory

pytestmark = pytest.mark.django_db


def _type(name="Melody", category="Perform"):
    return ActivityTypeFactory(
        name=name, category=ActivityCategoryFactory(name=category)
    )


@pytest.mark.parametrize("blank", [None, "", "  "])
def test_save_fills_blank_copies_from_activity_type(blank):
    # Same as adding an Activity in the admin and leaving the two fields empty.
    activity = Activity.objects.create(
        activity_type=_type(),
        part_type=PartTypeFactory(),
        body="b",
        activity_type_name=blank,
        category=blank,
    )
    activity.refresh_from_db()
    assert activity.activity_type_name == "Melody"
    assert activity.category == "Perform"


def test_save_keeps_existing_copies():
    activity = ActivityFactory(
        activity_type=_type(), activity_type_name="Custom", category="Other"
    )
    activity.refresh_from_db()
    assert (activity.activity_type_name, activity.category) == ("Custom", "Other")


def test_backfill_migration_fills_only_blank_rows():
    blank = ActivityFactory(activity_type=_type("Bassline", "Perform"))
    kept = ActivityFactory(
        activity_type=_type("Aural", "Create"),
        activity_type_name="Aural",
        category="Create",
    )
    Activity.objects.filter(pk=blank.pk).update(activity_type_name=None, category=" ")

    migration = importlib.import_module(
        "teleband.assignments.migrations."
        "0043_backfill_activity_type_name_and_category"
    )
    migration.backfill(django_apps, None)

    blank.refresh_from_db()
    kept.refresh_from_db()
    assert (blank.activity_type_name, blank.category) == ("Bassline", "Perform")
    assert (kept.activity_type_name, kept.category) == ("Aural", "Create")
