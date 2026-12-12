from django.db import migrations

CONTACTS = [{'id': 'vanchiyoor', 'name': 'Vanchiyoor \xb7 Pattoor', 'phone': '919846024345', 'displayPhone': '+91 98460 24345', 'address': 'First floor, Thankom Towers, TC 82/1095, Pattoor \u2013 Vanchiyoor Road, Vanchiyoor, Thiruvananthapuram, Kerala 695035', 'mapQuery': 'SMS Motor Driving School Thankom Towers Pattoor Vanchiyoor Thiruvananthapuram', 'sources': ['https://threebestrated.in/sms-motor-driving-school-driving-schools-thiruvananthapuram-kl-hZ6ZB', 'https://www.youtube.com/channel/UCim3zub2QVXGBi4Fssm7sqA']}, {'id': 'kulathoor', 'name': 'Kulathoor', 'phone': '919745824345', 'displayPhone': '+91 97458 24345', 'address': '99/3619, Attipra, Kulathoor, Thiruvananthapuram, Kerala 695583', 'mapQuery': 'SMS Motors Driving School 99/3619 Attipra Kulathoor Thiruvananthapuram', 'sources': ['https://kazhakuttam.com/listing/sms-motors-driving-school-kulathoor/', 'https://www.youtube.com/channel/UCim3zub2QVXGBi4Fssm7sqA']}, {'id': 'peroorkada', 'name': 'Peroorkada', 'phone': '919605224345', 'displayPhone': '+91 96052 24345', 'address': 'Omkaram, Oolanpara, Oolampara Junction, Devapalan Nagar, Devi Nagar, Peroorkada, Thiruvananthapuram, Kerala 695005', 'mapQuery': 'SMS Motor Driving School Peroorkkada Omkaram Oolampara Junction Thiruvananthapuram', 'sources': ['https://drive91.in/thiruvananthapuram/akkulam/sms-motor-driving-school-peroorkkada', 'https://www.youtube.com/channel/UCim3zub2QVXGBi4Fssm7sqA']}, {'id': 'manacaud', 'name': 'Manacaud', 'phone': '919846024345', 'displayPhone': '+91 98460 24345', 'address': None, 'mapQuery': None, 'contactVia': 'Vanchiyoor main office', 'sources': ['https://drive91.in/schools?page=2'], 'note': 'Branch mentioned in a public listing and acknowledged by the owner; full address and direct phone awaiting owner details.'}, {'id': 'vembayam', 'name': 'Vembayam', 'phone': '919947124345', 'displayPhone': '+91 99471 24345', 'address': 'Vilayil Veedu, Koppam, Kuthirakulam P O, Vembayam - 695615', 'mapQuery': 'Vilayil Veedu, Koppam, Kuthirakulam P O, Vembayam 695615', 'sources': [], 'note': 'Address and contact number provided by the owner.'}]


def import_contacts(apps, schema_editor):
    Branch = apps.get_model("branches", "Branch")
    records = Branch.objects.using(schema_editor.connection.alias)
    for contact in CONTACTS:
        names = {"vanchiyoor": ["Vanchiyoor", "Vanchiyoor \u00b7 Pattoor"], "manacaud": ["Manacaud", "Manakkadu"]}.get(contact["id"], [contact["name"]])
        branch = records.filter(name__in=names).first()
        if branch is None:
            code = contact["id"]
            if records.filter(code=code).exists():
                continue
            branch = records.create(code=code, name=contact["name"])
        values = {"address": contact.get("address") or "", "phone": contact["phone"], "whatsapp": contact["phone"], "map_query": contact.get("mapQuery") or "", "contact_via": contact.get("contactVia") or ""}
        for field, value in values.items():
            if not getattr(branch, field):
                setattr(branch, field, value)
        branch.save()


class Migration(migrations.Migration):
    dependencies = [("branches", "0003_branch_address_branch_contact_via_branch_map_query_and_more")]
    operations = [migrations.RunPython(import_contacts, migrations.RunPython.noop)]
