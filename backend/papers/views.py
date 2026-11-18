from django.db import connection
from rest_framework.decorators import api_view
from rest_framework.response import Response


@api_view(['GET'])
def health(request):
    """Says the API is up and can reach its database. The frontend shows it in the header."""
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
        database = 'ok'
    except Exception:  # noqa: BLE001 - any database failure means the same thing here
        database = 'unavailable'
    status = 200 if database == 'ok' else 503
    return Response({'status': 'ok' if status == 200 else 'error', 'database': database}, status)
