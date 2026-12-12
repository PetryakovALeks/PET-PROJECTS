from django import forms

from django.utils import timezone

from bank.models import Employee, RetentionCampaign, RetentionContact



class ContactForm(forms.ModelForm):
    """Регистрация контакта менеджера с клиентом из зоны риска оттока."""

    class Meta:
        model = RetentionContact
        fields = ["campaign", "employee", "contact_date", "channel", "result", "stayed"]
        widgets = {"contact_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}

    def __init__(self, *args, client=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.client = client
        self.fields["employee"].queryset = Employee.objects.filter(is_active=True)
        campaigns = list(RetentionCampaign.objects.all())
        self.fields["campaign"].queryset = RetentionCampaign.objects.all()
        self.fields["stayed"].widget = forms.Select(choices=[("", "ещё неизвестно"), (True, "да"), (False, "нет")])
        # Периоды кампаний для скрипта на странице: при смене кампании дата подстраивается под её период.
        self.campaign_periods = {str(c.pk): [c.start_date.isoformat(), c.end_date.isoformat()] for c in campaigns}
        today = timezone.localdate()
        # Кампания, которая идёт сегодня; если её нет — шаблон покажет предупреждение.
        self.current_campaign = next((c for c in campaigns if c.start_date <= today <= c.end_date), None)
        self.last_campaign = campaigns[0] if campaigns else None
        if not self.is_bound:
            # Звонят, как правило, в день заполнения формы: подставляем сегодня
            # и текущую кампанию (если её нет — самую свежую, чтобы поле не было пустым).
            camp = self.current_campaign or self.last_campaign
            if camp:
                self.initial.setdefault("campaign", camp.pk)
            self.initial.setdefault("contact_date", today)

    def clean(self):
        data = super().clean()
        camp = data.get("campaign")
        if camp and RetentionContact.objects.filter(campaign=camp, client=self.client).exists():
            raise forms.ValidationError("С этим клиентом уже есть контакт в выбранной кампании")
        d = data.get("contact_date")
        if camp and d and not (camp.start_date <= d <= camp.end_date):
            self.add_error("contact_date", "Дата контакта должна попадать в период кампании")
        return data


class WhatIfForm(forms.Form):
    """Признаки клиента для расчёта вероятности оттока по обученной модели."""
    recency_days = forms.IntegerField(label="Дней с последней операции", min_value=0, initial=10)
    frequency_90d = forms.IntegerField(label="Операций за 90 дней", min_value=0, initial=30)
    monetary_90d = forms.DecimalField(label="Оборот за 90 дней, ₽", min_value=0, initial=150000)
    avg_balance = forms.DecimalField(label="Средний остаток, ₽", initial=80000)
    products_cnt = forms.IntegerField(label="Число продуктов", min_value=0, initial=2)
    has_card = forms.BooleanField(label="Есть карта", required=False, initial=True)
    is_active = forms.BooleanField(label="Активен в последний месяц", required=False, initial=True)
    tenure_months = forms.IntegerField(label="Стаж в банке, мес.", min_value=0, initial=36)
    age = forms.IntegerField(label="Возраст", min_value=18, max_value=100, initial=35)
    is_male = forms.BooleanField(label="Мужчина", required=False, initial=True)
