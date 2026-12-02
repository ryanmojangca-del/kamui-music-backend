import hmac, json, os, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        params = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        key = os.environ.get('KAMUI_API_KEY', '')
        supplied = params.get('key', [''])[0]
        if not key or not hmac.compare_digest(key, supplied):
            return self.reply(403, {'success': False, 'error': 'Unauthorized or missing server key'})
        q = params.get('q', [''])[0].strip()
        if not q or len(q) > 200:
            return self.reply(400, {'success': False, 'error': 'Invalid search term'})
        # Experimental shortcut: reuse the currently functioning search endpoint.
        url = 'https://roblox-audio-proxy.vercel.app/api/search?' + urllib.parse.urlencode({'q': q})
        try:
            req = urllib.request.Request(url, headers={'User-Agent':'KamuiMusic/1.0'})
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = r.read(1_000_001)
            if len(raw) > 1_000_000: raise ValueError('Search response too large')
            result = json.loads(raw)
            if not isinstance(result, dict) or result.get('success') is not True or not isinstance(result.get('videos'), list):
                raise ValueError('Invalid search response')
            videos = [{'title': str(v.get('title', 'Untitled'))[:200], 'url': v['url']} for v in result['videos'][:20] if isinstance(v, dict) and isinstance(v.get('url'), str)]
            self.reply(200, {'success': True, 'videos': videos})
        except Exception as exc:
            print('search error:', type(exc).__name__, str(exc)[:300])
            self.reply(502, {'success': False, 'error': 'Search provider failed'})
    def reply(self, code, value):
        body = json.dumps(value).encode()
        self.send_response(code); self.send_header('Content-Type', 'application/json'); self.send_header('Cache-Control', 'no-store'); self.end_headers(); self.wfile.write(body)
