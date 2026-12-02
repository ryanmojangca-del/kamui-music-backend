import hmac, json, os, re, urllib.parse
from http.server import BaseHTTPRequestHandler

def video_id(value):
    try:
        p = urllib.parse.urlsplit(value)
        if p.scheme not in ('http', 'https') or p.username or p.password or p.port not in (None, 80, 443): return None
        host = (p.hostname or '').lower()
        if host == 'youtu.be': candidate = p.path.strip('/').split('/')[0]
        elif host in ('youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com'):
            if p.path == '/watch': candidate = urllib.parse.parse_qs(p.query).get('v', [''])[0]
            elif p.path.startswith(('/shorts/', '/live/')): candidate = p.path.split('/')[2]
            else: return None
        else: return None
        return candidate if re.fullmatch(r'[A-Za-z0-9_-]{11}', candidate or '') else None
    except (ValueError, IndexError): return None

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        p = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        key, supplied = os.environ.get('KAMUI_API_KEY', ''), p.get('key', [''])[0]
        if not key or not hmac.compare_digest(key, supplied): return self.reply(403, {'success':False,'error':'Unauthorized or missing server key'})
        vid = video_id(p.get('url', [''])[0])
        if not vid: return self.reply(400, {'success':False,'error':'Invalid YouTube URL'})
        base = os.environ.get('PUBLIC_BASE_URL', '').rstrip('/')
        try:
            u = urllib.parse.urlsplit(base)
            if u.scheme != 'https' or not u.hostname or u.username or u.password or u.path or u.query or u.fragment: raise ValueError('bad URL')
        except ValueError:
            return self.reply(500, {'success':False,'error':'Set PUBLIC_BASE_URL to your HTTPS deployment origin'})
        audio_url = base + '/api/audio?' + urllib.parse.urlencode({'id':vid, 'key':key})
        self.reply(200, {'success':True, 'url':audio_url, 'title':'YouTube audio'})
    def reply(self, code, value):
        body=json.dumps(value).encode(); self.send_response(code); self.send_header('Content-Type','application/json'); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(body)
