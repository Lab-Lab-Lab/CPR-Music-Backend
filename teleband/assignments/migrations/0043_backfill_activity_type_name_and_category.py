from django.db import migrations
from django.db.models import Q


def backfill(apps, schema_editor):
    """Fill blank Activity.activity_type_name / category from activity_type.

    Activities created in the admin could leave these denormalized copies empty,
    and the API serves them as-is, which crashed the assignment list and the
    frontend activity picker (Backend #45, CPR-Music #181). Only blank values are
    touched; populated ones are left alone.
    """
    Activity = apps.get_model("assignments", "Activity")
    blank_name = Q(activity_type_name__isnull=True) | Q(
        activity_type_name__regex=r"^\s*$"
    )
    blank_category = Q(category__isnull=True) | Q(category__regex=r"^\s*$")
    for activity in Activity.objects.filter(blank_name | blank_category).select_related(
        "activity_type__category"
    ):
        if not (activity.activity_type_name or "").strip():
            activity.activity_type_name = activity.activity_type.name
        if not (activity.category or "").strip():
            activity.category = activity.activity_type.category.name
        activity.save(update_fields=["activity_type_name", "category"])


class Migration(migrations.Migration):

    dependencies = [
        ("assignments", "0042_delete_assignment"),
    ]

    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
