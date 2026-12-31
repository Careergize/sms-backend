from decimal import Decimal

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.scope import scope_queryset
from .models import FeePaymentProof, Student


class ReviewDecision(serializers.Serializer):
    decision = serializers.ChoiceField(choices=("approve", "reject"))
    note = serializers.CharField(max_length=300, required=False, allow_blank=True)
    legacy_credit = serializers.BooleanField(required=False)


class PaymentReviewCollectionAPIView(APIView):
    def get(self, request):
        proofs = scope_queryset(FeePaymentProof.objects.all(), request).select_related("student__branch")
        branch = request.query_params.get("branch")
        if branch:
            proofs = proofs.filter(student__branch_id=branch)
        if request.query_params.get("count") == "1":
            return Response({"pending_count": proofs.filter(review_status__in=("pending", "legacy")).count()},
                            headers={"Cache-Control": "no-store"})
        rows = [{
            "id": p.pk, "student": p.student.name, "student_code": p.student.code,
            "branch": p.student.branch.name, "branch_id": p.student.branch_id,
            "amount": p.amount, "reference": p.reference, "created_at": p.created_at,
            "status": p.review_status, "review_note": p.review_note, "reviewed_at": p.reviewed_at,
        } for p in proofs.defer("data")]
        return Response({"payments": rows, "pending_count": sum(
            p["status"] in (FeePaymentProof.ReviewStatus.PENDING, FeePaymentProof.ReviewStatus.LEGACY) for p in rows
        )}, headers={"Cache-Control": "no-store"})


class PaymentReviewAPIView(APIView):
    @transaction.atomic
    def post(self, request, identifier):
        form = ReviewDecision(data=request.data)
        form.is_valid(raise_exception=True)
        values = form.validated_data
        scoped = scope_queryset(FeePaymentProof.objects.all(), request)
        student_id = get_object_or_404(scoped.only("student_id"), pk=identifier).student_id
        student = get_object_or_404(Student.objects.select_for_update(), pk=student_id)
        proof = get_object_or_404(scoped.select_for_update(), pk=identifier)
        if proof.review_status not in (FeePaymentProof.ReviewStatus.PENDING, FeePaymentProof.ReviewStatus.LEGACY):
            return Response({"detail": "This payment has already been reviewed."}, status=status.HTTP_409_CONFLICT)
        note = values.get("note", "")
        if values["decision"] == "reject":
            if not note:
                raise serializers.ValidationError({"note": "Enter a reason for rejection."})
            proof.review_status = FeePaymentProof.ReviewStatus.REJECTED
        else:
            if proof.review_status == FeePaymentProof.ReviewStatus.LEGACY and "legacy_credit" not in values:
                raise serializers.ValidationError({"legacy_credit": "Confirm whether this payment is already included in the balance."})
            credit = proof.review_status != FeePaymentProof.ReviewStatus.LEGACY or values["legacy_credit"]
            if credit:
                if proof.reference and FeePaymentProof.objects.filter(
                    student=student, reference__iexact=proof.reference,
                    review_status=FeePaymentProof.ReviewStatus.APPROVED,
                ).exclude(pk=proof.pk).exists():
                    raise serializers.ValidationError({"detail": "A payment with this reference was already approved."})
                if student.total_fee is None or student.amount_paid is None:
                    raise serializers.ValidationError({"detail": "Set the student's total fee and amount paid before approving."})
                paid = student.amount_paid + proof.amount
                if paid > student.total_fee:
                    raise serializers.ValidationError({"detail": "This payment exceeds the outstanding balance. Check the account and receipt."})
                student.amount_paid = paid
                student.payment = Student.Payment.PAID if paid == student.total_fee else Student.Payment.UNPAID
                student.save(update_fields=["amount_paid", "payment"])
            proof.review_status = FeePaymentProof.ReviewStatus.APPROVED
        proof.reviewed_at = timezone.now()
        proof.reviewed_by = request.user
        proof.review_note = note
        proof.save(update_fields=["review_status", "reviewed_at", "reviewed_by", "review_note"])
        return Response({"status": proof.review_status}, headers={"Cache-Control": "no-store"})
