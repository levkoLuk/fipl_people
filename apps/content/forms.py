from django import forms
from django.core.validators import FileExtensionValidator

from apps.catalog.models import MaterialType, SemesterDiscipline
from apps.content.models import ArticleVersion, FileAttachment
from apps.content.validators import validate_attachment_size


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class AttachmentField(forms.FileField):
    widget = MultipleFileInput

    def clean(self, data, initial=None):
        clean_file = super().clean
        if not data:
            clean_file(data, initial)
            return []
        uploads = data if isinstance(data, (list, tuple)) else [data]
        return [clean_file(upload) for upload in uploads]


class AuthorVersionForm(forms.ModelForm):
    uploads = AttachmentField(
        label="Прикрепить файлы",
        required=False,
        max_length=200,
        validators=[validate_attachment_size],
        help_text="Можно прикрепить один или несколько файлов, например PDF или Word.",
    )
    remove_files = forms.ModelMultipleChoiceField(
        label="Исключить из этой редакции",
        queryset=FileAttachment.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    field_order = ("semester_discipline", "material_type", "title", "lesson_number", "uploads", "content", "remove_files")

    class Meta:
        model = ArticleVersion
        fields = ("semester_discipline", "material_type", "title", "lesson_number", "content")
        widgets = {"content": forms.Textarea(attrs={"rows": 9})}
        help_texts = {
            "content": "Если прикреплён файл, это поле можно оставить пустым. Можно вставить текст и ссылки.",
        }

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


class TabUploadForm(SubmitForReviewForm):
    uploads = AttachmentField(
        label="Файлы PDF или Word",
        max_length=200,
        validators=[
            FileExtensionValidator(("pdf", "doc", "docx"), message="Выберите файл PDF, DOC или DOCX."),
            validate_attachment_size,
        ],
        widget=MultipleFileInput(attrs={"accept": ".pdf,.doc,.docx"}),
        help_text="Можно выбрать несколько файлов. Названия материалов берутся из имён файлов.",
    )
    lesson_number = forms.IntegerField(
        label="Номер занятия (необязательно)",
        min_value=1,
        max_value=2_147_483_647,
        required=False,
        help_text="Будет указан для всех выбранных файлов.",
    )
    field_order = ("uploads", "lesson_number", "rights_confirmed")

    def __init__(self, *args, numbered=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["rights_confirmed"].label = "Я имею право распространять выбранные файлы."
        if not numbered:
            del self.fields["lesson_number"]


class CommentForm(forms.Form):
    content = forms.CharField(label="Текст комментария", max_length=5000, widget=forms.Textarea(attrs={"rows": 5}))
