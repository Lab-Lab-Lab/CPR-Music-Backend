import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("instruments", "0006_delete_instrumentconfig"),
    ]

    operations = [
        migrations.CreateModel(
            name="InstrumentAlias",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("alias", models.CharField(max_length=255, unique=True)),
                (
                    "instrument",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="aliases",
                        to="instruments.instrument",
                    ),
                ),
            ],
            options={
                "ordering": ["alias"],
                "verbose_name_plural": "instrument aliases",
            },
        ),
    ]
