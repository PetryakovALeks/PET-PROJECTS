from django.contrib import admin

from .models import Branch, Employee, Product, RetentionCampaign, Segment, TrainingRun


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display = ("branch_id", "name", "city", "opened_on")


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("product_code", "name", "product_type", "is_active")


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = ("last_name", "first_name", "position", "branch", "is_active")
    list_filter = ("branch", "is_active")


@admin.register(RetentionCampaign)
class CampaignAdmin(admin.ModelAdmin):
    list_display = ("name", "start_date", "end_date")


@admin.register(Segment)
class SegmentAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "description")


@admin.register(TrainingRun)
class TrainingRunAdmin(admin.ModelAdmin):
    list_display = ("created_at", "user", "best_algorithm", "rows", "churn_share", "model_file")
    readonly_fields = [f.name for f in TrainingRun._meta.fields]
