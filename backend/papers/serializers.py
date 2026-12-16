from rest_framework import serializers

from .models import Correction, Paper, Topic, Verdict


class VerdictSerializer(serializers.ModelSerializer):
    class Meta:
        model = Verdict
        fields = [
            'id',
            'source',
            'decision',
            'score',
            'reason',
            'provider',
            'model',
            'attempts',
            'input_tokens',
            'output_tokens',
            'latency_ms',
            'path',
            'fallback_used',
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
            'model_verdict',
            'crux',
            'crux_basis',
            'crux_error',
        ]

    model_verdict = serializers.SerializerMethodField()

    def get_verdict(self, paper):
        verdict = paper.latest_verdict
        return VerdictSerializer(verdict).data if verdict else None

    def get_model_verdict(self, paper):
        """The model's own verdict, shown next to a correction. None when the latest
        verdict is the model's (nothing was corrected)."""
        latest = paper.latest_verdict
        if latest is None or latest.source == Verdict.MODEL:
            return None
        verdict = paper.latest_model_verdict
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


class CorrectionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(
        choices=[Verdict.KEEP, Verdict.SKIP],
        error_messages={'invalid_choice': 'The decision must be keep or skip.'},
    )
    note = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=Correction.NOTE_MAX_LENGTH,
        trim_whitespace=True,
        error_messages={
            'max_length': f'Keep the note under {Correction.NOTE_MAX_LENGTH} characters.'
        },
    )
