from django import forms
from django.contrib import admin
from rest_framework import serializers

from accounts.roles import staff_role
from .models import Winner
from .winners import winner_photo


class WinnerForm(forms.ModelForm):
    photo = forms.FileField(required=False, help_text="JPG, PNG or WebP, up to 3 MB. Required for a new winner.")

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if photo:
            try:
                return winner_photo(photo)
            except serializers.ValidationError as error:
                raise forms.ValidationError(error.detail)
        if not self.instance.pk:
            raise forms.ValidationError("Choose a winner photo.")
        return None

    def save(self, commit=True):
        winner = super().save(commit=False)
        if self.cleaned_data.get("photo") is not None:
            winner.photo_data = self.cleaned_data["photo"]
        if commit:
            winner.save()
        return winner

    class Meta:
        model = Winner
        fields = ("name", "caption", "photo", "is_active", "display_order")


@admin.register(Winner)
class WinnerAdmin(admin.ModelAdmin):
    form = WinnerForm
    list_display = ("name", "is_active", "display_order", "updated_at")
    list_filter = ("is_active",)
    search_fields = ("name", "caption")

    def has_module_permission(self, request):
        return staff_role(request.user) == "manager"

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return self.has_module_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_delete_permission(self, request, obj=None):
        return self.has_module_permission(request)
