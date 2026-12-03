"""AssignmentViewSet.list ordering test (Phase 1c #23/#24).

The list groups assignments by piece and sorts each group by the assignment's
PlannedActivity.order. After moving that order from a Python-built dict to a
correlated-subquery annotation, this pins that the response is still sorted by
plan order regardless of assignment creation order.
"""

import pytest
from rest_framework.test import APIClient

from teleband.assignments.models import (
    Activity,
    CourseAssignment,
    PiecePlan,
    PlannedActivity,
)
from teleband.assignments.tests.factories import ActivityFactory
from teleband.courses.tests.factories import CourseFactory, EnrollmentFactory
from teleband.musics.tests.factories import PartFactory, PieceFactory
from teleband.users.tests.factories import RoleFactory, UserFactory

pytestmark = pytest.mark.django_db


def test_list_sorted_by_planned_activity_order():
    teacher_role = RoleFactory(name="Teacher")
    student_role = RoleFactory(name="Student")
    course = CourseFactory()
    teacher = UserFactory()
    EnrollmentFactory(user=teacher, course=course, role=teacher_role)
    EnrollmentFactory(course=course, role=student_role)

    piece = PieceFactory()
    plan = PiecePlan.objects.create(name="p", piece=piece)

    # Three activities with explicit plan order 0,1,2.
    activities = []
    for order in range(3):
        part = PartFactory(piece=piece)
        activity = ActivityFactory(
            part_type=part.part_type, activity_type_name=f"A{order}"
        )
        PlannedActivity.objects.create(piece_plan=plan, activity=activity, order=order)
        activities.append((activity, part))

    # Create the CourseAssignments in REVERSE order so DB/creation order != plan
    # order (each carries piece_plan so the plan-order annotation resolves).
    for activity, part in reversed(activities):
        CourseAssignment.objects.create(
            course=course, activity=activity, piece=piece, piece_plan=plan
        )

    client = APIClient()
    client.force_authenticate(user=teacher)
    resp = client.get(f"/api/courses/{course.slug}/assignments/")
    assert resp.status_code == 200, resp.content

    group = resp.data[piece.slug]
    names = [a["activity_type_name"] for a in group]
    assert names == ["A0", "A1", "A2"], names


@pytest.mark.parametrize("odd_name", ["Warmup Scales", "", "   ", None])
def test_list_survives_unknown_or_missing_activity_type_name(odd_name):
    """Backend #45: an activity type name whose first word isn't in the
    fallback ordering (or is blank/NULL) must not crash the list; it sorts
    after the known types instead."""
    teacher_role = RoleFactory(name="Teacher")
    student_role = RoleFactory(name="Student")
    course = CourseFactory()
    teacher = UserFactory()
    EnrollmentFactory(user=teacher, course=course, role=teacher_role)
    student = EnrollmentFactory(course=course, role=student_role).user

    piece = PieceFactory()
    known_part = PartFactory(piece=piece)
    odd_part = PartFactory(piece=piece)
    odd = ActivityFactory(part_type=odd_part.part_type)
    # .update() skips Activity.save() (which now fills blanks), the same way
    # legacy rows ended up with a blank or NULL name.
    Activity.objects.filter(pk=odd.pk).update(activity_type_name=odd_name)
    known = ActivityFactory(
        part_type=known_part.part_type, activity_type_name="Melody Perform"
    )
    # No piece plan, so the activity-type fallback ordering is what sorts them.
    CourseAssignment.objects.create(course=course, activity=odd, piece=piece)
    CourseAssignment.objects.create(course=course, activity=known, piece=piece)

    for user in (teacher, student):
        client = APIClient()
        client.force_authenticate(user=user)
        resp = client.get(f"/api/courses/{course.slug}/assignments/")
        assert resp.status_code == 200, resp.content
        names = [a["activity_type_name"] for a in resp.data[piece.slug]]
        assert names == ["Melody Perform", odd_name], names
