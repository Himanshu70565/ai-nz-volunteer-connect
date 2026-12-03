from django.db import migrations


def seed(apps, schema_editor):
    from opportunities.categories import CATEGORIES

    Category = apps.get_model("opportunities", "Category")
    for i, (name, slug, icon, keywords) in enumerate(CATEGORIES):
        Category.objects.update_or_create(slug=slug, defaults=dict(name=name, icon=icon, keywords=keywords, order=i))


class Migration(migrations.Migration):
    dependencies = [("opportunities", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
