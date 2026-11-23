from django.db import connection
from django.db.models import OuterRef, Subquery
from rest_framework import generics, status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from agent.judge import FETCH_FAILED, INVALID_VERDICT, MODEL_UNAVAILABLE, JudgeError

from . import services
from .models import AgentRun, Paper, Topic, Verdict
from .serializers import (
    AgentRunSerializer,
    CorrectionSerializer,
    PaperSerializer,
    PasteSerializer,
    TopicSerializer,
)

# How each judge failure reaches the browser. A paper that cannot be fetched is the
# user's to fix (400); the model being down or giving no valid verdict is ours (503/502).
JUDGE_ERROR_STATUS = {
    FETCH_FAILED: status.HTTP_400_BAD_REQUEST,
    MODEL_UNAVAILABLE: status.HTTP_503_SERVICE_UNAVAILABLE,
    INVALID_VERDICT: status.HTTP_502_BAD_GATEWAY,
}


@api_view(['GET'])
def health(request):
    """Says the API is up and can reach its database. The frontend shows it in the header."""
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
        database = 'ok'
    except Exception:  # noqa: BLE001 - any database failure means the same thing here
        database = 'unavailable'
    status_code = 200 if database == 'ok' else 503
    body = {'status': 'ok' if status_code == 200 else 'error', 'database': database}
    return Response(body, status_code)


def error(message, kind, status_code):
    return Response({'error': message, 'kind': kind}, status=status_code)


def topic_body(topic):
    if topic is None:
        return {'text': Topic.current_text(), 'updated_at': None, 'is_default': True}
    return {'text': topic.text, 'updated_at': topic.created_at, 'is_default': False}


@api_view(['GET', 'PUT'])
def topic(request):
    """GET: the current research topic. PUT {"text": "..."}: replace it (the old one is
    kept in the history). Papers already judged keep the topic they were judged against."""
    if request.method == 'GET':
        return Response(topic_body(Topic.current()))
    form = TopicSerializer(data=request.data)
    if not form.is_valid():
        return error(str(form.errors['text'][0]), 'invalid_topic', status.HTTP_400_BAD_REQUEST)
    text = form.validated_data['text']
    current = Topic.current()
    if current is not None and current.text == text:
        return Response(topic_body(current))
    return Response(topic_body(Topic.objects.create(text=text)))


class PaperList(generics.ListAPIView):
    """GET: saved papers, newest first, each with its latest verdict.
    ?decision=keep or ?decision=skip filters by that verdict.

    POST {"paper": "<arXiv id or link>"}: judge the paper and save it (201). A paper that is
    saved already comes back as it is (200, "already_saved": true), with no model call.
    """

    serializer_class = PaperSerializer

    def get_queryset(self):
        papers = Paper.objects.prefetch_related('verdicts')
        decision = self.request.query_params.get('decision')
        if decision in ('keep', 'skip'):
            latest = Verdict.objects.filter(paper=OuterRef('pk')).order_by('-created_at', '-id')
            papers = papers.annotate(
                latest_decision=Subquery(latest.values('decision')[:1])
            ).filter(latest_decision=decision)
        return papers

    def post(self, request):
        paste = PasteSerializer(data=request.data)
        if not paste.is_valid():
            message = paste.errors['paper'][0]
            return error(str(message), 'invalid_id', status.HTTP_400_BAD_REQUEST)

        text = paste.validated_data['paper']
        try:
            paper = services.judge_and_save(text)
        except services.InvalidArxivId as invalid:
            return error(str(invalid), 'invalid_id', status.HTTP_400_BAD_REQUEST)
        except services.AlreadyJudged as already:
            body = {
                **PaperSerializer(already.paper).data,
                'already_saved': True,
                # Set when the pasted paper is a near-copy of this saved one.
                'duplicate': already.duplicate,
            }
            return Response(body, status=status.HTTP_200_OK)
        except JudgeError as failure:
            return error(failure.message, failure.kind, JUDGE_ERROR_STATUS[failure.kind])
        except services.LibraryOutOfSync as stale:
            return error(
                f'The library lists {stale} as saved, but the database does not. '
                'Run: python manage.py library sync',
                'library_out_of_sync',
                status.HTTP_409_CONFLICT,
            )

        body = {**PaperSerializer(paper).data, 'already_saved': False, 'duplicate': None}
        return Response(body, status=status.HTTP_201_CREATED)


class PaperDetail(generics.RetrieveAPIView):
    queryset = Paper.objects.prefetch_related('verdicts')
    serializer_class = PaperSerializer


@api_view(['POST'])
def correct(request, pk):
    """POST {"decision": "keep" | "skip", "note": "..."}: the user says the verdict was
    wrong. Adds a user verdict and remembers the correction for similar papers."""
    paper = Paper.objects.prefetch_related('verdicts').filter(pk=pk).first()
    if paper is None:
        return error('No saved paper has this id.', 'not_found', status.HTTP_404_NOT_FOUND)
    form = CorrectionSerializer(data=request.data)
    if not form.is_valid():
        messages = next(iter(form.errors.values()))
        return error(str(messages[0]), 'invalid_correction', status.HTTP_400_BAD_REQUEST)
    try:
        services.correct_paper(
            paper, form.validated_data['decision'], form.validated_data.get('note', '')
        )
    except services.CorrectionRefused as refused:
        return error(str(refused), 'invalid_correction', status.HTTP_400_BAD_REQUEST)
    paper = Paper.objects.prefetch_related('verdicts').get(pk=pk)
    return Response(PaperSerializer(paper).data, status=status.HTTP_201_CREATED)


@api_view(['POST'])
def make_crux(request, pk):
    """POST: make (or remake) the paper at a glance for a saved paper."""
    paper = Paper.objects.prefetch_related('verdicts').filter(pk=pk).first()
    if paper is None:
        return error('No saved paper has this id.', 'not_found', status.HTTP_404_NOT_FOUND)
    services.add_crux(paper)
    return Response(PaperSerializer(paper).data)


@api_view(['GET'])
def trace(request, pk):
    """GET: every step of the agent run that gave this paper's model verdict."""
    paper = Paper.objects.prefetch_related('verdicts').filter(pk=pk).first()
    if paper is None:
        return error('No saved paper has this id.', 'not_found', status.HTTP_404_NOT_FOUND)
    verdict = paper.latest_model_verdict
    run = (
        AgentRun.objects.prefetch_related('steps').filter(run_id=verdict.run_id).first()
        if verdict and verdict.run_id
        else None
    )
    if run is None:
        return error(
            'This paper was judged before PaperScout kept traces.',
            'no_trace',
            status.HTTP_404_NOT_FOUND,
        )
    return Response(AgentRunSerializer(run).data)


@api_view(['POST'])
def ask_view(request):
    """POST {"request": "..."}: the supervisor reads a free-text request, judges any papers
    in it, and ranks them or writes a digest when asked. Judging is done one paper at a
    time, so a request with many new papers takes a while (up to 15 papers)."""
    from agent.supervisor import RouterError

    from .ask import ask

    text = (request.data.get('request') or '').strip() if isinstance(request.data, dict) else ''
    if not text:
        return error(
            'Ask something, for example: which of these should I read first? 2611.17712 ...',
            'invalid_request',
            status.HTTP_400_BAD_REQUEST,
        )
    if len(text) > 4000:
        return error(
            'Keep the request under 4000 characters.',
            'invalid_request',
            status.HTTP_400_BAD_REQUEST,
        )
    try:
        return Response(ask(text))
    except RouterError as failure:
        return error(
            f'The supervisor could not read the request: {failure}',
            'model_unavailable',
            status.HTTP_503_SERVICE_UNAVAILABLE,
        )
