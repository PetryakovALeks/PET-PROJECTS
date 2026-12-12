"""Вспомогательные функции для выполнения аналитических SQL-запросов."""
from django.db import connection


def fetch_all(sql, params=None):
    """Выполняет запрос и возвращает список словарей {колонка: значение}."""
    with connection.cursor() as cur:
        cur.execute(sql, params or [])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def fetch_one(sql, params=None):
    rows = fetch_all(sql, params)
    return rows[0] if rows else {}


def fetch_value(sql, params=None):
    with connection.cursor() as cur:
        cur.execute(sql, params or [])
        row = cur.fetchone()
        return row[0] if row else None


def last_features_date():
    """Последняя дата, на которую рассчитана витрина признаков клиентов."""
    return fetch_value("SELECT max(calc_date) FROM mart.client_features")


def last_risk_date():
    return fetch_value("SELECT max(calc_date) FROM mart.credit_risk")


def active_model_id():
    return fetch_value("SELECT model_id FROM mart.churn_model WHERE is_active ORDER BY model_id DESC LIMIT 1")
