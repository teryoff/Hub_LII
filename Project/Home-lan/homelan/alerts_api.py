"""Добавление, установка и диагностика шунта доступны через настройки."""
import json
from flask import Blueprint,jsonify,request,g
from account_auth import can_access_service
from common_config import load_named_config
from account_access_rules import action_allowed
from . import alerts_config as config,alerts_transport as transport
from .alerts_installer import Installer,probe,package
from .models import HomeError

def routes(core):
    api=Blueprint('alerts',__name__);installer=Installer(core)
    def body(required=(),optional=()):
        data=request.get_json(silent=True)
        if not isinstance(data,dict) or not set(required)<=data.keys() or data.keys()-set(required)-set(optional):raise HomeError('Некорректные поля запроса')
        return data
    def allowed():
        identity=g.account['user_id']
        def check():
            account=load_named_config('hub_accounts')['users'].get(identity)
            return bool(account) and action_allowed(account, 'home_relays') and can_access_service(account,'homelan')
        return check
    @api.after_request
    def private(response):response.headers['Cache-Control']='no-store';return response
    @api.get('/api/alerts/servers')
    def listing():
        try:_,version=package();error=''
        except HomeError as problem:version='';error=str(problem)
        return jsonify(servers=[config.public(s) for s in config.records()],bundled_version=version,package_error=error)
    @api.post('/api/alerts/servers')
    def add():return jsonify(server=config.save(body(('name','host'),('port',)))),201
    @api.patch('/api/alerts/servers/<identity>')
    def save(identity):
        if installer.busy(identity):raise HomeError('Дождитесь завершения операции с VPS','BUSY',409)
        return jsonify(server=config.save(body((),('name','host','port','enabled')),identity))
    @api.delete('/api/alerts/servers/<identity>')
    def remove(identity):
        if installer.busy(identity):raise HomeError('Дождитесь завершения операции с VPS','BUSY',409)
        server=config.get(identity)
        if not server['installed'] and not server['ca']:
            body();core.alerts.outbox.cancel(identity);config.remove(identity);return jsonify(ok=True)
        return jsonify(job=installer.remove(server,body(('ssh_port','username','password','fingerprint')),allowed())),202
    @api.post('/api/alerts/servers/<identity>/ssh-key')
    def ssh_key(identity):
        data=body(('ssh_port',))
        return jsonify(fingerprint=probe(config.get(identity),data['ssh_port']))
    @api.post('/api/alerts/servers/<identity>/install')
    def install(identity):return jsonify(job=installer.start(config.get(identity),body(('ssh_port','username','password','fingerprint')),allowed())),202
    @api.get('/api/alerts/install-jobs/<identity>')
    def installation(identity):return jsonify(job=installer.get(identity))
    @api.post('/api/alerts/servers/<identity>/check')
    def check(identity):
        body()
        row=config.get(identity)
        if not row['installed']:raise HomeError('Сначала установите шунт')
        remote=transport.request(row,'GET','/v1/health');_,local=package()
        numeric=lambda v:tuple(map(int,v[2:].split('_')))
        status='update' if numeric(local)>numeric(remote) else 'current' if numeric(local)==numeric(remote) else 'newer'
        return jsonify(version=remote,bundled_version=local,status=status)
    @api.post('/api/alerts/servers/<identity>/test')
    def test(identity):
        body()
        return jsonify(job=core.alerts.submit('info','Проверка уведомлений HomeLAN',allowed(),server=identity,actor=g.account['user_id'])),202
    @api.post('/api/alerts/servers/<identity>/discord')
    def discord(identity):
        data=body(('token','channel_id'))
        if (not isinstance(data['token'],str) or not 30<=len(data['token'])<=180
                or not isinstance(data['channel_id'],str) or not data['channel_id'].isdigit() or not 16<=len(data['channel_id'])<=20):raise HomeError('Проверьте токен бота и ID канала')
        row=config.get(identity)
        if not row['installed']:raise HomeError('Сначала установите шунт')
        transport.request(row,'PUT','/v1/discord',data,role='manage')
        return jsonify(ok=True)
    @api.post('/api/alerts/servers/<identity>/reader')
    def reader(identity):
        body()
        row=config.get(identity)
        if not row['installed']:raise HomeError('Сначала установите шунт')
        response=jsonify(version=1,cipher='chacha20-poly1305',host=row['host'],port=row['port'],ca=row['ca'],
                         certificate=row['reader_cert'],private_key=row['reader_key'],encryption_key=row['encryption_key'])
        response.headers['Content-Disposition']='attachment; filename="homelan-alerts-reader.json"'
        return response
    @api.get('/api/alerts/jobs/<identity>')
    def job(identity):return jsonify(job=core.alerts.get(identity))
    return api
