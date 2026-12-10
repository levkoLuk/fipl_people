from django import forms
from django.core.validators import FileExtensionValidator
from django.core.exceptions import ValidationError
from django.forms import BaseFormSet, formset_factory

from apps.catalog.models import MaterialType, SemesterDiscipline
from apps.content.ai import ai_suggestions_available
from apps.content.models import ArticleVersion, FileAttachment
from apps.content.validators import validate_attachment_size

AI_TOGGLE_HELP = (
    "Файлы отправляются внешнему AI-провайдеру, выбранному администратором. "
    "Отключите для конфиденциальных материалов."
)


def _ai_enabled_field() -> forms.BooleanField:
    return forms.BooleanField(
        label="AI-подсказки",
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={"class": "ai-toggle"}),
        help_text=AI_TOGGLE_HELP,
    )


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
    ai_enabled = _ai_enabled_field()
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
    publish_now = forms.BooleanField(
        label="Опубликовать сразу",
        required=False,
        help_text="Если отмечено, материал попадёт в каталог без отдельной проверки.",
    )
    field_order = (
        "semester_discipline",
        "material_type",
        "title",
        "lesson_number",
        "uploads",
        "content",
        "remove_files",
        "publish_now",
    )

    class Meta:
        model = ArticleVersion
        fields = ("semester_discipline", "material_type", "title", "lesson_number", "content")
        widgets = {"content": forms.Textarea(attrs={"rows": 9})}
        help_texts = {
            "content": "Если прикреплён файл, это поле можно оставить пустым. Можно вставить текст и ссылки.",
        }

    def __init__(self, *args, source=None, can_publish=False, **kwargs):
        if source is not None:
            kwargs["initial"] = {name: getattr(source, name) for name in self.Meta.fields}
        super().__init__(*args, **kwargs)
        if not ai_suggestions_available():
            self.fields.pop("ai_enabled", None)
        if not can_publish:
            self.fields.pop("publish_now", None)
        self.fields["semester_discipline"].queryset = SemesterDiscipline.objects.filter(
            semester__is_active=True, discipline__is_active=True
        ).select_related("semester", "discipline")
        self.fields["material_type"].queryset = MaterialType.objects.active()
        if source is not None and source.attachments.exists():
            self.fields["remove_files"].queryset = source.attachments.all()
        else:
            del self.fields["remove_files"]
        if "ai_enabled" in self.fields:
            self.fields = {"ai_enabled": self.fields.pop("ai_enabled"), **self.fields}


class BulkMaterialForm(forms.Form):
    """Общие поля массовой загрузки: пара «семестр — дисциплина» и тип."""

    ai_enabled = _ai_enabled_field()
    semester_discipline = forms.ModelChoiceField(
        label="Семестр и дисциплина",
        queryset=SemesterDiscipline.objects.none(),
        help_text="Все материалы будут добавлены в выбранную пару.",
    )
    material_type = forms.ModelChoiceField(
        label="Тип материала",
        queryset=MaterialType.objects.none(),
        help_text="Применяется ко всем материалам; можно изменить в отдельной строке.",
    )
    publish_now = forms.BooleanField(
        label="Опубликовать сразу",
        required=False,
        help_text="Если отмечено, материалы попадут в каталог без отдельной проверки.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not ai_suggestions_available():
            self.fields.pop("ai_enabled", None)
        self.fields["semester_discipline"].queryset = SemesterDiscipline.objects.filter(
            semester__is_active=True, discipline__is_active=True
        ).select_related("semester", "discipline")
        self.fields["material_type"].queryset = MaterialType.objects.active()


class BulkMaterialRowForm(forms.Form):
    """Один материал в массовой загрузке."""

    title = forms.CharField(
        label="Название",
        max_length=300,
        required=False,
        help_text="Если оставить пустым, будет использовано имя файла без расширения.",
    )
    material_type = forms.ModelChoiceField(
        label="Тип материала",
        queryset=MaterialType.objects.none(),
        required=False,
        empty_label=None,
        help_text="Меняется вместе с общим типом; можно выбрать другой для отдельного материала.",
    )
    lesson_number = forms.IntegerField(
        label="Номер занятия",
        min_value=1,
        max_value=2_147_483_647,
        required=False,
        help_text="Необязательно. Определяет порядок лекций и семинаров в каталоге.",
    )
    content = forms.CharField(
        label="Содержание",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Необязательно: текст или ссылки.",
    )
    file = AttachmentField(
        label="Файлы",
        required=False,
        max_length=200,
        validators=[validate_attachment_size],
        help_text="Можно выбрать несколько файлов или оставить пустым, если добавлено содержание.",
    )
    field_order = ("title", "material_type", "lesson_number", "file", "content")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["material_type"].queryset = MaterialType.objects.active()


class BaseBulkMaterialFormSet(BaseFormSet):
    """Пропускает пустые строки и проверяет заполненные."""

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        filled = 0
        for form in self.forms:
            data = getattr(form, "cleaned_data", None)
            if not data:
                continue
            uploads = data.get("file") or []
            title = (data.get("title") or "").strip()
            content = (data.get("content") or "").strip()
            if not (uploads or title or content):
                continue
            if not uploads and not content:
                raise ValidationError(
                    f"Для материала «{title}» прикрепите файл или добавьте содержание."
                )
            if not uploads and not title:
                raise ValidationError(
                    "Укажите название материала, у которого нет файла."
                )
            filled += 1
        if not filled:
            raise ValidationError("Добавьте хотя бы один материал.")


BulkMaterialFormSet = formset_factory(
    BulkMaterialRowForm,
    formset=BaseBulkMaterialFormSet,
    extra=3,
)


class SubmitForReviewForm(forms.Form):
    rights_confirmed = forms.BooleanField(
        label="Я имею право распространять этот материал и все его вложения."
    )


class TabUploadForm(SubmitForReviewForm):
    ai_enabled = _ai_enabled_field()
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
    content = forms.CharField(
        label="Содержание",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Необязательно: общее описание для выбранных файлов. AI может предложить текст.",
    )
    publish_now = forms.BooleanField(
        label="Опубликовать сразу",
        required=False,
        help_text="Если отмечено, материалы попадут в каталог без отдельной проверки.",
    )
    field_order = (
        "ai_enabled",
        "uploads",
        "lesson_number",
        "content",
        "publish_now",
        "rights_confirmed",
    )

    def __init__(self, *args, numbered=False, can_publish=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not ai_suggestions_available():
            self.fields.pop("ai_enabled", None)
        self.fields["rights_confirmed"].label = "Я имею право распространять выбранные файлы."
        if not numbered:
            del self.fields["lesson_number"]
        if not can_publish:
            del self.fields["publish_now"]


class CommentForm(forms.Form):
    content = forms.CharField(label="Текст комментария", max_length=5000, widget=forms.Textarea(attrs={"rows": 5}))
