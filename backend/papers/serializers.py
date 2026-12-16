from rest_framework import serializers

from .models import Paper, Verdict


class VerdictSerializer(serializers.ModelSerializer):
    class Meta:
        model = Verdict
        fields = [
            'id',
            'decision',
            'score',
            'reason',
            'provider',
            'model',
            'attempts',
            'input_tokens',
            'output_tokens',
            'latency_ms',
            'created_at',
        ]


class PaperSerializer(serializers.ModelSerializer):
    verdict = serializers.SerializerMethodField()

    class Meta:
        model = Paper
        fields = [
            'id',
            'arxiv_id',
            'version',
            'title',
            'authors',
            'abstract',
            'primary_category',
            'categories',
            'published',
            'abs_url',
            'pdf_url',
            'created_at',
            'verdict',
        ]

    def get_verdict(self, paper):
        verdict = paper.latest_verdict
        return VerdictSerializer(verdict).data if verdict else None


class PasteSerializer(serializers.Serializer):
    paper = serializers.CharField(
        max_length=500,
        trim_whitespace=True,
        error_messages={
            'blank': 'Paste an arXiv link or id, for example 2401.12345.',
            'required': 'Paste an arXiv link or id, for example 2401.12345.',
        },
    )
