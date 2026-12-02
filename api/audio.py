import glob, hmac, json, os, re, shutil, subprocess, tempfile, time, urllib.parse
from importlib import metadata
from http.server import BaseHTTPRequestHandler
MAX_SECONDS = 240
MAX_BYTES = 3_800_000

class handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Default logging includes the entire URL, including the API key.
        pass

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
                # Look for the executable in the deployed environment, not just
                # the build machine's Python scripts directory.
                candidates = [shutil.which('deno')]
                try:
                    import deno
                    candidates.append(deno.find_deno_bin())
                except (ImportError, FileNotFoundError):
                    pass
                try:
                    dist = metadata.distribution('deno')
                    for item in dist.files or []:
                        if item.name == 'deno':
                            candidates.append(str(dist.locate_file(item)))
                except metadata.PackageNotFoundError:
                    pass
                runtime = next((p for p in candidates if p and os.path.isfile(p) and os.access(p, os.X_OK)), None)
                if runtime:
                    options['js_runtimes'] = {'deno': {'path': runtime}}
                    print('KAMUI runtime diagnostic: Deno executable found', flush=True)
                else:
                    print('KAMUI runtime diagnostic: Deno executable not present in deployed function; trying without it', flush=True)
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
