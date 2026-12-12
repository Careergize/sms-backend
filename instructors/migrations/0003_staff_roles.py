from django.db import migrations


def create_roles(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    User = apps.get_model("auth", "User")
    groups = {name: Group.objects.using(schema_editor.connection.alias).get_or_create(name=name)[0]
              for name in ("Manager", "Reception", "Instructor")}
    for user in User.objects.using(schema_editor.connection.alias).filter(is_staff=True):
        if user.is_superuser or user.username == "admin":
            user.groups.add(groups["Manager"])


class Migration(migrations.Migration):
    dependencies = [("instructors", "0002_instructor_emergency_contact_number"), ("auth", "0012_alter_user_first_name_max_length")]
    operations = [migrations.RunPython(create_roles, migrations.RunPython.noop)]
