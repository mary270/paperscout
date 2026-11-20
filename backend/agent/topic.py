"""The get_topic tool: reads the researcher's topic from memory.

The agent package does not import Django, so the tool is given a `read_topic` function
(papers.models.Topic.current_text in the app, a plain function in tests). In Week 1 the
judge was handed the topic directly; from the agent loop (W2-5) on, the model calls this
tool to read it.
"""

TOOL = {
    'name': 'get_topic',
    'description': (
        "Read the researcher's current research topic from memory. Call it before judging a "
        'paper, because the topic can change between papers. Takes no arguments. Returns '
        '{"ok": true, "topic": "..."}.'
    ),
    'parameters': {'type': 'object', 'properties': {}, 'additionalProperties': False},
}


def run_tool(read_topic, arguments=None):
    """Never raises: a failure goes back to the model as data."""
    try:
        topic = (read_topic() or '').strip()
    except Exception as error:  # noqa: BLE001 - any storage failure means the same here
        return {'ok': False, 'error': f'Could not read the topic: {error}'}
    if not topic:
        return {'ok': False, 'error': 'No research topic is set. Ask the user to set one.'}
    return {'ok': True, 'topic': topic}
