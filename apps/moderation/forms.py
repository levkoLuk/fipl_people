from django import forms

from apps.moderation.models import FeedbackMessage, Report


class ReportForm(forms.ModelForm):
    description = forms.CharField(label="Подробности", max_length=5000, required=False, widget=forms.Textarea(attrs={"rows": 5}))

    class Meta:
        model = Report
        fields = ("reason", "description")


class FeedbackForm(forms.ModelForm):
    message = forms.CharField(label="Сообщение", max_length=5000, widget=forms.Textarea(attrs={"rows": 6}))

    class Meta:
        model = FeedbackMessage
        fields = ("subject", "message")
