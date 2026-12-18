from django.contrib import admin
from reversion.admin import VersionAdmin

from .models import (
    EnsembleType,
    Composer,
    PartInstrumentSample,
    Piece,
    PartType,
    Part,
    PartTransposition,
)


@admin.register(EnsembleType)
class EnsembleTypeAdmin(VersionAdmin):
    list_display = ("id", "name")
    search_fields = ("name",)


@admin.register(Composer)
class ComposerAdmin(VersionAdmin):
    list_display = ("id", "name", "url")
    search_fields = ("name",)


@admin.register(Piece)
class PieceAdmin(VersionAdmin):
    list_display = (
        "id",
        "name",
        "slug",
        "status",
        "composer",
        "video",
        "audio",
        "date_composed",
        "ensemble_type",
        "updated_at",
    )
    list_filter = ("status", "composer", "date_composed", "ensemble_type")
    search_fields = ("name",)
    filter_horizontal = ("contributors",)
    raw_id_fields = ("created_by",)
    actions = ["publish", "send_back_to_draft"]

    @admin.action(description="Publish selected pieces")
    def publish(self, request, queryset):
        n = queryset.update(status=Piece.PUBLISHED)
        self.message_user(request, f"Published {n} piece(s).")

    @admin.action(description="Send selected pieces back to draft")
    def send_back_to_draft(self, request, queryset):
        n = queryset.update(status=Piece.DRAFT, submitted_at=None)
        self.message_user(request, f"Sent {n} piece(s) back to draft.")


@admin.register(PartType)
class PartTypeAdmin(VersionAdmin):
    list_display = ("id", "name")
    search_fields = ("name",)


@admin.register(Part)
class PartAdmin(VersionAdmin):
    list_display = ("id", "name", "part_type", "piece")
    list_filter = ("part_type", "piece")
    search_fields = ("name",)


@admin.register(PartTransposition)
class PartTranspositionAdmin(VersionAdmin):
    list_display = (
        "id",
        "part",
        "transposition",
        "is_generated",
        "updated_by",
        "updated_at",
    )
    list_filter = ("transposition", "is_generated")
    raw_id_fields = ("updated_by",)


@admin.register(PartInstrumentSample)
class PartInstrumentSampleAdmin(VersionAdmin):
    list_display = ("id", "part", "instrument", "sample_audio")
    list_filter = ("part", "instrument")
