from io import BytesIO
import warnings

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from PIL import Image, ImageOps, UnidentifiedImageError
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.roles import staff_role
from .models import Winner

MAX_PHOTO_BYTES = 3 * 1024 * 1024


def winner_photo(upload):
    if not upload.size or upload.size > MAX_PHOTO_BYTES:
        raise serializers.ValidationError("Choose a JPG, PNG or WebP photo up to 3 MB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(upload)
            if image.format not in {"JPEG", "PNG", "WEBP"} or image.width * image.height > 20_000_000:
                raise ValueError
            image.verify()
            upload.seek(0)
            image = ImageOps.exif_transpose(Image.open(upload))
            image.thumbnail((1600, 2000))
            if image.mode in {"RGBA", "LA"} or "transparency" in image.info:
                rgba = image.convert("RGBA")
                background = Image.new("RGB", rgba.size, "white")
                background.paste(rgba, mask=rgba.getchannel("A"))
                image = background
            else:
                image = image.convert("RGB")
            output = BytesIO()
            image.save(output, format="JPEG", quality=85, optimize=True)
            return output.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise serializers.ValidationError("Choose a valid JPG, PNG or WebP photo with at most 20 million pixels.") from None


class WinnerManagerPermission(BasePermission):
    def has_permission(self, request, view):
        return staff_role(request.user) == "manager"


class WinnerCollectionPermission(BasePermission):
    def has_permission(self, request, view):
        role = staff_role(request.user)
        return role == "manager" or (role == "reception" and request.method in ("GET", "HEAD", "OPTIONS", "POST"))


class WinnerSerializer(serializers.ModelSerializer):
    photo = serializers.FileField(write_only=True, required=False)
    photo_url = serializers.SerializerMethodField()
    is_active = serializers.BooleanField(default=True)

    def get_photo_url(self, winner):
        return f"/api/catalog/winners/{winner.pk}/photo/?v={winner.updated_at.timestamp():.6f}"

    def validate_photo(self, upload):
        return winner_photo(upload)

    def validate(self, attrs):
        if self.instance is None and "photo" not in attrs:
            raise serializers.ValidationError({"photo": "Choose a winner photo."})
        return attrs

    def create(self, validated_data):
        validated_data["photo_data"] = validated_data.pop("photo")
        return super().create(validated_data)

    def update(self, instance, validated_data):
        if "photo" in validated_data:
            validated_data["photo_data"] = validated_data.pop("photo")
        return super().update(instance, validated_data)

    class Meta:
        model = Winner
        fields = ("id", "name", "caption", "photo", "photo_url", "is_active", "display_order", "created_at", "updated_at")
        read_only_fields = ("id", "photo_url", "created_at", "updated_at")


class WinnerCollectionAPIView(APIView):
    permission_classes = [WinnerCollectionPermission]

    def get(self, request):
        winners = Winner.objects.defer("photo_data")
        if staff_role(request.user) == "reception":
            winners = winners.filter(is_active=True)
        return Response(WinnerSerializer(winners, many=True).data, headers={"Cache-Control": "no-store"})

    def post(self, request):
        data = request.data
        if staff_role(request.user) == "reception":
            data = {key: request.data[key] for key in ("name", "caption", "photo") if key in request.data}
            data.update(is_active=True, display_order=0)
        serializer = WinnerSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_201_CREATED, headers={"Cache-Control": "no-store"})


class WinnerDetailAPIView(APIView):
    permission_classes = [WinnerManagerPermission]

    def patch(self, request, identifier):
        serializer = WinnerSerializer(get_object_or_404(Winner, pk=identifier), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, headers={"Cache-Control": "no-store"})

    def delete(self, request, identifier):
        winner = get_object_or_404(Winner, pk=identifier)
        winner.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class PublicWinnersAPIView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        records = WinnerSerializer(Winner.objects.filter(is_active=True).defer("photo_data")[:12], many=True).data
        return Response([{key: row[key] for key in ("id", "name", "caption", "photo_url")} for row in records],
                        headers={"Cache-Control": "no-store"})


class WinnerPhotoAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, identifier):
        records = Winner.objects.all()
        if staff_role(request.user) != "manager":
            records = records.filter(is_active=True)
        winner = get_object_or_404(records, pk=identifier)
        response = HttpResponse(bytes(winner.photo_data), content_type="image/jpeg")
        response["Cache-Control"] = "no-store"
        response["Content-Disposition"] = 'inline; filename="winner.jpg"'
        response["X-Content-Type-Options"] = "nosniff"
        return response
