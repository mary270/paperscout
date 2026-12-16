from django.contrib import admin

from .models import Correction, Paper, Topic, Verdict


class VerdictInline(admin.TabularInline):
    model = Verdict
    extra = 0
    fields = [
        'source',
        'decision',
        'score',
        'reason',
        'provider',
        'model',
        'attempts',
        'created_at',
    ]
    readonly_fields = fields


@admin.register(Topic)
class TopicAdmin(admin.ModelAdmin):
    list_display = ['created_at', 'text']


@admin.register(Paper)
class PaperAdmin(admin.ModelAdmin):
    list_display = ['arxiv_id', 'title', 'primary_category', 'created_at']
    search_fields = ['arxiv_id', 'title']
    inlines = [VerdictInline]


@admin.register(Verdict)
class VerdictAdmin(admin.ModelAdmin):
    list_display = ['paper', 'decision', 'score', 'provider', 'created_at']
    list_filter = ['decision', 'provider']


@admin.register(Correction)
class CorrectionAdmin(admin.ModelAdmin):
    list_display = ['paper', 'corrected', 'verdict', 'note', 'created_at']
