from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from runtime.api.server_state import RuntimeServerState
from runtime.config import RuntimeSettings


class RuntimeRequestHandler(BaseHTTPRequestHandler):
    state = RuntimeServerState()

    def _send_json(self, status_code: int, payload: dict | list):
        body = json.dumps(payload).encode('utf-8')
        self.send_response(status_code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.end_headers()
        self.wfile.write(body)

    def _bad_request(self, message: str):
        self._send_json(400, {'status': 'error', 'errors': [{'reason': message}], 'metadata': {}})

    def _not_found(self):
        self._send_json(404, {'status': 'error', 'errors': [{'reason': 'not_found'}], 'metadata': {}})

    def log_message(self, format, *args):  # noqa: A003
        return

    def do_GET(self):
        routes = self.state.app['routes']
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)
        try:
            if parsed.path == '/health':
                return self._send_json(200, self.state.health())
            if parsed.path == '/ready':
                return self._send_json(200, self.state.ready())
            if parsed.path == '/version':
                return self._send_json(200, self.state.version())
            if parsed.path == '/runs':
                tenant_id = params.get('tenant_id', [None])[0]
                limit_raw = params.get('limit', [None])[0]
                status = params.get('status', [None])[0]
                limit = int(limit_raw) if limit_raw else None
                return self._send_json(200, routes['/runs'](tenant_id=tenant_id, limit=limit, status=status))
            if parsed.path == '/run':
                run_id = params.get('run_id', [None])[0]
                if not run_id:
                    return self._bad_request('run_id_required')
                payload = routes['/run'](int(run_id))
                return self._send_json(200 if payload else 404, payload or {'status': 'error', 'errors': [{'reason': 'not_found'}], 'metadata': {}})
            if parsed.path == '/events':
                tenant_id = params.get('tenant_id', [None])[0]
                run_id_raw = params.get('run_id', [None])[0]
                run_id = int(run_id_raw) if run_id_raw else None
                event_type = params.get('event_type', [None])[0]
                return self._send_json(200, routes['/events'](tenant_id=tenant_id, run_id=run_id, event_type=event_type))
            if parsed.path == '/diagnostics':
                return self._send_json(200, routes['/diagnostics']())
            if parsed.path == '/operability/summary':
                return self._send_json(200, routes['/operability/summary']())
            if parsed.path == '/deployment/profiles':
                return self._send_json(200, routes['/deployment/profiles']())
            if parsed.path == '/deployment/post-install-checks':
                return self._send_json(200, routes['/deployment/post-install-checks']())
            if parsed.path == '/deployment/summary':
                return self._send_json(200, routes['/deployment/summary']())
            if parsed.path == '/connections':
                tenant_id = params.get('tenant_id', [None])[0]
                connector_id = params.get('connector_id', [None])[0]
                status = params.get('status', [None])[0]
                return self._send_json(200, routes['/connections'](tenant_id=tenant_id, connector_id=connector_id, status=status))
            if parsed.path == '/connections/detail':
                tenant_id = params.get('tenant_id', [None])[0]
                name = params.get('name', [None])[0]
                if not name:
                    return self._bad_request('name_required')
                payload = routes['/connections/detail'](tenant_id=tenant_id, name=name)
                return self._send_json(200 if payload else 404, payload or {'status': 'error', 'errors': [{'reason': 'not_found'}], 'metadata': {}})
            if parsed.path == '/connections/preflight':
                tenant_id = params.get('tenant_id', [None])[0]
                name = params.get('name', [None])[0]
                if not name:
                    return self._bad_request('name_required')
                return self._send_json(200, routes['/connections/preflight'](tenant_id=tenant_id, name=name))
            if parsed.path == '/connections/archive':
                tenant_id = params.get('tenant_id', [None])[0]
                name = params.get('name', [None])[0]
                if not name:
                    return self._bad_request('name_required')
                payload = routes['/connections/archive'](tenant_id=tenant_id, name=name)
                return self._send_json(200 if payload else 404, payload or {'status': 'error', 'errors': [{'reason': 'not_found'}], 'metadata': {}})
            if parsed.path == '/evidence':
                tenant_id = params.get('tenant_id', [None])[0]
                run_id_raw = params.get('run_id', [None])[0]
                run_id = int(run_id_raw) if run_id_raw else None
                status = params.get('status', [None])[0]
                return self._send_json(200, routes['/evidence'](tenant_id=tenant_id, run_id=run_id, status=status))
            if parsed.path == '/evidence/detail':
                evidence_id = params.get('evidence_id', [None])[0]
                if not evidence_id:
                    return self._bad_request('evidence_id_required')
                payload = routes['/evidence/detail'](int(evidence_id))
                return self._send_json(200 if payload else 404, payload or {'status': 'error', 'errors': [{'reason': 'not_found'}], 'metadata': {}})
            if parsed.path == '/readiness/run':
                connector_id = params.get('connector_id', [None])[0]
                tenant_id = params.get('tenant_id', [None])[0]
                profile = params.get('profile', [None])[0]
                return self._send_json(200, routes['/readiness/run'](connector_id=connector_id, tenant_id=tenant_id, profile=profile))
            if parsed.path == '/readiness/summary':
                connector_id = params.get('connector_id', [None])[0]
                tenant_id = params.get('tenant_id', [None])[0]
                profile = params.get('profile', [None])[0]
                return self._send_json(200, routes['/readiness/summary'](connector_id=connector_id, tenant_id=tenant_id, profile=profile))
            if parsed.path == '/edge/identity':
                return self._send_json(200, routes['/edge/identity']())
            if parsed.path == '/edge/profile':
                return self._send_json(200, routes['/edge/profile']())
            if parsed.path == '/edge/config':
                return self._send_json(200, routes['/edge/config']())
            if parsed.path == '/edge/register':
                return self._send_json(200, routes['/edge/register']())
            if parsed.path == '/edge/heartbeat':
                return self._send_json(200, routes['/edge/heartbeat']())
            if parsed.path == '/edge/config/payload':
                return self._send_json(200, routes['/edge/config/payload']())
            if parsed.path == '/edge/config/apply':
                return self._send_json(200, routes['/edge/config/apply']())
            if parsed.path == '/edge/status':
                return self._send_json(200, routes['/edge/status']())
            if parsed.path == '/edge/events':
                return self._send_json(200, routes['/edge/events']())
            return self._not_found()
        except ValueError as exc:
            return self._bad_request(str(exc))

    def do_POST(self):
        routes = self.state.app['routes']
        if self.path != '/execute':
            return self._not_found()
        length = int(self.headers.get('Content-Length', '0'))
        raw = self.rfile.read(length) if length else b'{}'
        try:
            payload = json.loads(raw.decode('utf-8'))
        except json.JSONDecodeError:
            return self._bad_request('invalid_json')
        if not isinstance(payload, dict):
            return self._bad_request('json_object_required')
        required = ['connector_id', 'operation']
        missing = [field for field in required if field not in payload]
        if missing:
            return self._bad_request('missing_fields:' + ','.join(missing))
        result = routes['/execute'](payload)
        code = 401 if result.get('status') == 'unauthorized' else 200
        return self._send_json(code, result)

    @classmethod
    def describe_http_surface(cls):
        return {
            'get_routes': ['/health', '/ready', '/version', '/runs', '/run', '/events', '/diagnostics', '/operability/summary', '/deployment/profiles', '/deployment/post-install-checks', '/deployment/summary', '/connections', '/connections/detail', '/connections/preflight', '/connections/archive', '/evidence', '/evidence/detail', '/readiness/run', '/readiness/summary', '/edge/identity', '/edge/profile', '/edge/config', '/edge/register', '/edge/heartbeat', '/edge/config/payload', '/edge/config/apply', '/edge/status', '/edge/events'],
            'post_routes': ['/execute'],
            'headers': ['Cache-Control', 'X-Content-Type-Options', 'X-Frame-Options', 'Referrer-Policy'],
            'supports': ['run_summary', 'run_timeline', 'event_correlation', 'connector_capabilities', 'connection_archive', 'run_status_filter', 'readiness_run', 'readiness_summary', 'readiness_family_summary', 'diagnostics_bundle', 'operability_summary', 'deployment_profiles', 'deployment_summary', 'post_install_checks', 'deployment_check_failures', 'support_flags', 'edge_identity', 'edge_profile', 'edge_registration', 'edge_heartbeat', 'edge_config_payload', 'edge_status_summary'],
        }


def run_server(settings: RuntimeSettings | None = None):
    settings = settings or RuntimeSettings()
    RuntimeRequestHandler.state = RuntimeServerState(settings=settings)
    return HTTPServer((settings.http_host, settings.http_port), RuntimeRequestHandler)
