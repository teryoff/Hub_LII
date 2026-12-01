"""Dedicated agent ingress; the web listener never accepts agent traffic."""
import threading
from flask import jsonify, request
from werkzeug.serving import make_server
from agent_auth import AGENT_ACTIONS
from common_config import load_named_config

MARKER='infolan.agent_listener'


def agent_port():
    return load_named_config('infolan')['server']['agent_port']


def install_agent_gate(app):
    @app.before_request
    def separate_agent_transport():
        if (request.endpoint,request.method) in AGENT_ACTIONS and request.environ.get(MARKER) is not True:
            return jsonify(error='Use the InfoLAN agent port'),404


class AgentAPI:
    def __init__(self,app):
        self.app=app

    def __call__(self,environ,start_response):
        path=environ.get('PATH_INFO','');method=environ.get('REQUEST_METHOD','')
        allowed=(path=='/api/metrics' and method=='POST' or
                 path.startswith('/api/command/') and method=='GET' and
                 bool(path[len('/api/command/'):]) and '/' not in path[len('/api/command/'):])
        if not allowed:
            body=b'{"error":"Not found"}'
            start_response('404 Not Found',[('Content-Type','application/json'),('Content-Length',str(len(body))),('Cache-Control','no-store')])
            return [body]
        private=environ.copy();private[MARKER]=True
        return self.app(private,start_response)


class AgentListener:
    def __init__(self,app,*,factory=make_server,host='0.0.0.0'):
        port=agent_port()
        sites=load_named_config('sites')['sites']
        if port==load_named_config('settings')['hub']['port'] or any(site.get('port')==port for site in sites):
            raise ValueError('Порт агента InfoLAN совпадает с веб-портом HUB или сервиса')
        self.port=port
        self.server=factory(host,port,AgentAPI(app),threaded=True)
        self.thread=threading.Thread(target=self.server.serve_forever,name='infolan-agents',daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        if self.thread.is_alive():
            self.server.shutdown();self.thread.join(timeout=5)
        self.server.server_close()
