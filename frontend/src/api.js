// Calls to the Django API. Paths start with /api, which Vite forwards to Django in
// development (vite.config.js).

const NOT_RUNNING =
  'Cannot reach the PaperScout API. Is the backend running (python manage.py runserver 8020)?'

export async function getHealth() {
  let response
  try {
    response = await fetch('/api/v1/health/')
  } catch {
    throw new Error(NOT_RUNNING)
  }
  // Vite answers 502/504 itself when Django is not running, and those replies are not JSON.
  // A 404 means some other server answered on the port (RunBoard's backend, for example).
  const body = await response.json().catch(() => null)
  if (body?.database === 'unavailable') {
    throw new Error('The API is up, but it cannot reach its database.')
  }
  if (!response.ok || body?.status !== 'ok') {
    throw new Error(NOT_RUNNING)
  }
  return body
}
