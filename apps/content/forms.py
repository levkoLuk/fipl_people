from django import forms

from apps.catalog.models import MaterialType, SemesterDiscipline
from apps.content.models import ArticleVersion, FileAttachment
from apps.content.validators import validate_attachment_size


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class AttachmentField(forms.FileField):
    widget = MultipleFileInput

    def clean(self, data, initial=None):
        if not data:
            return []
        uploads = data if isinstance(data, (list, tuple)) else [data]
        clean_file = super().clean
        return [clean_file(upload) for upload in uploads]


class AuthorVersionForm(forms.ModelForm):
    uploads = AttachmentField(
        label="Прикрепить файлы",
        required=False,
        max_length=200,
        validators=[validate_attachment_size],
        help_text="Можно выбрать несколько файлов. Они станут доступны после публикации.",
    )
    remove_files = forms.ModelMultipleChoiceField(
        label="Исключить из этой редакции",
        queryset=FileAttachment.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = ArticleVersion
        fields = ("semester_discipline", "material_type", "title", "content")
        widgets = {"content": forms.Textarea(attrs={"rows": 9})}
        help_texts = {"content": "Можно вставить текст и ссылки. HTML отображается обычным текстом."}

    def __init__(self, *args, source=None, **kwargs):
        if source is not None:
            kwargs["initial"] = {name: getattr(source, name) for name in self.Meta.fields}
        super().__init__(*args, **kwargs)
        self.fields["semester_discipline"].queryset = SemesterDiscipline.objects.filter(
            semester__is_active=True, discipline__is_active=True
        ).select_related("semester", "discipline")
        self.fields["material_type"].queryset = MaterialType.objects.active()
        if source is not None and source.attachments.exists():
            self.fields["remove_files"].queryset = source.attachments.all()
        else:
            del self.fields["remove_files"]


class SubmitForReviewForm(forms.Form):
    rights_confirmed = forms.BooleanField(
        label="Я имею право распространять этот материал и все его вложения."
    )


class CommentForm(forms.Form):
    content = forms.CharField(label="Текст комментария", max_length=5000, widget=forms.Textarea(attrs={"rows": 5}))
