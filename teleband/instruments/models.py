import re

from django.db import models


class Transposition(models.Model):

    name = models.CharField(max_length=255)

    def __str__(self):
        return self.name


class Instrument(models.Model):

    name = models.CharField(max_length=255)
    transposition = models.ForeignKey(Transposition, on_delete=models.PROTECT)
    midi_program_number = models.PositiveSmallIntegerField(null=True, blank=True)

    def __str__(self):
        return self.name


# Spelled-out words that mean the same thing as a shorter form.
_PHRASES = [
    (re.compile(r"\b([a-g])\s*(?:-\s*)?(?:flat|♭)"), r"\1b"),
    (re.compile(r"\bbass\s+clef\b"), "bc"),
    (re.compile(r"\btreble(?:\s+clef)?\b"), "tc"),
    (re.compile(r"\b([tb])\.?\s*c\b\.?"), r"\1c"),
    (re.compile(r"\bsaxophones?\b"), "sax"),
]
# Chair or part numbers: "Trumpet 1", "2nd Clarinet", "Flute II".
# "Clarinet in Bb" means "Bb Clarinet".
_PART_NUMBER = re.compile(r"^(?:\d+|\d+(?:st|nd|rd|th)|ii|iii|iv|in)$")


def normalize_instrument_name(text):
    """Lowercase, spell flats as "b", drop punctuation and part numbers.

    "B♭ Clarinet 2" and "b-flat clarinet" both become "bb clarinet".
    """
    text = str(text or "").lower().replace("♭", "b").replace("♯", "#")
    text = text.replace("–", "-").replace("—", "-")
    for pattern, replacement in _PHRASES:
        text = pattern.sub(replacement, text)
    tokens = re.sub(r"[^a-z0-9#]+", " ", text).split()
    return " ".join(t for t in tokens if not _PART_NUMBER.match(t))


def _key(text):
    # Word order doesn't matter: "sax alto" matches "alto sax".
    return " ".join(sorted(normalize_instrument_name(text).split()))


class InstrumentAlias(models.Model):
    """Another name for an instrument, used to match what teachers type in
    a roster import ("tpt", "alto sax", "french horn") to an Instrument.

    Stored normalized (see normalize_instrument_name). Leave genuinely
    ambiguous names such as "baritone" (treble or bass clef? saxophone?)
    without an alias so they come back unmatched for the teacher to pick.
    """

    alias = models.CharField(max_length=255, unique=True)
    instrument = models.ForeignKey(
        Instrument, on_delete=models.CASCADE, related_name="aliases"
    )

    class Meta:
        ordering = ["alias"]
        verbose_name_plural = "instrument aliases"

    def save(self, *args, **kwargs):
        self.alias = normalize_instrument_name(self.alias)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.alias} → {self.instrument}"


class InstrumentMatcher:
    """Matches free-text instrument names to Instruments.

    Loads every instrument name and alias once, so matching a whole roster
    costs two queries. A name that could mean two instruments matches none.
    """

    def __init__(self):
        found = {}
        for instrument in Instrument.objects.all():
            found.setdefault(_key(instrument.name), set()).add(instrument)
        for alias in InstrumentAlias.objects.select_related("instrument"):
            found.setdefault(_key(alias.alias), set()).add(alias.instrument)
        self._by_key = {
            key: next(iter(instruments))
            for key, instruments in found.items()
            if len(instruments) == 1
        }

    def match(self, text):
        key = _key(text)
        return self._by_key.get(key) if key else None
