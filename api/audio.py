import glob, hashlib, hmac, json, os, platform, re, shutil, subprocess, tempfile, time, urllib.parse, zipfile
import asyncio
MAX_SECONDS = 2400
MAX_BYTES = 35_000_000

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

MAX_SOURCE_BYTES = 150_000_000
PROCESSING_DEADLINE = 255

class RequestError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message
        super().__init__(message)

def produce_audio(vid, tmp):
    import yt_dlp
    import imageio_ffmpeg
    deadline = time.monotonic() + PROCESSING_DEADLINE
    def check(progress):
        if time.monotonic() > deadline:
            raise TimeoutError('Download took too long')
        if (progress.get('downloaded_bytes') or 0) > MAX_SOURCE_BYTES:
            raise RequestError(413, 'Source audio exceeds the size limit')
    options = {
        'quiet': True, 'no_warnings': True, 'noplaylist': True,
        'skip_download': True, 'socket_timeout': 15, 'retries': 0,
        'cookiefile': prepare_cookie_file(tmp),
        'js_runtimes': {'deno': {'path': bundled_deno()}},
    }
    url = 'https://www.youtube.com/watch?v=' + vid
    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=False)
    duration = info.get('duration') if info else None
    if not isinstance(duration, (int, float)) or not 0 < duration <= MAX_SECONDS:
        raise RequestError(400, 'Only videos up to 40 minutes with known duration are supported')
    options.update({
        'skip_download': False, 'format': 'bestaudio/best',
        'outtmpl': os.path.join(tmp, 'source.%(ext)s'),
        'max_filesize': MAX_SOURCE_BYTES, 'progress_hooks': [check],
    })
    with yt_dlp.YoutubeDL(options) as ydl:
        ydl.download([url])
    candidates = [f for f in glob.glob(os.path.join(tmp, 'source.*'))
                  if os.path.isfile(f) and not f.endswith(('.part', '.ytdl'))]
    if len(candidates) != 1:
        raise RuntimeError('No audio file was downloaded')
    if os.path.getsize(candidates[0]) > MAX_SOURCE_BYTES:
        raise RequestError(413, 'Source audio exceeds the size limit')
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('Processing took too long')
    output = os.path.join(tmp, 'audio.mp3')
    subprocess.run([
        imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-hide_banner', '-loglevel', 'error',
        '-i', candidates[0], '-vn', '-codec:a', 'libmp3lame', '-b:a', '96k', '-f', 'mp3', output,
    ], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=remaining, check=True)
    size = os.path.getsize(output)
    if size < 1000:
        raise RuntimeError('Audio conversion failed')
    if size > MAX_BYTES:
        raise RequestError(413, 'Converted audio exceeds the size limit')
    return output

async def json_error(send, status, message):
    payload = json.dumps({'success': False, 'error': message}).encode('utf-8')
    await send({'type': 'http.response.start', 'status': status, 'headers': [
        (b'content-type', b'application/json'), (b'cache-control', b'no-store')]})
    await send({'type': 'http.response.body', 'body': payload, 'more_body': False})

async def app(scope, receive, send):
    if scope['type'] == 'lifespan':
        while True:
            msg = await receive()
            if msg['type'] == 'lifespan.startup':
                await send({'type': 'lifespan.startup.complete'})
            elif msg['type'] == 'lifespan.shutdown':
                await send({'type': 'lifespan.shutdown.complete'})
                return
    if scope['type'] != 'http':
        return
    if scope.get('method') != 'GET':
        return await json_error(send, 405, 'Method not allowed')
    params = urllib.parse.parse_qs(scope.get('query_string', b'').decode('ascii', 'replace'))
    secret, supplied = os.environ.get('KAMUI_API_KEY', ''), params.get('key', [''])[0]
    if not secret or not hmac.compare_digest(secret, supplied):
        return await json_error(send, 403, 'Unauthorized or missing server key')
    vid = params.get('id', [''])[0]
    if not re.fullmatch(r'[A-Za-z0-9_-]{11}', vid):
        return await json_error(send, 400, 'Invalid video ID')
    with tempfile.TemporaryDirectory(prefix='kamui-') as tmp:
        try:
            output = await asyncio.to_thread(produce_audio, vid, tmp)
        except RequestError as exc:
            return await json_error(send, exc.status, exc.message)
        except Exception as exc:
            print('KAMUI audio preparation error:', type(exc).__name__, str(exc)[:350], flush=True)
            return await json_error(send, 502, 'Audio preparation failed; check Vercel function logs')
        print('KAMUI audio diagnostic: streaming prepared audio', flush=True)
        await send({'type': 'http.response.start', 'status': 200, 'headers': [
            (b'content-type', b'audio/mpeg'), (b'cache-control', b'no-store')]})
        # Deliberately send chunks without buffering the complete file or setting
        # a content length, so the ASGI runtime can use response streaming.
        with open(output, 'rb') as f:
            while True:
                chunk = f.read(256 * 1024)
                if not chunk:
                    break
                await send({'type': 'http.response.body', 'body': chunk, 'more_body': True})
        await send({'type': 'http.response.body', 'body': b'', 'more_body': False})
