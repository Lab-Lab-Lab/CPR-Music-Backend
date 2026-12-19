import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from teleband.courses.models import Enrollment
from teleband.courses.tests.factories import CourseFactory, EnrollmentFactory
from teleband.instruments.models import (
    Instrument,
    InstrumentAlias,
    InstrumentMatcher,
    normalize_instrument_name,
)
from teleband.users.models import Role, User
from teleband.users.tests.factories import UserFactory

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "text, expected",
    [
        ("B♭ Clarinet 2", "bb clarinet"),
        ("b-flat clarinet", "bb clarinet"),
        ("Clarinet in Bb", "clarinet bb"),
        ("2nd Trumpet", "trumpet"),
        ("Flute II", "flute"),
        ("E flat Alto Saxophone", "eb alto sax"),
        ("Euphonium (bass clef)", "euphonium bc"),
        ("Baritone T.C.", "baritone tc"),
        ("Baritone treble", "baritone tc"),
        ("  ", ""),
    ],
)
def test_normalize(text, expected):
    assert normalize_instrument_name(text) == expected


def test_baritone_and_euphonium_come_in_both_clefs():
    by_name = {
        i.name: i.transposition.name
        for i in Instrument.objects.select_related("transposition")
    }
    assert by_name["Baritone TC"] == "Bb"
    assert by_name["Baritone BC"] == "Concert Pitch BC"
    assert by_name["Euphonium TC"] == "Bb"
    assert by_name["Euphonium BC"] == "Concert Pitch BC"


@pytest.mark.parametrize(
    "text, name",
    [
        ("Trumpet", "Bb Trumpet"),
        ("TPT 1", "Bb Trumpet"),
        ("trumpet in Bb", "Bb Trumpet"),
        ("Bb Clarinet", "Bb Clarinet"),
        ("clarinet 2", "Bb Clarinet"),
        ("Alto Saxophone", "Eb Alto Saxophone"),
        ("Sax, Alto", "Eb Alto Saxophone"),
        ("Bari Sax", "Eb Baritone Saxophone"),
        ("French Horn", "F Horn"),
        ("Baritone (bass clef)", "Baritone BC"),
        ("Baritone B.C.", "Baritone BC"),
        ("Baritone TC", "Baritone TC"),
        ("Euphonium Treble Clef", "Euphonium TC"),
        ("snare drum", "Percussion"),
    ],
)
def test_matcher_finds_common_names(text, name):
    assert InstrumentMatcher().match(text).name == name


@pytest.mark.parametrize("text", ["Baritone", "Euphonium", "bari", "kazoo", ""])
def test_ambiguous_or_unknown_names_match_nothing(text):
    assert InstrumentMatcher().match(text) is None


def test_admin_added_alias_is_normalized_and_used():
    alias = InstrumentAlias.objects.create(
        alias="Mello-phone!", instrument=Instrument.objects.get(name="F Horn")
    )
    assert alias.alias == "mello phone"
    assert InstrumentMatcher().match("mello phone 3").name == "F Horn"


def test_alias_pointing_at_two_instruments_matches_neither():
    InstrumentAlias.objects.create(
        alias="sax", instrument=Instrument.objects.get(name="Eb Alto Saxophone")
    )
    InstrumentAlias.objects.create(
        alias="alto sax bb",  # same words as "bb alto sax"...
        instrument=Instrument.objects.get(name="Bb Tenor Saxophone"),
    )
    InstrumentAlias.objects.create(
        alias="bb alto sax", instrument=Instrument.objects.get(name="Eb Alto Saxophone")
    )
    assert InstrumentMatcher().match("Bb Alto Sax") is None
    assert InstrumentMatcher().match("sax").name == "Eb Alto Saxophone"


def test_roster_import_sets_instruments_and_reports_unmatched():
    teacher_role, _ = Role.objects.get_or_create(name="Teacher")
    Role.objects.get_or_create(name="Student")
    teacher = UserFactory()
    course = CourseFactory(owner=teacher)
    EnrollmentFactory(user=teacher, course=course, role=teacher_role)
    csv = SimpleUploadedFile(
        "r.csv",
        (
            "fullname,username,password,grade,instrument\n"
            "Ann,ann-r,pw1,6,Trumpet 1\n"
            "Ben,ben-r,pw2,6,Baritone\n"
            "Cy,cy-r,pw3,6,\n"
            "Di,di-r,pw4,6\n"
        ).encode(),
        content_type="text/csv",
    )
    client = APIClient()
    client.force_authenticate(teacher)
    res = client.post(f"/api/courses/{course.slug}/roster/", {"file": csv})
    assert res.status_code == 200, res.content
    assert len(res.data["users"]["created"]) == 4
    assert res.data["unmatched_instruments"] == [
        {"username": "ben-r", "name": "Ben", "instrument": "Baritone"}
    ]
    trumpet = Instrument.objects.get(name="Bb Trumpet")
    ann = User.objects.get(username="ann-r")
    assert ann.instrument == trumpet
    assert Enrollment.objects.get(user=ann, course=course).instrument == trumpet
    for username in ["ben-r", "cy-r", "di-r"]:
        assert (
            Enrollment.objects.get(user__username=username, course=course).instrument
            is None
        )
