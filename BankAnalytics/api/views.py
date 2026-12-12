"""REST API аналитической системы (только чтение). Документация по адресу /api/."""
from django.db.models import Q
from rest_framework import viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.response import Response

from bank import queries
from bank.models import Client, LoanAgreement, LoanSchedule

from .permissions import section
from .serializers import ClientSerializer, LoanSerializer, ScheduleSerializer


class ClientViewSet(viewsets.ReadOnlyModelViewSet):
    """Клиенты банка. Поиск: ?q=фамилия"""
    serializer_class = ClientSerializer
    permission_classes = [section("customers")]

    def get_queryset(self):
        qs = Client.objects.select_related("branch")
        q = self.request.query_params.get("q")
        if q:
            qs = qs.filter(Q(last_name__icontains=q) | Q(first_name__icontains=q))
        return qs


class LoanViewSet(viewsets.ReadOnlyModelViewSet):
    """Кредитные договоры. Фильтр: ?status=ACTIVE|OVERDUE|CLOSED"""
    serializer_class = LoanSerializer
    permission_classes = [section("credit")]

    def get_queryset(self):
        qs = LoanAgreement.objects.select_related("client", "product")
        st = self.request.query_params.get("status")
        return qs.filter(status=st) if st else qs

    @action(detail=True)
    def schedule(self, request, pk=None):
        """График платежей по договору из представления v_loan_schedule"""
        rows = LoanSchedule.objects.filter(agreement_id=pk).order_by("pay_no")
        return Response(ScheduleSerializer(rows, many=True).data)


@api_view(["GET"])
@permission_classes([section("dashboard")])
def summary(request):
    """Ключевые показатели сводной панели"""
    s = queries.summary()
    return Response({k: (float(v) if hasattr(v, "as_integer_ratio") and not isinstance(v, int) else v)
                     for k, v in s.items()})


@api_view(["GET"])
@permission_classes([section("churn")])
def churn_risk(request):
    """Клиенты в зоне риска оттока. Параметр level=HIGH|MEDIUM|ALL"""
    rows = queries.churn_risk_list(request.query_params.get("level", "HIGH"))
    return Response([{"client_id": r["client_id"], "name": r["name"], "branch": r["branch"],
                      "segment": r["segment"], "churn_prob": float(r["churn_prob"]), "risk_level": r["risk_level"]}
                     for r in rows])


@api_view(["GET"])
@permission_classes([section("kpi")])
def kpi(request):
    """План и факт KPI по филиалам за последний месяц (или ?period=YYYY-MM-01)"""
    period = request.query_params.get("period") or queries.kpi_periods()[0]
    return Response([{**r, "plan_value": float(r["plan_value"] or 0), "fact_value": float(r["fact_value"]),
                      "pct": float(r["pct"] or 0)} for r in queries.kpi_table(period)])


@api_view(["GET"])
@permission_classes([section("kpi")])
def kpi_forecast(request):
    """Прогноз выполнения плана KPI на следующий месяц по всем филиалам (самые проблемные первыми)"""
    from dashboard.forecast import warnings
    return Response([{**w, "period": w["period"].isoformat()} for w in warnings()])
