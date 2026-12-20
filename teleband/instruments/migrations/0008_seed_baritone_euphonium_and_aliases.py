"""Add the missing clef of baritone and euphonium, and seed common
instrument aliases for roster imports.

Aliases are written already normalized (see normalize_instrument_name):
lowercase, flats as "b", "saxophone" as "sax", "bass clef" as "bc".
"baritone", "euphonium" and "bari" stay unmatched on purpose: they could be
treble or bass clef (or a saxophone), so the teacher picks.
"""

from django.db import migrations

NEW_INSTRUMENTS = [
    # name, transposition, General MIDI program (baritone horn = trombone)
    ("Baritone BC", "Concert Pitch BC", 58),
    ("Euphonium TC", "Bb", 58),
]

ALIASES = {
    "Bb Clarinet": ["clarinet", "clar", "cl", "bb clar"],
    "Bass Clarinet": ["bass clar", "bass cl"],
    "Eb Alto Clarinet": ["alto clarinet", "alto clar"],
    "Eb Soprano Clarinet": ["eb clarinet", "eb clar"],
    "Contrabass Clarinet": ["contra clarinet", "contrabass clar"],
    "Bb Trumpet": ["trumpet", "tpt", "trp"],
    "Bb Cornet": ["cornet"],
    "Bb Soprano Saxophone": ["soprano sax", "sop sax"],
    "Eb Alto Saxophone": ["alto sax", "asax"],
    "Bb Tenor Saxophone": ["tenor sax", "tsax"],
    "Eb Baritone Saxophone": ["bari sax", "baritone sax", "bsax"],
    "F Horn": ["horn", "french horn", "hn"],
    "Eb Alto Horn": ["alto horn"],
    "Trombone": ["tenor trombone", "tbn", "trb"],
    "Bass Trombone": ["bass tbn", "bass trb"],
    "Baritone TC": ["bari tc", "baritone horn tc"],
    "Baritone BC": ["bari bc", "baritone horn bc"],
    "Euphonium TC": ["euph tc"],
    "Euphonium BC": ["euph bc"],
    "Tuba": ["sousaphone", "bb tuba"],
    "String Bass": ["upright bass", "double bass", "contrabass", "stand up bass"],
    "Contrabassoon": ["contra bassoon"],
    "Flute": ["fl", "flt"],
    "Piccolo": ["picc"],
    "Oboe": ["ob"],
    "Bassoon": ["bsn"],
    "Violin": ["vln", "vn"],
    "Viola": ["vla"],
    "Cello": ["vc", "violoncello"],
    "Percussion": [
        "perc",
        "drums",
        "drum",
        "snare",
        "snare drum",
        "bass drum",
        "bells",
        "mallets",
        "mallet percussion",
        "xylophone",
        "marimba",
        "glockenspiel",
        "vibraphone",
        "drum set",
        "drumset",
    ],
    "Piano": ["keyboard", "keys", "pno"],
}


def seed(apps, schema_editor):
    Transposition = apps.get_model("instruments", "Transposition")
    Instrument = apps.get_model("instruments", "Instrument")
    InstrumentAlias = apps.get_model("instruments", "InstrumentAlias")

    for name, transposition_name, midi in NEW_INSTRUMENTS:
        transposition = Transposition.objects.filter(name=transposition_name).first()
        if transposition and not Instrument.objects.filter(name=name).exists():
            Instrument.objects.create(
                name=name, transposition=transposition, midi_program_number=midi
            )

    for name, aliases in ALIASES.items():
        instrument = Instrument.objects.filter(name=name).order_by("id").first()
        if instrument is None:
            continue
        for alias in aliases:
            InstrumentAlias.objects.get_or_create(
                alias=alias, defaults={"instrument": instrument}
            )


def unseed(apps, schema_editor):
    # The new instruments stay: students may already be assigned them.
    InstrumentAlias = apps.get_model("instruments", "InstrumentAlias")
    InstrumentAlias.objects.filter(
        alias__in=[a for aliases in ALIASES.values() for a in aliases]
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("instruments", "0007_instrumentalias"),
    ]

    operations = [migrations.RunPython(seed, unseed)]
