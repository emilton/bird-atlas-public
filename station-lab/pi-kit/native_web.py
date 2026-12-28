"""The shared Bird Atlas sign-in form and signed sessions on a native Pi."""
import base64
from functools import lru_cache
import json
import os
from pathlib import Path
from urllib.parse import quote, urlsplit

try:
    from web_access import Verifier, COOKIE, SESSION_SECONDS, USERNAME
except ModuleNotFoundError:  # Source checkout; releases carry the shared module.
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'station-container/access'))
    from access import Verifier, COOKIE, SESSION_SECONDS, USERNAME


@lru_cache(maxsize=1)
def verifier():
    from detector_settings import location
    return Verifier(location().parent / 'web-access')


def signed_in(handler):
    return verifier().session_valid(handler.headers.get('Cookie',''))


def machine_request(handler):
    # Local installers and the existing USB/setup channel retain their access.
    if getattr(handler, 'public_web', False):
        return False
    address=handler.client_address[0]
    # Docker translates the home server's loopback-only publication to its
    # bridge gateway. The installer names that one local peer explicitly;
    # the host gateway retains its existing password and Origin checks.
    proxy = os.environ.get('BIRD_ATLAS_LOCAL_PROXY', '')
    return (address in ('127.0.0.1','::1') or address==handler.connection.getsockname()[0]
            or bool(proxy and address==proxy))


def reply(handler,status,value,cookie=None):
    data=json.dumps(value).encode();handler.send_response(status)
    handler.send_header('Content-Type','application/json');handler.send_header('Cache-Control','no-store')
    handler.send_header('Content-Length',str(len(data)))
    if cookie:handler.send_header('Set-Cookie',cookie)
    if status==429:handler.send_header('Retry-After','60')
    handler.end_headers();handler.wfile.write(data)


def login(handler):
    if not handler.local_host() or handler.headers.get('Origin')!='http://'+handler.headers.get('Host',''):
        return handler.send_error(403)
    if handler.path=='/auth/logout':
        return reply(handler,200,{'ok':True},COOKIE+'=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict')
    try:
        size=int(handler.headers.get('Content-Length','0'))
        if handler.headers.get_content_type()!='application/json' or not 0<size<=2048:raise ValueError
        body=json.loads(handler.rfile.read(size));username,password=body.get('username', USERNAME),body.get('password')
        if not isinstance(username,str)or not isinstance(password,str)or len(username)>64 or len(password)>256:raise ValueError
        if username!=USERNAME:return reply(handler,401,{'error':'Check your password.'})
        credential='Basic '+base64.b64encode((username+':'+password).encode()).decode()
        status=verifier().authorize(credential)
        if status!=204:return reply(handler,429 if status==403 else status,{'error':'Too many attempts. Try again in a minute.' if status==403 else 'Check your password.'})
        return reply(handler,200,{'ok':True},COOKIE+'='+verifier().new_session()+'; Path=/; Max-Age='+str(SESSION_SECONDS)+'; HttpOnly; SameSite=Strict')
    except (OSError,ValueError,TypeError,AttributeError):return reply(handler,400,{'error':'Enter your password.'})


def guard(handler,head=False):
    path=urlsplit(handler.path).path
    if path in ('/login','/login.css','/login.js','/login-art.png') and handler.command in ('GET','HEAD'):
        name='login.html'if path=='/login'else path[1:]
        asset=Path(__file__).with_name('site')/name
        mime={'.html':'text/html; charset=utf-8','.css':'text/css','.js':'application/javascript','.png':'image/png'}[asset.suffix]
        handler.send(200,mime,b''if head else asset.read_bytes());return True
    if machine_request(handler)or getattr(handler,'setup_link',lambda:False)()or getattr(handler.server,'usb',False)or signed_in(handler):return False
    if path.startswith('/api/')or handler.command not in ('GET','HEAD'):
        reply(handler,401,{'error':'Sign in to Bird Atlas to continue.'});return True
    handler.send_response(303);handler.send_header('Location','/login?next='+quote(handler.path,safe=''))
    handler.send_header('Cache-Control','no-store');handler.send_header('Content-Length','0');handler.end_headers();return True
