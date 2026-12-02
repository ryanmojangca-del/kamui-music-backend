import glob, hashlib, hmac, json, os, platform, re, shutil, subprocess, tempfile, time, urllib.parse, zipfile
from http.server import BaseHTTPRequestHandler
MAX_SECONDS = 240
MAX_BYTES = 3_800_000

WHEEL_HASH = 'b1d1318e7deda8efd593aefa8b565a827fe71cf83aeff09d3a5ceb047444ca18'
BINARY_HASH = '368bca08999e02c6911b8f248167b582276b1f547db5712b6e736d7eda1dbda7'
WHEEL_MEMBER = 'deno-2.9.8.data/scripts/deno'

def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()

def bundled_deno():
    if platform.system() != 'Linux' or platform.machine().lower() not in ('x86_64', 'amd64'):
        raise RuntimeError('Bundled Deno requires Linux x86_64')
    dest = os.path.join(tempfile.gettempdir(), 'kamui-deno-2.9.8')
    if os.path.isfile(dest) and os.access(dest, os.X_OK) and sha256_file(dest) == BINARY_HASH:
        return dest
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    parts = [os.path.join(root, 'deno-part-01.bin'), os.path.join(root, 'deno-part-02.bin')]
    if not all(os.path.isfile(p) for p in parts):
        raise RuntimeError('Deno bundle parts missing from function; check GitHub files and Vercel includeFiles')
    with tempfile.TemporaryDirectory(prefix='kamui-deno-') as work:
        wheel_path = os.path.join(work, 'deno.whl')
        with open(wheel_path, 'wb') as out:
            for part in parts:
                with open(part, 'rb') as inp:
                    shutil.copyfileobj(inp, out, 1024 * 1024)
        if sha256_file(wheel_path) != WHEEL_HASH:
            raise RuntimeError('Deno bundle checksum mismatch')
        candidate = os.path.join(work, 'deno')
        with zipfile.ZipFile(wheel_path) as wheel, wheel.open(WHEEL_MEMBER) as inp, open(candidate, 'wb') as out:
            shutil.copyfileobj(inp, out, 1024 * 1024)
        if sha256_file(candidate) != BINARY_HASH:
            raise RuntimeError('Deno executable checksum mismatch')
        os.chmod(candidate, 0o755)
        result = subprocess.run([candidate, '--version'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10, check=True)
        print('KAMUI runtime diagnostic:', result.stdout.decode('utf-8', 'replace').splitlines()[0], flush=True)
        os.replace(candidate, dest)
    return dest

def prepare_cookie_file(tmp):
    cookies = os.environ.get('YOUTUBE_COOKIES', '')
    if not cookies:
        raise RuntimeError('YOUTUBE_COOKIES secret is not configured')
    cookies = cookies.replace('\r\n', '\n').replace('\r', '\n')
    if not (cookies.startswith('# Netscape HTTP Cookie File') or cookies.startswith('# HTTP Cookie File')):
        raise RuntimeError('YOUTUBE_COOKIES must be a Netscape cookie file')
    path = os.path.join(tmp, 'youtube-cookies.txt')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
        f.write(cookies.rstrip('\n') + '\n')
    return path

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        p = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        key, supplied = os.environ.get('KAMUI_API_KEY', ''), p.get('key', [''])[0]
        if not key or not hmac.compare_digest(key, supplied): return self.error_json(403, 'Unauthorized or missing server key')
        vid = p.get('id', [''])[0]
        if not re.fullmatch(r'[A-Za-z0-9_-]{11}', vid): return self.error_json(400, 'Invalid video ID')
        try:
            import yt_dlp
            import imageio_ffmpeg
            deadline = time.monotonic() + 50
            def check(progress):
                if time.monotonic() > deadline: raise TimeoutError('Download took too long')
            with tempfile.TemporaryDirectory(prefix='kamui-') as tmp:
                options = {'quiet':True, 'no_warnings':True, 'noplaylist':True, 'skip_download':True, 'socket_timeout':10, 'retries':0}
                options['cookiefile'] = prepare_cookie_file(tmp)
                print('KAMUI cookie diagnostic: secret loaded', flush=True)
                deno_path = bundled_deno()
                options['js_runtimes'] = {'deno': {'path': deno_path}}
                print('KAMUI runtime diagnostic: bundled Deno is ready', flush=True)
                with yt_dlp.YoutubeDL(options) as ydl:
                    info = ydl.extract_info('https://www.youtube.com/watch?v='+vid, download=False)
                duration = info.get('duration') if info else None
                if not isinstance(duration, (int, float)) or not 0 < duration <= MAX_SECONDS:
                    return self.error_json(400, 'Only videos up to 4 minutes with known duration are supported')
                options.update({'skip_download':False, 'format':'bestaudio/best', 'outtmpl':tmp+'/source.%(ext)s', 'max_filesize':35_000_000, 'progress_hooks':[check]})
                with yt_dlp.YoutubeDL(options) as ydl:
                    ydl.download(['https://www.youtube.com/watch?v='+vid])
                candidates = [f for f in glob.glob(tmp+'/source.*') if os.path.isfile(f) and not f.endswith(('.part','.ytdl'))]
                if len(candidates) != 1: raise RuntimeError('No audio file was downloaded')
                result = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-hide_banner', '-loglevel', 'error', '-i', candidates[0], '-vn', '-codec:a', 'libmp3lame', '-b:a', '96k', '-f', 'mp3', tmp+'/audio.mp3'], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=20, check=True)
                if os.path.getsize(tmp+'/audio.mp3') > MAX_BYTES: return self.error_json(413, 'Audio exceeds the function response limit')
                with open(tmp+'/audio.mp3','rb') as f: data=f.read()
                if len(data) < 1000: raise RuntimeError('Audio conversion failed')
                self.send_response(200); self.send_header('Content-Type','audio/mpeg'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(data))); self.end_headers(); self.wfile.write(data)
        except Exception as exc:
            print('audio error:', type(exc).__name__, str(exc)[:500])
            self.error_json(502, 'Audio extraction or conversion failed; check Vercel function logs')
    def error_json(self, code, message):
        body=json.dumps({'success':False,'error':message}).encode(); self.send_response(code); self.send_header('Content-Type','application/json'); self.send_header('Cache-Control','no-store'); self.end_headers(); self.wfile.write(body)
