"""Access-control regressions: who may enrol, read submissions and
attachments, grade, change instruments and edit shared configs."""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from rest_framework.test import APIClient

from teleband.courses.models import Enrollment
from teleband.courses.tests.factories import CourseFactory, EnrollmentFactory
from teleband.instruments.tests.factories import InstrumentFactory
from teleband.submissions.models import Grade, Submission, SubmissionAttachment
from teleband.submissions.tests.test_query_counts import _build_recent_scenario
from teleband.users.models import InstrumentConfig, Role
from teleband.users.tests.factories import UserFactory

pytestmark = pytest.mark.django_db


def client(user):
    c = APIClient(raise_request_exception=False)
    c.force_authenticate(user)
    return c


@pytest.fixture
def scenario():
    course, teacher, activity, piece_slug = _build_recent_scenario(2)
    submission = Submission.objects.first()
    return {
        "course": course,
        "teacher": teacher,
        "activity": activity,
        "piece_slug": piece_slug,
        "submission": submission,
        "student": submission.enrollment.user,
        "teacher_role": Enrollment.objects.get(user=teacher, course=course).role,
        "outsider": UserFactory(),
    }


def attachments_url(s):
    sub = s["submission"]
    return (
        f"/api/courses/{s['course'].slug}/assignments/{sub.course_assignment_id}"
        f"/submissions/{sub.id}/attachments/"
    )


def test_research_csv_needs_a_superuser():
    assert Client().get("/dashboards/export/csv/").status_code == 302
    admin = UserFactory(is_superuser=True, is_staff=True)
    c = Client()
    c.force_login(admin)
    assert c.get("/dashboards/export/csv/").status_code == 200


def test_cannot_enrol_self_as_teacher_in_someone_elses_course(scenario):
    s = scenario
    res = client(s["outsider"]).post(
        "/api/enrollments/",
        {
            "user": s["outsider"].id,
            "course": s["course"].id,
            "role": s["teacher_role"].id,
        },
        format="json",
    )
    assert res.status_code == 403
    assert not Enrollment.objects.filter(
        user=s["outsider"], course=s["course"]
    ).exists()


def test_teacher_can_enrol_and_owner_can_enrol_self(scenario):
    s = scenario
    res = client(s["teacher"]).post(
        "/api/enrollments/",
        {
            "user": s["outsider"].id,
            "course": s["course"].id,
            "role": s["teacher_role"].id,
        },
        format="json",
    )
    assert res.status_code == 201
    owner = UserFactory()
    course = CourseFactory(owner=owner)
    res = client(owner).post(
        "/api/enrollments/",
        {"user": owner.id, "course": course.id, "role": s["teacher_role"].id},
        format="json",
    )
    assert res.status_code == 201
    # but an owner can't enrol other people before they teach it
    course2 = CourseFactory(owner=owner)
    res = client(owner).post(
        "/api/enrollments/",
        {"user": s["outsider"].id, "course": course2.id, "role": s["teacher_role"].id},
        format="json",
    )
    assert res.status_code == 403


def test_course_submissions_are_for_its_teachers_only(scenario):
    s = scenario
    slug = s["course"].slug
    other_course_sub = _build_recent_scenario(1)
    recent = f"/api/courses/{slug}/submissions/recent/?activity_name={s['activity']}&piece_slug={s['piece_slug']}"
    for user in (s["outsider"], s["student"]):
        c = client(user)
        assert c.get(f"/api/courses/{slug}/submissions/").status_code == 403
        assert (
            c.get(f"/api/courses/{slug}/submissions/{s['submission'].id}/").status_code
            == 403
        )
        assert c.get(recent).status_code == 403
    c = client(s["teacher"])
    listed = c.get(f"/api/courses/{slug}/submissions/")
    assert listed.status_code == 200
    assert {r["id"] for r in listed.data} == set(
        Submission.objects.filter(course_assignment__course=s["course"]).values_list(
            "id", flat=True
        )
    )
    assert c.get(recent).status_code == 200
    assert other_course_sub  # built a second course whose submissions stay hidden


def test_attachments_belong_to_their_student_and_teachers(scenario):
    s = scenario
    url = attachments_url(s)
    assert client(s["outsider"]).get(url).data == []
    other_student = (
        Enrollment.objects.filter(course=s["course"], role__name="Student")
        .exclude(user=s["student"])
        .first()
        .user
    )
    assert client(other_student).get(url).data == []
    assert len(client(s["student"]).get(url).data) == 1
    assert len(client(s["teacher"]).get(url).data) == 1

    upload = lambda: SimpleUploadedFile(
        "a.wav", b"RIFF", content_type="audio/wav"
    )  # noqa: E731
    assert client(s["outsider"]).post(url, {"file": upload()}).status_code == 403
    assert client(s["teacher"]).post(url, {"file": upload()}).status_code == 403
    assert client(s["student"]).post(url, {"file": upload()}).status_code == 201
    assert SubmissionAttachment.objects.filter(submission=s["submission"]).count() == 2


def test_grades_are_for_teachers_of_the_course(scenario):
    s = scenario
    slug = s["course"].slug
    body = {
        "student_submission": [s["submission"].id],
        "own_submission": [],
        "rhythm": 3,
        "tone": 3,
        "expression": 3,
        "grader": s["outsider"].id,
    }
    assert (
        client(s["outsider"])
        .post(f"/api/courses/{slug}/grades/", body, format="json")
        .status_code
        == 403
    )
    assert (
        client(s["student"])
        .post(f"/api/courses/{slug}/grades/", body, format="json")
        .status_code
        == 403
    )
    res = client(s["teacher"]).post(f"/api/courses/{slug}/grades/", body, format="json")
    assert res.status_code == 201, res.data
    assert Grade.objects.get(pk=res.data["id"]).grader == s["teacher"]
    listed = client(s["teacher"]).get(f"/api/courses/{slug}/grades/")
    assert listed.status_code == 200 and len(listed.data) == 1

    # a teacher can't grade another course's submission through their own
    other_course, other_teacher, *_ = _build_recent_scenario(1)
    foreign = Submission.objects.filter(course_assignment__course=other_course).first()
    body["student_submission"] = [foreign.id]
    res = client(s["teacher"]).post(f"/api/courses/{slug}/grades/", body, format="json")
    assert res.status_code == 403


def test_change_piece_instrument_needs_enrolment(scenario):
    s = scenario
    course = s["course"]
    course.can_edit_instruments = True
    course.save()
    body = {
        "piece_id": s["submission"].course_assignment.piece_id,
        "instrument_id": InstrumentFactory().id,
    }
    url = f"/api/courses/{course.slug}/change_piece_instrument/"
    assert client(s["outsider"]).patch(url, body, format="json").status_code == 403
    assert client(s["student"]).patch(url, body, format="json").status_code == 200


def test_shared_instrument_configs_are_read_only(scenario):
    s = scenario
    shared = InstrumentConfig.objects.create(user=None, name="shared", settings={})
    mine = InstrumentConfig.objects.create(user=s["outsider"], name="mine", settings={})
    c = client(s["outsider"])
    assert {r["id"] for r in c.get("/api/configs/").data} >= {shared.id, mine.id}
    assert c.delete(f"/api/configs/{shared.id}/").status_code == 404
    assert (
        c.patch(f"/api/configs/{shared.id}/", {"name": "x"}, format="json").status_code
        == 404
    )
    assert c.delete(f"/api/configs/{mine.id}/").status_code == 204
    assert InstrumentConfig.objects.filter(pk=shared.id).exists()


def test_roster_upload_is_not_a_password_oracle():
    # The roster view looks up the seeded Student role, so use those roles.
    teacher_role, _ = Role.objects.get_or_create(name="Teacher")
    Role.objects.get_or_create(name="Student")
    teacher = UserFactory()
    course = CourseFactory(owner=teacher)
    EnrollmentFactory(user=teacher, course=course, role=teacher_role)
    victim = UserFactory(username="victim")
    victim.set_password("hunter22")
    victim.save()
    csv = SimpleUploadedFile(
        "r.csv", b"Victim,victim,hunter22,5\n", content_type="text/csv"
    )
    res = client(teacher).post(f"/api/courses/{course.slug}/roster/", {"file": csv})
    assert res.status_code == 200, res.content
    assert res.data["users"]["existing"] == []
    assert len(res.data["users"]["created"]) == 1
    assert res.data["users"]["created"][0]["username"] != "victim"
    assert not Enrollment.objects.filter(user=victim, course=course).exists()


def test_debug_media_is_gone():
    assert Client().get("/debug-media/").status_code == 404
