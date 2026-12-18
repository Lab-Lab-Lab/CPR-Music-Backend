from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Prefetch
from django.utils import timezone
from rest_framework import serializers as drf_serializers
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.mixins import ListModelMixin, RetrieveModelMixin, CreateModelMixin
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet, ModelViewSet

from .serializers import (
    PieceSerializer,
    PieceCreateSerializer,
    PieceDraftSerializer,
    PieceDraftSummarySerializer,
    TranspositionWriteSerializer,
    DraftTranspositionSerializer,
    WIZARD_PART_TYPES,
)
from teleband.instruments.models import Instrument, Transposition
from teleband.musics.models import (
    EnsembleType,
    Part,
    PartInstrumentSample,
    PartTransposition,
    PartType,
    Piece,
)


class PieceViewSet(
    RetrieveModelMixin, ListModelMixin, CreateModelMixin, GenericViewSet
):
    serializer_class = PieceSerializer
    # Wizard drafts stay out of the catalogue until a reviewer publishes them.
    queryset = Piece.objects.filter(status=Piece.PUBLISHED)
    # permission_classes = [IsTeacher]

    def get_serializer_class(self):
        if self.action == "create":
            return PieceCreateSerializer
        return self.serializer_class


MAX_AUDIO_BYTES = 50 * 1024 * 1024
AUDIO_EXTENSIONS = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".oga", ".flac", ".webm")


def audio_upload_error(upload):
    """Why an uploaded file isn't acceptable as audio, or None if it is."""
    if not upload:
        return "Choose an audio file."
    if upload.size > MAX_AUDIO_BYTES:
        return "Audio files must be 50 MB or smaller."
    name = (upload.name or "").lower()
    content_type = (getattr(upload, "content_type", "") or "").lower()
    if not name.endswith(AUDIO_EXTENSIONS) or not (
        content_type.startswith("audio/")
        or content_type in ("video/webm", "application/octet-stream")
    ):
        return "That doesn't look like an audio file (mp3, wav, m4a, ogg, flac)."
    return None


class PieceDraftViewSet(ModelViewSet):
    """Pieces being proposed through the new-piece wizard.

    Everyone who contributes to a piece sees and edits it here; nobody else
    does. Contributors save each part transposition as they go, upload the
    accompaniment and sample audio, and mark the piece ready for review.
    """

    serializer_class = PieceDraftSerializer
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    queryset = Piece.objects.none()

    def get_queryset(self):
        transpositions = PartTransposition.objects.select_related(
            "transposition", "updated_by"
        ).order_by("transposition__name")
        if self.action == "list":
            transpositions = transpositions.defer("flatio")
        parts = Part.objects.select_related("part_type").prefetch_related(
            Prefetch("transpositions", queryset=transpositions),
            Prefetch(
                "instrument_samples",
                queryset=PartInstrumentSample.objects.select_related("instrument"),
            ),
        )
        return (
            Piece.objects.filter(contributors=self.request.user)
            .select_related("composer", "ensemble_type", "created_by")
            .prefetch_related(
                "contributors",
                # "-" puts Melody before Bassline.
                Prefetch("parts", queryset=parts.order_by("-part_type__name")),
            )
            .order_by("-updated_at", "-id")
        )

    def get_serializer_class(self):
        if self.action == "list":
            return PieceDraftSummarySerializer
        return self.serializer_class

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context["transposition_names"] = list(
            Transposition.objects.order_by("name").values_list("name", flat=True)
        )
        return context

    def _detail(self, piece, status_code=status.HTTP_200_OK):
        piece = self.get_queryset().get(pk=piece.pk)
        return Response(
            PieceDraftSerializer(piece, context=self.get_serializer_context()).data,
            status=status_code,
        )

    def _refuse_unless_draft(self, piece):
        if piece.status != Piece.DRAFT:
            return Response(
                {
                    "detail": "This piece is "
                    + piece.get_status_display().lower()
                    + ". Withdraw it to draft before changing it."
                },
                status=status.HTTP_409_CONFLICT,
            )
        return None

    def _touch(self, piece):
        # Keep "last updated" meaningful when only a part or file changed.
        Piece.objects.filter(pk=piece.pk).update(updated_at=timezone.now())

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        piece = serializer.save()
        return self._detail(piece, status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        piece = self.get_object()
        refusal = self._refuse_unless_draft(piece)
        if refusal:
            return refusal
        serializer = self.get_serializer(
            piece, data=request.data, partial=kwargs.get("partial", False)
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return self._detail(piece)

    def destroy(self, request, *args, **kwargs):
        piece = self.get_object()
        if piece.status == Piece.PUBLISHED:
            return Response(
                {"detail": "Published pieces can't be deleted here."},
                status=status.HTTP_409_CONFLICT,
            )
        if piece.created_by_id != request.user.id:
            return Response(
                {"detail": "Only the person who started this piece can delete it."},
                status=status.HTTP_403_FORBIDDEN,
            )
        with transaction.atomic():
            for part in piece.parts.all():
                part.transpositions.all().delete()
                part.instrument_samples.all().delete()
                part.delete()
            piece.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=["get"])
    def options(self, request):
        """What the wizard offers to choose from."""
        return Response(
            {
                "transpositions": list(
                    Transposition.objects.order_by("name").values_list(
                        "name", flat=True
                    )
                ),
                "ensemble_types": list(
                    EnsembleType.objects.order_by("name").values_list("name", flat=True)
                ),
                "part_types": WIZARD_PART_TYPES,
                "instruments": list(
                    Instrument.objects.select_related("transposition")
                    .order_by("name")
                    .values("id", "name", "transposition__name")
                ),
            }
        )

    @action(detail=True, methods=["post", "delete"])
    def contributors(self, request, pk=None):
        """Add (POST) or remove (DELETE) a contributor by username."""
        piece = self.get_object()
        username = (request.data.get("username") or "").strip()
        User = get_user_model()
        try:
            user = User.objects.get(username__iexact=username)
        except User.DoesNotExist:
            return Response(
                {"username": [f"No user is called {username!r}."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if request.method == "POST":
            piece.contributors.add(user)
        else:
            if piece.contributors.count() <= 1:
                return Response(
                    {"detail": "A piece needs at least one contributor."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            piece.contributors.remove(user)
            if user == request.user:
                return Response(status=status.HTTP_204_NO_CONTENT)
        return self._detail(piece)

    @action(detail=True, methods=["post"])
    def transpositions(self, request, pk=None):
        """Save one transposition, or several at once.

        Body: one item, or {"items": [...], "force": bool}. Each item is
        {part_type, transposition, flatio, is_generated, base_updated_at}.
        If someone else saved a transposition after the base_updated_at the
        client sent, nothing is saved and 409 lists the conflicts, unless
        force is true.
        """
        piece = self.get_object()
        refusal = self._refuse_unless_draft(piece)
        if refusal:
            return refusal
        items = request.data.get("items")
        if items is None:
            items = [request.data]
        force = bool(request.data.get("force", False))
        serializer = TranspositionWriteSerializer(data=items, many=True)
        serializer.is_valid(raise_exception=True)

        parts = {p.part_type.name: p for p in piece.parts.select_related("part_type")}
        existing = {
            (pt.part.part_type.name, pt.transposition_id): pt
            for pt in PartTransposition.objects.filter(
                part__piece=piece
            ).select_related("part__part_type", "transposition", "updated_by")
        }
        conflicts = []
        for item in serializer.validated_data:
            current = existing.get((item["part_type"], item["transposition"].id))
            if not current or force or current.updated_by_id == request.user.id:
                continue
            base = item.get("base_updated_at")
            if base is None or current.updated_at is None or current.updated_at > base:
                conflicts.append(
                    {
                        "part_type": item["part_type"],
                        **DraftTranspositionSerializer(current).data,
                    }
                )
        if conflicts:
            return Response(
                {
                    "detail": "Someone else has saved some of these since you loaded them.",
                    "conflicts": conflicts,
                },
                status=status.HTTP_409_CONFLICT,
            )

        with transaction.atomic():
            for item in serializer.validated_data:
                part = parts.get(item["part_type"])
                if part is None:
                    part = Part.objects.create(
                        name=f"{piece.name} {item['part_type']}",
                        piece=piece,
                        part_type=PartType.objects.get(name=item["part_type"]),
                    )
                    parts[item["part_type"]] = part
                current = existing.get((item["part_type"], item["transposition"].id))
                if not item["flatio"]:
                    if current:
                        current.delete()
                    continue
                if current is None:
                    current = PartTransposition(
                        part=part, transposition=item["transposition"]
                    )
                current.flatio = item["flatio"]
                current.is_generated = item["is_generated"]
                current.updated_by = request.user
                current.save()
            self._touch(piece)
        return self._detail(piece)

    def _part(self, piece, part_type):
        try:
            return piece.parts.get(part_type__name=part_type)
        except Part.DoesNotExist:
            raise drf_serializers.ValidationError(
                {"part_type": [f"This piece has no {part_type} part."]}
            )

    @action(detail=True, methods=["post", "delete"])
    def accompaniment(self, request, pk=None):
        """Upload (POST multipart "file") or remove the accompaniment."""
        piece = self.get_object()
        refusal = self._refuse_unless_draft(piece)
        if refusal:
            return refusal
        if request.method == "POST":
            upload = request.FILES.get("file")
            problem = audio_upload_error(upload)
            if problem:
                return Response({"file": [problem]}, status=status.HTTP_400_BAD_REQUEST)
            piece.accompaniment.save(upload.name, upload, save=False)
        else:
            piece.accompaniment = ""
        piece.save()
        return self._detail(piece)

    @action(detail=True, methods=["post", "delete"])
    def samples(self, request, pk=None):
        """Upload (POST multipart) or remove (DELETE) a sample recording.

        Fields: part_type, optional instrument (an id), and file. Without an
        instrument it is the part's own sample; with one it is that
        instrument's sample of the part.
        """
        piece = self.get_object()
        refusal = self._refuse_unless_draft(piece)
        if refusal:
            return refusal
        part = self._part(piece, request.data.get("part_type"))
        instrument_id = request.data.get("instrument") or None
        instrument = None
        if instrument_id:
            try:
                instrument = Instrument.objects.get(pk=instrument_id)
            except (Instrument.DoesNotExist, ValueError):
                return Response(
                    {"instrument": ["Unknown instrument."]},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        if request.method == "POST":
            upload = request.FILES.get("file")
            problem = audio_upload_error(upload)
            if problem:
                return Response({"file": [problem]}, status=status.HTTP_400_BAD_REQUEST)
            if instrument:
                sample = PartInstrumentSample.objects.filter(
                    part=part, instrument=instrument
                ).first() or PartInstrumentSample(part=part, instrument=instrument)
                sample.sample_audio.save(upload.name, upload)
            else:
                part.sample_audio.save(upload.name, upload)
        else:
            if instrument:
                PartInstrumentSample.objects.filter(
                    part=part, instrument=instrument
                ).delete()
            else:
                part.sample_audio = ""
                part.save(update_fields=["sample_audio"])
        self._touch(piece)
        return self._detail(piece)

    @action(detail=True, methods=["post"])
    def submit(self, request, pk=None):
        """Mark the piece ready for review, once everything is there."""
        piece = self.get_object()
        refusal = self._refuse_unless_draft(piece)
        if refusal:
            return refusal
        progress = self.get_serializer(piece).data["progress"]
        if not progress["complete"]:
            return Response(
                {
                    "detail": "This piece isn't finished yet.",
                    "progress": progress,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        piece.status = Piece.READY_FOR_REVIEW
        piece.submitted_at = timezone.now()
        piece.save(update_fields=["status", "submitted_at", "updated_at"])
        return self._detail(piece)

    @action(detail=True, methods=["post"])
    def withdraw(self, request, pk=None):
        """Take a piece back from review so it can be changed again."""
        piece = self.get_object()
        if piece.status != Piece.READY_FOR_REVIEW:
            return Response(
                {"detail": "Only pieces waiting for review can be withdrawn."},
                status=status.HTTP_409_CONFLICT,
            )
        piece.status = Piece.DRAFT
        piece.submitted_at = None
        piece.save(update_fields=["status", "submitted_at", "updated_at"])
        return self._detail(piece)
