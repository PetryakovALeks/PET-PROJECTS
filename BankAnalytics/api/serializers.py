from rest_framework import serializers

from bank.models import Client, LoanAgreement, LoanSchedule


class ClientSerializer(serializers.ModelSerializer):
    branch = serializers.CharField(source="branch.name")

    class Meta:
        model = Client
        fields = ["client_id", "last_name", "first_name", "middle_name", "birth_date", "gender", "phone", "city",
                  "branch", "client_since"]


class LoanSerializer(serializers.ModelSerializer):
    client = serializers.CharField(source="client.full_name")
    product = serializers.CharField(source="product.name")

    class Meta:
        model = LoanAgreement
        fields = ["agreement_id", "agreement_no", "client", "product", "signed_on", "amount", "rate", "term_months",
                  "status"]


class ScheduleSerializer(serializers.ModelSerializer):
    class Meta:
        model = LoanSchedule
        fields = ["pay_no", "pay_date", "payment", "interest", "principal", "rest_after"]
