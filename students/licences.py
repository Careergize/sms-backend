from copy import copy
from io import BytesIO
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import ZIP_DEFLATED, ZipFile

from django.db import transaction
from django.db.models import Prefetch
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils.html import escape
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.scope import scope_queryset
from .models import LicenceDocument, LicenceRecord, Student


STATUS_LABELS = {
    "ll-application-pending": "LL application pending",
    "ll-test-pending": "LL test pending",
    "ll-completed": "LL completed",
    "practice-in-progress": "Driving practice in progress",
    "dl-test-pending": "DL test pending",
    "dl-test-scheduled": "Driving test scheduled",
    "dl-test-failed": "Driving test failed",
    "dl-issued": "DL issued",
    "documents-pending": "Documents pending",
}


class LicenceRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = LicenceRecord
        exclude = ("id", "student")
        read_only_fields = ("updated_at", "awareness_completed_on")

    def validate(self, attrs):
        issue = attrs.get("ll_issue_date", getattr(self.instance, "ll_issue_date", None))
        expiry = attrs.get("ll_expiry_date", getattr(self.instance, "ll_expiry_date", None))
        if issue and expiry and expiry < issue:
            raise serializers.ValidationError({"ll_expiry_date": "Expiry must be on or after the issue date."})
        return attrs


class LicenceFilters(serializers.Serializer):
    q = serializers.CharField(max_length=120, required=False, allow_blank=True)
    branch = serializers.CharField(max_length=32, required=False, allow_blank=True)
    course = serializers.ChoiceField(choices=Student.Course.values, required=False, allow_blank=True)
    office = serializers.CharField(max_length=180, required=False, allow_blank=True)
    coordinator = serializers.CharField(max_length=120, required=False, allow_blank=True)
    status = serializers.ChoiceField(choices=list(STATUS_LABELS), required=False, allow_blank=True)
    ll_result = serializers.ChoiceField(choices=LicenceRecord.Result.values, required=False, allow_blank=True)
    dl_result = serializers.ChoiceField(choices=LicenceRecord.Result.values, required=False, allow_blank=True)
    awareness = serializers.ChoiceField(choices=("pending", "completed"), required=False, allow_blank=True)
    application_from = serializers.DateField(required=False)
    application_to = serializers.DateField(required=False)
    test_from = serializers.DateField(required=False)
    test_to = serializers.DateField(required=False)

    def validate(self, attrs):
        for group in ("application", "test"):
            start, end = attrs.get(f"{group}_from"), attrs.get(f"{group}_to")
            if start and end and start > end:
                raise serializers.ValidationError({f"{group}_to": "Choose an end date on or after the start date."})
        return attrs


def licence_data(student):
    record = getattr(student, "licence_record", None) or LicenceRecord(student=student)
    documents = {document.kind: document.name for document in record.documents.all()} if record.pk else {}
    data = dict(LicenceRecordSerializer(record).data)
    data["admission_date"] = data["admission_date"] or student.enrolled_on.isoformat()
    # Registration supplies the application number until an RTO value is recorded.
    data["ll_application"] = data["ll_application"] or student.parivahan_application_number
    statuses = []
    if not data["ll_application"]:
        statuses.append("ll-application-pending")
    elif record.ll_result == LicenceRecord.Result.PENDING:
        statuses.append("ll-test-pending")
    if record.ll_number:
        statuses.append("ll-completed")
    if record.practice_status == LicenceRecord.Practice.IN_PROGRESS:
        statuses.append("practice-in-progress")
    if record.dl_number:
        statuses.append("dl-issued")
    elif record.dl_result == LicenceRecord.Result.FAILED:
        statuses.append("dl-test-failed")
    elif record.dl_test_date and record.dl_result == LicenceRecord.Result.PENDING:
        statuses.append("dl-test-scheduled")
    elif not record.dl_test_date and (record.dl_application or record.practice_status == LicenceRecord.Practice.COMPLETED):
        statuses.append("dl-test-pending")
    if "ll" not in documents or "dl" not in documents:
        statuses.append("documents-pending")
    return {"record": data, "documents": documents, "statuses": statuses}


def licence_students():
    return Student.objects.select_related("branch", "instructor__branch", "licence_record").prefetch_related(
        Prefetch("licence_record__documents", queryset=LicenceDocument.objects.defer("data")),
    )


def student_row(student):
    return {
        "id": student.pk, "name": student.name, "code": student.code, "phone": student.phone,
        "parivahan_application_number": student.parivahan_application_number,
        "birth_date": student.birth_date,
        "address": student.address, "guardian_name": student.guardian_name,
        "branch": student.branch.name, "branch_code": student.branch_id, "course": student.course, "courses": student.course_codes,
        "course_label": student.course_names, "enrolled_on": student.enrolled_on,
        "instructor": student.instructor.name if student.instructor else None, **licence_data(student),
    }


def date_in_range(values, start, end):
    if not (start or end):
        return True
    start = start.isoformat() if start else ""
    end = end.isoformat() if end else "9999-12-31"
    return any(value and start <= value <= end for value in values)


def matches(row, filters):
    record = row["record"]
    awareness = "completed" if record["awareness_completed_on"] else "pending"
    if filters.get("awareness") and filters["awareness"] != awareness:
        return False
    search = filters.get("q", "").casefold()
    if search and not any(search in row[key].casefold() for key in ("name", "code", "phone")):
        return False
    for field in ("office", "coordinator"):
        if filters.get(field, "").casefold() not in record[field].casefold():
            return False
    if filters.get("status") and filters["status"] not in row["statuses"]:
        return False
    for field in ("ll_result", "dl_result"):
        if filters.get(field) and filters[field] != record[field]:
            return False
    return date_in_range(
        [record["ll_application_date"], record["dl_application_date"]],
        filters.get("application_from"), filters.get("application_to"),
    ) and date_in_range([record["dl_test_date"]], filters.get("test_from"), filters.get("test_to"))


class LicenceRegisterAPIView(APIView):
    def get(self, request, extension=None):
        allowed = set(LicenceFilters().fields)
        form = LicenceFilters(data={key: value for key, value in request.query_params.items() if key in allowed and value})
        form.is_valid(raise_exception=True)
        filters = form.validated_data
        rows = [student_row(student) for student in scope_queryset(licence_students(), request)]
        awareness_scope = [
            row for row in rows
            if (not filters.get("branch") or row["branch_code"] == filters["branch"])
            and (not filters.get("course") or filters["course"] in row["courses"])
            and matches(row, {key: value for key, value in filters.items() if key != "awareness"})
        ]
        completed = sum(bool(row["record"]["awareness_completed_on"]) for row in awareness_scope)
        summary = {"total": len(rows), "awareness_completed": completed, "awareness_pending": len(awareness_scope) - completed,
                   **{key: 0 for key in STATUS_LABELS}}
        for row in rows:
            for key in row["statuses"]:
                summary[key] += 1
        selected = [
            row for row in rows
            if (not filters.get("branch") or row["branch_code"] == filters["branch"])
            and (not filters.get("course") or filters["course"] in row["courses"]) and matches(row, filters)
        ]
        if extension:
            return export_register(selected, extension)
        return Response({"summary": summary, "rows": selected, "statuses": STATUS_LABELS},
                        headers={"Cache-Control": "no-store"})


class LicenceRecordAPIView(APIView):
    def get(self, request, identifier):
        return Response(student_row(get_object_or_404(scope_queryset(licence_students(), request), pk=identifier)),
                        headers={"Cache-Control": "no-store"})

    @transaction.atomic
    def patch(self, request, identifier):
        student = get_object_or_404(scope_queryset(Student.objects.all(), request), pk=identifier)
        record, _ = LicenceRecord.objects.get_or_create(student=student)
        serializer = LicenceRecordSerializer(record, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        files = {}
        for kind in (LicenceDocument.Kind.LL, LicenceDocument.Kind.DL, LicenceDocument.Kind.SUPPORTING):
            document = request.FILES.get(kind + "_document")
            if document is not None:
                files[kind] = validate_document(document)
        serializer.save()
        for kind, document in files.items():
            LicenceDocument.objects.update_or_create(record=record, kind=kind, defaults=document)
        return Response(status=204)


def validate_document(document):
    if document.size > 5 * 1024 * 1024:
        raise serializers.ValidationError({"document": "Each document must be 5 MB or smaller."})
    data = document.read()
    for signature, content_type in ((b"%PDF-", "application/pdf"), (b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg")):
        if data.startswith(signature):
            return {"name": document.name, "content_type": content_type, "data": data}
    raise serializers.ValidationError({"document": "Upload a PDF, PNG, or JPEG document."})


def document_response(student_id, kind):
    document = get_object_or_404(LicenceDocument, record__student_id=student_id, kind=kind)
    return attachment(BytesIO(document.data), document.name, document.content_type)


class LicenceDownloadAPIView(APIView):
    def get(self, request, identifier, kind):
        get_object_or_404(scope_queryset(Student.objects.all(), request), pk=identifier)
        return document_response(identifier, kind)


class LicenceForm14APIView(APIView):
    def get(self, request, identifier):
        student = get_object_or_404(scope_queryset(licence_students(), request), pk=identifier)
        return form14_pdf(student)


def attachment(buffer, filename, content_type):
    buffer.seek(0)
    response = FileResponse(buffer, filename=filename, as_attachment=True, content_type=content_type)
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def form14_pdf(student):
    record = getattr(student, "licence_record", None) or LicenceRecord(student=student)
    course_labels = dict(Student.Course.choices)
    course = ", ".join(course_labels.get(code, code) for code in student.course_codes)
    def form_date(value):
        return value.strftime("%d/%m/%Y") if value else ""

    completion = form_date(record.practice_completed_on)
    test_passed = record.dl_test_date if record.dl_result == LicenceRecord.Result.PASSED else None
    licence_details = " · ".join(str(value) for value in (record.dl_number, form_date(record.dl_issue_date), record.office) if value)
    styles = getSampleStyleSheet()
    normal = copy(styles["BodyText"])
    normal.fontName, normal.fontSize, normal.leading = "Helvetica", 9, 11
    normal.spaceBefore = normal.spaceAfter = 0
    heading = copy(styles["BodyText"])
    heading.fontName, heading.fontSize, heading.leading = "Helvetica-Bold", 10.5, 13
    heading.alignment = 1
    heading.spaceBefore = heading.spaceAfter = 0
    school = copy(styles["BodyText"])
    school.fontName, school.fontSize, school.leading = "Helvetica-Bold", 25, 28
    school.alignment = 1
    school.spaceBefore = school.spaceAfter = 0
    label = copy(styles["BodyText"])
    label.fontName, label.fontSize, label.leading = "Helvetica", 9, 11
    label.spaceBefore = label.spaceAfter = 0
    def cell(value, style=normal):
        return Paragraph(escape(str(value or "")).replace("\n", "<br/>"), style)

    rows = [
        [cell("3. Son / Wife / Daughter of", label), cell(record.form14_parent_name or student.guardian_name)],
        [cell("4. Address:\n(a) Permanent address", label), cell(student.address)],
        [cell("5. Date of Birth", label), cell(form_date(student.birth_date))],
        [cell("6. Class of vehicles for which training imparted", label), cell(course)],
        [cell("7. Date of Enrolment", label), cell(form_date(record.admission_date or student.enrolled_on))],
        [cell("8. Learner's licence number & date of its expiry", label), cell(" · ".join(str(value) for value in (record.ll_number, form_date(record.ll_expiry_date)) if value))],
        [cell("9. Date of Completion of the course", label), cell(completion)],
        [cell("10. Date of passing the test of competence to drive", label), cell(form_date(test_passed))],
        [cell("11. Driving Licence number and date of issue and the licensing authority which issued the licence", label), cell(licence_details)],
        [cell("12. Remarks", label), cell(record.remarks)],
        [cell("13. Signature of the licence holder / instructor", label), cell("\n")],
    ]
    # The photographed register uses one continuous two-column grid. Keep its
    # proportions and compact row heights so the entire form prints on one A4 page.
    table = Table(rows, colWidths=[300, 239], rowHeights=[43, 80, 35, 41, 35, 43, 39, 41, 57, 41, 43])
    table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.7, colors.black),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    buffer = BytesIO()
    logo_path = Path(__file__).resolve().parent / "assets" / "sms-logo.jpg"
    logo = Image(str(logo_path), width=120, height=78, kind="proportional")
    school_header = [
        cell("SMS DRIVING SCHOOL", school),
        cell("RECOGNISED BY GOVERNMENT", heading),
        cell("VANCHIYOOR-PATTOOR ROAD, TRIVANDRUM - 695035", heading),
        cell("PH: 9846024345, 9495564345", heading),
    ]
    header = Table([[logo, school_header]], colWidths=[132, 407], rowHeights=[86])
    header.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (1, 0), (1, 0), "CENTER"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
    ]))
    top_fields = Table([
        [cell("Register for the year ........................................................", normal), ""],
        [Paragraph(f"1. Enrolment Number<br/><b>{escape(student.code)}</b>", normal), ""],
        [Paragraph(f"2. Name of the trainee with his / her photograph<br/><b>{escape(student.name)}</b>", normal), ""],
    ], colWidths=[427, 112], rowHeights=[38, 35, 35])
    top_fields.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BOX", (1, 0), (1, 2), 0.8, colors.black),
        ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    form_title = styles["Heading2"]
    form_title.fontName, form_title.fontSize, form_title.leading = "Helvetica-Bold", 13, 16
    form_title.alignment = 1
    form_title.spaceBefore = form_title.spaceAfter = 0
    subheading = styles["BodyText"]
    subheading.fontName, subheading.fontSize, subheading.leading = "Helvetica-Bold", 10, 12
    subheading.alignment = 1
    subheading.spaceBefore = subheading.spaceAfter = 0
    register_heading = styles["BodyText"]
    register_heading.fontName, register_heading.fontSize, register_heading.leading = "Helvetica-Bold", 10, 12
    register_heading.alignment = 1
    register_heading.spaceBefore = register_heading.spaceAfter = 0
    story = [header, Spacer(1, 10), Paragraph("FORM 14", form_title), Spacer(1, 6),
             Paragraph("1[See rule 27 (a)]", subheading), Spacer(1, 20),
             Paragraph("REGISTER SHOWING THE ENROLMENT OF TRAINEE(S) IN THE DRIVING SCHOOL ESTABLISHMENTS.", register_heading),
             Spacer(1, 11), top_fields, Spacer(1, 4), table]
    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=28, rightMargin=28, topMargin=20, bottomMargin=16).build(story)
    return attachment(buffer, f"form-14-{student.code}.pdf", "application/pdf")


def export_register(rows, extension):
    headings = ["Student", "ID", "Mobile", "Branch", "Course", "Admission date", "RTO office", "Coordinator",
                "LL application", "LL application date", "LL test date", "LL result", "LL number", "LL expiry",
                "DL application", "DL application date", "DL test date", "DL result", "DL number", "Status", "Updated"]
    data = [headings]
    for row in rows:
        record = row["record"]
        data.append([row["name"], row["code"], row["phone"], row["branch"], row["course_label"], row["enrolled_on"],
                     *[record[key] for key in ("office", "coordinator", "ll_application", "ll_application_date",
                                               "ll_test_date", "ll_result", "ll_number", "ll_expiry_date",
                                               "dl_application", "dl_application_date", "dl_test_date", "dl_result", "dl_number")],
                     ", ".join(STATUS_LABELS[key] for key in row["statuses"]), record["updated_at"]])
    buffer = BytesIO()
    if extension == "xlsx":
        write_workbook(buffer, data)
        return attachment(buffer, "licence-register.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    body.fontSize, body.leading = 8, 10
    columns = (0, 1, 3, 6, 12, 16, 18, 19)
    table = Table([[Paragraph(escape(str(row[index] or "")), body) for index in columns] for row in data],
                  colWidths=[113, 75, 95, 90, 106, 70, 100, 120], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dce7f5")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f6fa")]),
    ]))
    SimpleDocTemplate(buffer, pagesize=landscape(A4), leftMargin=24, rightMargin=24).build([
        Paragraph("Licence &amp; RTO register", styles["Title"]), table,
    ])
    return attachment(buffer, "licence-register.pdf", "application/pdf")


def write_workbook(buffer, rows):
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    relationships = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    package = "http://schemas.openxmlformats.org/package/2006/relationships"
    worksheet = Element("worksheet", xmlns=main)
    grid = SubElement(worksheet, "sheetData")
    for row in rows:
        line = SubElement(grid, "row")
        for value in row:
            cell = SubElement(line, "c", t="inlineStr")
            SubElement(SubElement(cell, "is"), "t").text = "".join(
                character for character in str(value or "") if ord(character) >= 32 or character in "\t\n\r"
            )
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
          <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
          <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
          <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
        </Types>""")
        archive.writestr("_rels/.rels", f'<Relationships xmlns="{package}"><Relationship Id="rId1" Type="{relationships}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        archive.writestr("xl/workbook.xml", f'<workbook xmlns="{main}" xmlns:r="{relationships}"><sheets><sheet name="Licence register" sheetId="1" r:id="rId1"/></sheets></workbook>')
        archive.writestr("xl/_rels/workbook.xml.rels", f'<Relationships xmlns="{package}"><Relationship Id="rId1" Type="{relationships}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        archive.writestr("xl/worksheets/sheet1.xml", tostring(worksheet, encoding="utf-8"))
