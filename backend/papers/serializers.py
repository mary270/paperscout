from rest_framework import serializers

from .models import Paper, Topic, Verdict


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


class TopicSerializer(serializers.Serializer):
    text = serializers.CharField(
        min_length=Topic.MIN_LENGTH,
        max_length=Topic.MAX_LENGTH,
        trim_whitespace=True,
        error_messages={
            'blank': 'Describe your research topic.',
            'required': 'Describe your research topic.',
            'min_length': (
                f'Describe your topic in at least {Topic.MIN_LENGTH} characters, so the judge '
                'has something to compare papers with.'
            ),
            'max_length': f'Keep the topic under {Topic.MAX_LENGTH} characters.',
        },
    )


class PasteSerializer(serializers.Serializer):
    paper = serializers.CharField(
        max_length=500,
        trim_whitespace=True,
        error_messages={
            'blank': 'Paste an arXiv link or id, for example 2401.12345.',
            'required': 'Paste an arXiv link or id, for example 2401.12345.',
        },
    )
