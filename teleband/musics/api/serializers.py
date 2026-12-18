from rest_framework import serializers

from teleband.musics.models import (
    Piece,
    Part,
    PartTransposition,
    Composer,
    PartType,
    PartInstrumentSample,
    EnsembleType,
)
from teleband.instruments.models import Transposition
from teleband.utils.serializers import GenericNameSerializer


class ComposerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Composer
        fields = ["name", "url"]


class PieceSerializer(serializers.ModelSerializer):
    composer = ComposerSerializer()

    class Meta:
        model = Piece
        fields = [
            "id",
            "name",
            "slug",
            "composer",
            "video",
            "audio",
            "date_composed",
            "ensemble_type",
            "accompaniment",
        ]


class TranspositionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Transposition
        fields = ["id", "name"]


class PartTranspositionSimpleSerializer(serializers.ModelSerializer):
    transposition = TranspositionSerializer()

    class Meta:
        model = PartTransposition
        fields = ["part", "transposition", "flatio"]


class PartInstrumentSampleSerializer(serializers.ModelSerializer):
    class Meta:
        model = PartInstrumentSample
        fields = ["id", "part", "instrument", "sample_audio"]


class PartSerializer(serializers.ModelSerializer):
    piece = PieceSerializer()
    transpositions = PartTranspositionSimpleSerializer(many=True)
    instrument_samples = PartInstrumentSampleSerializer(many=True)

    class Meta:
        model = Part
        fields = [
            "name",
            "piece",
            "transpositions",
            "sample_audio",
            "chord_scale_pattern",
            "instrument_samples",
        ]


class PartTranspositionSerializer(serializers.ModelSerializer):
    part = PartSerializer()
    transposition = GenericNameSerializer()

    class Meta:
        model = PartTransposition
        fields = ["part", "transposition", "flatio", "sample_audio"]


class PartTranspositionCreateSerializer(serializers.ModelSerializer):
    transposition = GenericNameSerializer(model_cls=Transposition)

    class Meta:
        model = PartTransposition
        fields = ["transposition", "flatio"]

    def __init__(self, *args, **kwargs):
        self.part = kwargs.pop("part", None)
        super().__init__(*args, **kwargs)

    def create(self, validated_data):
        return PartTransposition.objects.create(part=self.part, **validated_data)


class PartCreateSerializer(serializers.ModelSerializer):
    transpositions = PartTranspositionCreateSerializer(many=True)
    part_type = GenericNameSerializer(model_cls=PartType)

    class Meta:
        model = Part
        fields = [
            "name",
            "part_type",
            "transpositions",
        ]

    def __init__(self, *args, **kwargs):
        self.piece = kwargs.pop("piece", None)
        super().__init__(*args, **kwargs)

    def create(self, validated_data):
        transpositions_data = validated_data.pop("transpositions")
        piece = Piece.objects.get(id=self.piece.id)
        # part = Part.objects.create(piece=self.piece, **validated_data)
        part = Part.objects.create(piece=piece, **validated_data)

        pts = PartTranspositionCreateSerializer(many=True, part=part)
        pts.create(transpositions_data)
        return part


class PieceCreateSerializer(serializers.ModelSerializer):
    parts = PartCreateSerializer(many=True)
    ensemble_type = GenericNameSerializer(model_cls=EnsembleType)
    accompaniment = serializers.CharField(allow_null=True, allow_blank=True)
    video = serializers.CharField(allow_null=True, allow_blank=True, required=False)

    class Meta:
        model = Piece
        fields = ["name", "ensemble_type", "parts", "accompaniment", "video"]

    def create(self, validated_data):
        parts_data = validated_data.pop("parts")
        piece = Piece.objects.create(**validated_data)

        ps = PartCreateSerializer(many=True, piece=piece)
        ps.create(parts_data)
        return piece


# ---------------------------------------------------------------------------
# New-piece wizard: pieces proposed collaboratively by their contributors.
# ---------------------------------------------------------------------------

# A piece is ready for review once both of these parts have every
# transposition, there is an accompaniment, and at least this many samples.
WIZARD_PART_TYPES = ["Melody", "Bassline"]
MIN_SAMPLE_AUDIOS = 2


def draft_progress(piece, transposition_names):
    """How far a wizard piece is towards being ready for review.

    Works from prefetched parts/transpositions/samples, so callers should
    prefetch those (see PieceDraftViewSet.get_queryset).
    """
    total = len(transposition_names)
    parts = {p.part_type.name: p for p in piece.parts.all()}
    part_progress = []
    for part_type in WIZARD_PART_TYPES:
        part = parts.get(part_type)
        done = (
            sorted(
                {
                    pt.transposition.name
                    for pt in part.transpositions.all()
                    if pt.transposition.name in transposition_names
                }
            )
            if part
            else []
        )
        part_progress.append(
            {
                "part_type": part_type,
                "done": len(done),
                "total": total,
                "missing": [n for n in transposition_names if n not in done],
            }
        )
    sample_count = 0
    for part in parts.values():
        if part.sample_audio:
            sample_count += 1
        sample_count += len(part.instrument_samples.all())
    has_accompaniment = bool(piece.accompaniment)
    complete = (
        all(p["done"] == p["total"] for p in part_progress)
        and has_accompaniment
        and sample_count >= MIN_SAMPLE_AUDIOS
    )
    steps_total = total * len(WIZARD_PART_TYPES) + 1 + MIN_SAMPLE_AUDIOS
    steps_done = (
        sum(p["done"] for p in part_progress)
        + int(has_accompaniment)
        + min(sample_count, MIN_SAMPLE_AUDIOS)
    )
    return {
        "parts": part_progress,
        "accompaniment": has_accompaniment,
        "sample_audios": sample_count,
        "sample_audios_required": MIN_SAMPLE_AUDIOS,
        "steps_done": steps_done,
        "steps_total": steps_total,
        "complete": complete,
    }


class ContributorSerializer(serializers.Serializer):
    username = serializers.CharField()
    name = serializers.CharField()


class DraftTranspositionSerializer(serializers.ModelSerializer):
    transposition = serializers.CharField(source="transposition.name")
    updated_by = serializers.CharField(
        source="updated_by.username", default=None, read_only=True
    )

    class Meta:
        model = PartTransposition
        fields = [
            "id",
            "transposition",
            "flatio",
            "is_generated",
            "updated_by",
            "updated_at",
        ]


class DraftTranspositionSummarySerializer(DraftTranspositionSerializer):
    """The same, without the (large) score itself, for list views."""

    class Meta(DraftTranspositionSerializer.Meta):
        fields = ["id", "transposition", "is_generated", "updated_by", "updated_at"]


class DraftInstrumentSampleSerializer(serializers.ModelSerializer):
    instrument = serializers.CharField(source="instrument.name")

    class Meta:
        model = PartInstrumentSample
        fields = ["id", "instrument", "sample_audio"]


class DraftPartSerializer(serializers.ModelSerializer):
    part_type = serializers.CharField(source="part_type.name")
    transpositions = DraftTranspositionSerializer(many=True)
    instrument_samples = DraftInstrumentSampleSerializer(many=True)

    class Meta:
        model = Part
        fields = [
            "id",
            "name",
            "part_type",
            "sample_audio",
            "instrument_samples",
            "transpositions",
        ]


class DraftPartSummarySerializer(DraftPartSerializer):
    transpositions = DraftTranspositionSummarySerializer(many=True)


class PieceDraftSerializer(serializers.ModelSerializer):
    composer = ComposerSerializer(allow_null=True, required=False)
    ensemble_type = serializers.CharField(source="ensemble_type.name")
    contributors = serializers.SerializerMethodField()
    created_by = serializers.CharField(
        source="created_by.username", default=None, read_only=True
    )
    parts = DraftPartSerializer(many=True, read_only=True)
    progress = serializers.SerializerMethodField()

    class Meta:
        model = Piece
        fields = [
            "id",
            "name",
            "slug",
            "status",
            "composer",
            "ensemble_type",
            "video",
            "audio",
            "accompaniment",
            "created_by",
            "contributors",
            "updated_at",
            "submitted_at",
            "parts",
            "progress",
        ]
        read_only_fields = [
            "slug",
            "status",
            "accompaniment",
            "updated_at",
            "submitted_at",
        ]

    def get_contributors(self, piece):
        return [
            {"username": u.username, "name": u.name or u.username}
            for u in piece.contributors.all()
        ]

    def get_progress(self, piece):
        names = self.context.get("transposition_names")
        if names is None:
            names = list(
                Transposition.objects.order_by("name").values_list("name", flat=True)
            )
        return draft_progress(piece, names)

    def validate_ensemble_type(self, value):
        try:
            return EnsembleType.objects.get(name=value)
        except EnsembleType.DoesNotExist:
            raise serializers.ValidationError(f"Unknown ensemble type {value!r}.")

    def _composer(self, data):
        if not data or not data.get("name", "").strip():
            return None
        composer, _ = Composer.objects.get_or_create(
            name=data["name"].strip(), defaults={"url": data.get("url") or ""}
        )
        if data.get("url") and composer.url != data["url"]:
            composer.url = data["url"]
            composer.save(update_fields=["url"])
        return composer

    def create(self, validated_data):
        user = self.context["request"].user
        piece = Piece.objects.create(
            name=validated_data["name"],
            composer=self._composer(validated_data.get("composer")),
            ensemble_type=validated_data["ensemble_type"]["name"],
            video=validated_data.get("video", ""),
            audio=validated_data.get("audio", ""),
            status=Piece.DRAFT,
            created_by=user,
        )
        piece.contributors.add(user)
        for part_type in WIZARD_PART_TYPES:
            Part.objects.create(
                name=f"{piece.name} {part_type}",
                piece=piece,
                part_type=PartType.objects.get(name=part_type),
            )
        return piece

    def update(self, piece, validated_data):
        if "name" in validated_data and validated_data["name"] != piece.name:
            old_name = piece.name
            piece.name = validated_data["name"]
            # Drafts aren't linked from anywhere yet, so keep the slug in step.
            from teleband.utils.fields import generate_slug_from_name

            generate_slug_from_name(piece, Piece)
            for part in piece.parts.all():
                if part.name.startswith(old_name):
                    part.name = piece.name + part.name[len(old_name) :]
                    part.save(update_fields=["name"])
        if "composer" in validated_data:
            piece.composer = self._composer(validated_data["composer"])
        if "ensemble_type" in validated_data:
            piece.ensemble_type = validated_data["ensemble_type"]["name"]
        for field in ("video", "audio"):
            if field in validated_data:
                setattr(piece, field, validated_data[field])
        piece.save()
        return piece


class PieceDraftSummarySerializer(PieceDraftSerializer):
    parts = DraftPartSummarySerializer(many=True, read_only=True)


class TranspositionWriteSerializer(serializers.Serializer):
    part_type = serializers.ChoiceField(choices=WIZARD_PART_TYPES)
    transposition = serializers.SlugRelatedField(
        slug_field="name", queryset=Transposition.objects.all()
    )
    # A Flat score as JSON (the "score-partwise" object Flat's getJSON gives).
    # Empty clears the transposition.
    flatio = serializers.CharField(allow_blank=True, allow_null=True)
    is_generated = serializers.BooleanField(default=False)
    # The updated_at the client last saw for this transposition (null if it
    # saw none). Saving over someone else's newer work is refused unless force.
    base_updated_at = serializers.DateTimeField(allow_null=True, required=False)

    MAX_FLATIO_CHARS = 2 * 1024 * 1024

    def validate_flatio(self, value):
        if not value:
            return None
        if len(value) > self.MAX_FLATIO_CHARS:
            raise serializers.ValidationError("That score is too large to save.")
        import json

        try:
            parsed = json.loads(value)
        except ValueError:
            raise serializers.ValidationError("flatio must be JSON.")
        if not isinstance(parsed, dict) or not (
            "score-partwise" in parsed or "scoreId" in parsed
        ):
            raise serializers.ValidationError(
                "flatio must be a Flat score (score-partwise) or a flat.io scoreId."
            )
        return value
