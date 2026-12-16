from django.conf import settings
from django.db import models


class Topic(models.Model):
    """The research topic papers are judged against: the agent's long-term memory of what
    the researcher cares about. Each edit adds a row, so the history is kept and every
    verdict can be traced to the topic it was judged against."""

    MIN_LENGTH = 20
    MAX_LENGTH = 1000

    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return self.text[:60]

    @classmethod
    def current(cls):
        """The newest topic. Before the first edit there is no row, and the starting topic
        from settings (RESEARCH_TOPIC) is used; it is saved only when edited."""
        return cls.objects.order_by('-created_at', '-id').first()

    @classmethod
    def current_text(cls):
        topic = cls.current()
        return topic.text if topic else settings.RESEARCH_TOPIC


class Paper(models.Model):
    """One arXiv paper, saved the first time it is judged."""

    arxiv_id = models.CharField(max_length=40, unique=True)  # without version: 2410.01234
    version = models.PositiveIntegerField()
    title = models.CharField(max_length=500)
    authors = models.JSONField(default=list)
    abstract = models.TextField()
    primary_category = models.CharField(max_length=40, blank=True)
    categories = models.JSONField(default=list)
    published = models.DateTimeField(null=True, blank=True)
    abs_url = models.URLField()
    pdf_url = models.URLField()
    comment = models.TextField(blank=True)
    # The paper at a glance (agent/crux.py): problem, gap, approach, results, limitations and
    # future work, each with its source. Empty until made; crux_error says why it failed.
    crux = models.JSONField(null=True, blank=True)
    crux_basis = models.CharField(max_length=20, blank=True)  # full_text or abstract_only
    crux_error = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f'{self.arxiv_id}: {self.title[:60]}'

    @property
    def latest_verdict(self):
        """The newest verdict. A paper gets more than one once corrections arrive (Week 2).

        Picked in Python from `verdicts.all()`, so a list that prefetched the verdicts makes
        no extra query per paper.
        """
        verdicts = list(self.verdicts.all())
        return max(verdicts, key=lambda v: (v.created_at, v.id), default=None)

    @property
    def latest_model_verdict(self):
        """The newest verdict the model gave, even when the user corrected it since."""
        verdicts = [v for v in self.verdicts.all() if v.source == Verdict.MODEL]
        return max(verdicts, key=lambda v: (v.created_at, v.id), default=None)


class Verdict(models.Model):
    KEEP = 'keep'
    SKIP = 'skip'
    DECISIONS = [(KEEP, 'Keep'), (SKIP, 'Skip')]
    MODEL = 'model'
    USER = 'user'
    SOURCES = [(MODEL, 'The model'), (USER, 'A correction by the user')]

    paper = models.ForeignKey(Paper, on_delete=models.CASCADE, related_name='verdicts')
    # Who gave it: the model, or the user correcting the model. A correction is a verdict
    # too, so the latest verdict is always the one that counts, and the history is kept.
    source = models.CharField(max_length=5, choices=SOURCES, default=MODEL)
    # The agent's path for a model verdict: clear or unclear (W2-5). Empty for older
    # verdicts and for the user's corrections.
    path = models.CharField(max_length=10, blank=True)
    run_id = models.CharField(max_length=20, blank=True)  # links to the agent log
    fallback_used = models.BooleanField(default=False)
    decision = models.CharField(max_length=4, choices=DECISIONS)
    score = models.FloatField()
    reason = models.TextField()
    topic = models.TextField()  # the topic it was judged against, which can change later
    # Which model gave it and what it cost, for the eval and the cost table.
    provider = models.CharField(max_length=20)
    model = models.CharField(max_length=100)
    attempts = models.PositiveSmallIntegerField(default=1)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    latency_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(score__gte=0) & models.Q(score__lte=1),
                name='verdict_score_between_0_and_1',
            ),
            models.CheckConstraint(
                condition=models.Q(decision__in=['keep', 'skip']), name='verdict_decision_valid'
            ),
        ]

    def __str__(self):
        return f'{self.decision} {self.score:.2f} for {self.paper.arxiv_id}'


class Correction(models.Model):
    """The user saying a verdict was wrong. It adds a user verdict to the paper (so the
    reading list shows the corrected decision) and is stored in the corrections memory, so
    find_similar_corrections can show it to the judge for similar papers later."""

    NOTE_MAX_LENGTH = 500

    paper = models.ForeignKey(Paper, on_delete=models.CASCADE, related_name='corrections')
    # The verdict that was corrected, and the user verdict that replaced it.
    corrected = models.ForeignKey(Verdict, on_delete=models.CASCADE, related_name='+')
    verdict = models.OneToOneField(Verdict, on_delete=models.CASCADE, related_name='correction')
    note = models.CharField(max_length=NOTE_MAX_LENGTH, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f'{self.corrected.decision} -> {self.verdict.decision} for {self.paper.arxiv_id}'


class AgentRun(models.Model):
    """One run of the agent on a pasted paper, for the trace view: its outcome and totals.
    A run that ended in a verdict is linked to it by run_id (Verdict.run_id)."""

    VERDICT = 'verdict'
    DUPLICATE = 'duplicate'
    ERROR = 'error'
    OUTCOMES = [(VERDICT, 'Verdict'), (DUPLICATE, 'Duplicate'), (ERROR, 'Error')]

    run_id = models.CharField(max_length=20, unique=True)
    # The paper judged, or the saved paper a duplicate copies. Empty for a failed run.
    paper = models.ForeignKey(
        Paper, null=True, blank=True, on_delete=models.SET_NULL, related_name='runs'
    )
    pasted = models.CharField(max_length=500)
    outcome = models.CharField(max_length=10, choices=OUTCOMES)
    path = models.CharField(max_length=10, blank=True)  # clear, unclear or duplicate
    error = models.CharField(max_length=500, blank=True)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    latency_ms = models.PositiveIntegerField(default=0)
    rate_limit_wait_ms = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f'{self.run_id} {self.outcome} {self.path}'


class AgentStep(models.Model):
    """One step of a run: a model call, a tool call (perhaps blocked), or a model switch."""

    run = models.ForeignKey(AgentRun, on_delete=models.CASCADE, related_name='steps')
    position = models.PositiveSmallIntegerField()
    kind = models.CharField(max_length=10)  # model, tool or switch
    name = models.CharField(max_length=100)
    status = models.CharField(max_length=10)  # see papers.trace.step_view
    summary = models.CharField(max_length=600)
    arguments = models.JSONField(null=True, blank=True)
    result = models.JSONField(null=True, blank=True)  # long strings cut (agent_log.clip)
    latency_ms = models.PositiveIntegerField(default=0)
    input_tokens = models.PositiveIntegerField(default=0)
    output_tokens = models.PositiveIntegerField(default=0)
    rate_limit_wait_ms = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['run', 'position']
        constraints = [
            models.UniqueConstraint(fields=['run', 'position'], name='one_step_per_position')
        ]

    def __str__(self):
        return f'{self.run.run_id} #{self.position} {self.name} ({self.status})'
