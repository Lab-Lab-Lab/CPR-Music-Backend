from django.contrib import admin
from reversion.admin import VersionAdmin

from .models import Instrument, InstrumentAlias, Transposition


@admin.register(Transposition)
class TranspositionAdmin(VersionAdmin):
    list_display = ("id", "name")
    search_fields = ("name",)


class InstrumentAliasInline(admin.TabularInline):
    model = InstrumentAlias
    extra = 1
    help_text = (
        "Other names teachers may type for this instrument in a roster "
        "import, e.g. “tpt” or “alto sax”. Case, punctuation, part numbers "
        "and word order don't matter."
    )


@admin.register(Instrument)
class InstrumentAdmin(VersionAdmin):
    list_display = ("id", "name", "transposition")
    list_filter = ("transposition",)
    search_fields = ("name", "aliases__alias")
    inlines = [InstrumentAliasInline]


@admin.register(InstrumentAlias)
class InstrumentAliasAdmin(admin.ModelAdmin):
    list_display = ("alias", "instrument")
    list_select_related = ("instrument",)
    list_filter = ("instrument",)
    search_fields = ("alias", "instrument__name")
    autocomplete_fields = ("instrument",)
