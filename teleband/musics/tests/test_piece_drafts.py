import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from teleband.instruments.models import Transposition
from teleband.musics.models import EnsembleType, PartTransposition, Piece
from teleband.users.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

SCORE = json.dumps({"score-partwise": {"part": [{"measure": []}]}})


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


@pytest.fixture
def alice():
    return UserFactory(username="alice")


@pytest.fixture
def bob():
    return UserFactory(username="bob")


@pytest.fixture
def draft(alice):
    res = client_for(alice).post(
        "/api/piece-drafts/",
        {
            "name": "Wizard Tune",
            "ensemble_type": EnsembleType.objects.first().name,
            "composer": {"name": "Someone", "url": ""},
        },
        format="json",
    )
    assert res.status_code == 201, res.data
    return res.data


def audio(name):
    return SimpleUploadedFile(name, b"ID3fake", content_type="audio/mpeg")


def names():
    return list(Transposition.objects.order_by("name").values_list("name", flat=True))


def save_all(client, piece_id, part_type, **extra):
    return client.post(
        f"/api/piece-drafts/{piece_id}/transpositions/",
        {
            "items": [
                {"part_type": part_type, "transposition": n, "flatio": SCORE, **extra}
                for n in names()
            ]
        },
        format="json",
    )


def test_create_makes_draft_with_melody_and_bassline(draft, alice):
    piece = Piece.objects.get(pk=draft["id"])
    assert piece.status == Piece.DRAFT
    assert piece.created_by == alice
    assert list(piece.contributors.all()) == [alice]
    assert sorted(p["part_type"] for p in draft["parts"]) == ["Bassline", "Melody"]
    assert draft["progress"]["complete"] is False
    assert draft["progress"]["parts"][0]["done"] == 0
    assert draft["progress"]["parts"][0]["total"] == 8


def test_drafts_are_hidden_from_catalogue_and_strangers(draft, bob):
    ids = [p["id"] for p in client_for(bob).get("/api/pieces/").data]
    assert draft["id"] not in ids
    assert client_for(bob).get(f"/api/piece-drafts/{draft['id']}/").status_code == 404
    assert client_for(bob).get("/api/piece-drafts/").data == []


def test_contributors_can_collaborate(draft, alice, bob):
    res = client_for(alice).post(
        f"/api/piece-drafts/{draft['id']}/contributors/",
        {"username": "BOB"},
        format="json",
    )
    assert res.status_code == 200
    assert {c["username"] for c in res.data["contributors"]} == {"alice", "bob"}

    res = client_for(bob).post(
        f"/api/piece-drafts/{draft['id']}/transpositions/",
        {"part_type": "Melody", "transposition": "Bb", "flatio": SCORE},
        format="json",
    )
    assert res.status_code == 200, res.data
    melody = next(p for p in res.data["parts"] if p["part_type"] == "Melody")
    assert melody["transpositions"][0]["updated_by"] == "bob"
    assert res.data["progress"]["parts"][1]["part_type"] == "Bassline"
    assert res.data["progress"]["parts"][0]["done"] == 1

    listed = client_for(bob).get("/api/piece-drafts/").data
    assert [p["id"] for p in listed] == [draft["id"]]
    # the list leaves the scores out
    listed_melody = next(p for p in listed[0]["parts"] if p["part_type"] == "Melody")
    assert "flatio" not in listed_melody["transpositions"][0]


def test_unknown_contributor(draft, alice):
    res = client_for(alice).post(
        f"/api/piece-drafts/{draft['id']}/contributors/",
        {"username": "nobody"},
        format="json",
    )
    assert res.status_code == 400


def test_saving_over_someone_elses_newer_work_conflicts(draft, alice, bob):
    client_for(alice).post(
        f"/api/piece-drafts/{draft['id']}/contributors/", {"username": "bob"}
    )
    first = client_for(alice).post(
        f"/api/piece-drafts/{draft['id']}/transpositions/",
        {"part_type": "Melody", "transposition": "F", "flatio": SCORE},
        format="json",
    )
    seen = next(p for p in first.data["parts"] if p["part_type"] == "Melody")[
        "transpositions"
    ][0]["updated_at"]

    # Bob loaded the page before Alice saved
    stale = client_for(bob).post(
        f"/api/piece-drafts/{draft['id']}/transpositions/",
        {
            "part_type": "Melody",
            "transposition": "F",
            "flatio": SCORE,
            "base_updated_at": None,
        },
        format="json",
    )
    assert stale.status_code == 409
    assert stale.data["conflicts"][0]["updated_by"] == "alice"

    # Bob has seen Alice's version
    fresh = client_for(bob).post(
        f"/api/piece-drafts/{draft['id']}/transpositions/",
        {
            "part_type": "Melody",
            "transposition": "F",
            "flatio": SCORE,
            "base_updated_at": seen,
        },
        format="json",
    )
    assert fresh.status_code == 200

    forced = client_for(alice).post(
        f"/api/piece-drafts/{draft['id']}/transpositions/",
        {
            "items": [{"part_type": "Melody", "transposition": "F", "flatio": SCORE}],
            "force": True,
        },
        format="json",
    )
    assert forced.status_code == 200


def test_empty_flatio_clears_and_bad_json_is_refused(draft, alice):
    c = client_for(alice)
    url = f"/api/piece-drafts/{draft['id']}/transpositions/"
    c.post(
        url,
        {"part_type": "Melody", "transposition": "Eb", "flatio": SCORE},
        format="json",
    )
    res = c.post(
        url, {"part_type": "Melody", "transposition": "Eb", "flatio": ""}, format="json"
    )
    assert res.data["progress"]["parts"][0]["done"] == 0
    assert not PartTransposition.objects.filter(part__piece_id=draft["id"]).exists()
    bad = c.post(
        url,
        {"part_type": "Melody", "transposition": "Eb", "flatio": "nope"},
        format="json",
    )
    assert bad.status_code == 400


def test_full_flow_to_ready_for_review_and_back(draft, alice):
    c = client_for(alice)
    pid = draft["id"]
    assert c.post(f"/api/piece-drafts/{pid}/submit/").status_code == 400

    assert save_all(c, pid, "Melody").status_code == 200
    res = save_all(c, pid, "Bassline", is_generated=True)
    assert res.data["progress"]["parts"][1]["done"] == 8

    res = c.post(f"/api/piece-drafts/{pid}/accompaniment/", {"file": audio("acc.mp3")})
    assert res.status_code == 200 and res.data["progress"]["accompaniment"]
    c.post(
        f"/api/piece-drafts/{pid}/samples/",
        {"part_type": "Melody", "file": audio("m.mp3")},
    )
    res = c.post(
        f"/api/piece-drafts/{pid}/samples/",
        {"part_type": "Bassline", "file": audio("b.mp3")},
    )
    assert res.data["progress"]["sample_audios"] == 2
    assert res.data["progress"]["complete"] is True
    assert res.data["progress"]["steps_done"] == res.data["progress"]["steps_total"]

    res = c.post(f"/api/piece-drafts/{pid}/submit/")
    assert res.status_code == 200
    assert res.data["status"] == "ready_for_review"
    # locked while waiting for review
    assert (
        c.patch(f"/api/piece-drafts/{pid}/", {"name": "x"}, format="json").status_code
        == 409
    )
    assert save_all(c, pid, "Melody").status_code == 409

    res = c.post(f"/api/piece-drafts/{pid}/withdraw/")
    assert res.data["status"] == "draft"


def test_rename_updates_slug_and_parts(draft, alice):
    res = client_for(alice).patch(
        f"/api/piece-drafts/{draft['id']}/", {"name": "Better Name"}, format="json"
    )
    assert res.status_code == 200, res.data
    assert res.data["slug"] == "better-name"
    assert sorted(p["name"] for p in res.data["parts"]) == [
        "Better Name Bassline",
        "Better Name Melody",
    ]


def test_options(alice):
    res = client_for(alice).get("/api/piece-drafts/options/")
    assert len(res.data["transpositions"]) == 8
    assert res.data["part_types"] == ["Melody", "Bassline"]


def test_only_creator_deletes(draft, alice, bob):
    client_for(alice).post(
        f"/api/piece-drafts/{draft['id']}/contributors/", {"username": "bob"}
    )
    assert (
        client_for(bob).delete(f"/api/piece-drafts/{draft['id']}/").status_code == 403
    )
    save_all(client_for(alice), draft["id"], "Melody")
    assert (
        client_for(alice).delete(f"/api/piece-drafts/{draft['id']}/").status_code == 204
    )
    assert not Piece.objects.filter(pk=draft["id"]).exists()


def test_uploads_must_be_reasonable_audio(draft, alice):
    c = client_for(alice)
    url = f"/api/piece-drafts/{draft['id']}/accompaniment/"
    page = SimpleUploadedFile("x.html", b"<script>", content_type="text/html")
    assert c.post(url, {"file": page}).status_code == 400
    sneaky = SimpleUploadedFile("x.mp3", b"<script>", content_type="text/html")
    assert c.post(url, {"file": sneaky}).status_code == 400
    assert c.post(url, {"file": audio("ok.mp3")}).status_code == 200
