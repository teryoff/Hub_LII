from pathlib import Path
import sys
import sqlite3
from threading import BoundedSemaphore, Event, Thread
import time

sys.path.append(str(Path(__file__).resolve().parents[2]/'Common'))
from flask import Flask, g, jsonify, render_template, request, send_file, Response, abort
from werkzeug.exceptions import HTTPException
from common_config import get_service_port, get_service_title, install_flask_error_logging
from service_auth import install_service_auth
from account_access_rules import action_allowed
from service_links import install_service_links
from audit_logging import install_flask_action_logging, log_event, log_service_started
from photo_store import PhotoStore
from photo_order import parse_file_order
from photo_paths import PhotoError
from photo_permissions import CREATE_RULES, page_rights, require_action, require_trash_action
from photo_formats import IMAGE_EXTENSIONS, VIDEO_EXTENSIONS, AUDIO_EXTENSIONS

SERVICE_ID='photolan'
UPLOAD_ENDPOINTS = {'upload', 'private_albums.begin', 'private_albums.chunk', 'private_albums.finish'}
COVER_ENDPOINTS = {'cover', 'private_albums.cover'}


def create_app(store=None):
    app=Flask(__name__)
    # Необязательная тема из Project/!theme. Для её оформления сайт не зависит от Common.
    try:
        from pathlib import Path as _ThemePath
        _theme_file = _ThemePath(__file__).resolve().parents[1] / '!theme' / 'site.py'
        if _theme_file.is_file():
            from runpy import run_path as _theme_run
            _theme_run(str(_theme_file))['install'](app)
    except Exception as _theme_error:
        app.logger.warning('Optional theme unavailable (%s)', type(_theme_error).__name__)
    # Конец подключения необязательной темы.
    app.json.ensure_ascii=False
    store=store or PhotoStore()
    app.extensions['photo_store']=store
    upload_slots = BoundedSemaphore(2)
    @app.before_request
    def upload_limit():
        from private_routes import limit
        limit()
        if request.method=='POST' and request.endpoint=='search':request.max_content_length=16*1024
        if request.method=='POST' and request.endpoint in {'upload','cover','private_albums.cover'}:
            config=store.config()
            maximum=config['max_cover_upload_mb'] if request.endpoint in {'cover','private_albums.cover'} else max(config['max_upload_mb'],config['max_video_upload_mb'],config['max_audio_upload_mb'])
            if request.endpoint=='upload' and request.view_args.get('album_id')=='sort':maximum=config['max_upload_mb']
            request.max_content_length=(maximum+1)*1024**2

    # Проверяем пределы загрузки до того, как CSRF-обработчик разберёт multipart.
    def authorize_write():
        endpoint = request.endpoint
        if endpoint == 'private_albums.create':
            require_action(g.account, CREATE_RULES['encrypted'])
        cover_write = request.method == 'POST' and endpoint in COVER_ENDPOINTS
        if cover_write:
            require_action(g.account, 'photo_change_cover')
        file_cover = cover_write and not request.is_json
        if (endpoint in UPLOAD_ENDPOINTS or file_cover) and not action_allowed(g.account, 'photo_upload'):
            raise PhotoError('Загрузка запрещена', 403)
        if (request.method == 'POST' and request.mimetype == 'multipart/form-data'
                and (endpoint == 'upload' or file_cover)):
            if not upload_slots.acquire(blocking=False):
                raise PhotoError('Слишком много одновременных загрузок', 429)
            g.photo_upload_slot = True

    @app.teardown_request
    def release_upload(_error):
        if g.pop('photo_upload_slot', False):
            upload_slots.release()

    install_service_auth(app,SERVICE_ID,admin_endpoints={'rescan'},before_csrf=authorize_write)
    install_service_links(app)
    install_flask_error_logging(app,SERVICE_ID)
    install_flask_action_logging(app,SERVICE_ID)
    from private_routes import install as install_private
    private=install_private(app,store)
    from photo_duplicates import install as install_duplicates
    install_duplicates(app,store,private)

    def body():
        data=request.get_json(silent=True)
        if not isinstance(data,dict):raise PhotoError('Некорректный запрос')
        return data

    def event(action,album='',photo=''):
        log_event(SERVICE_ID,action,f'album={album} photo={photo}',request.remote_addr or 'LOCAL')

    @app.get('/')
    @app.get('/albums/<album_id>')
    def index(album_id=None):
        view = request.args.get('view', 'photos')
        can_view_shared = action_allowed(g.account, 'photo_view_shared')
        if album_id is None and (view not in {'photos','albums','shared','favorites','recent','trash'}
                                 or view == 'shared' and not can_view_shared):
            abort(404)
        rights = page_rights(g.account)
        return render_template('index.html',page_title=get_service_title(SERVICE_ID,'ФОТОГРАФИИ'),
                               can_download=action_allowed(g.account, 'photo_download'),
                               can_upload=action_allowed(g.account, 'photo_upload'),
                               can_create_album=any(rights['create'].values()),
                               photo_rights=rights,
                               can_view_shared=can_view_shared,
                               cover_limit=store.config()['max_cover_upload_mb'],
                               image_accept='image/*,'+','.join(sorted(IMAGE_EXTENSIONS)),
                               media_accept='image/*,video/*,audio/*,'+','.join(sorted(IMAGE_EXTENSIONS|VIDEO_EXTENSIONS|AUDIO_EXTENSIONS)))

    @app.get('/api/status')
    def status():return jsonify(ok=True)

    @app.get('/favicon.ico')
    def favicon():return send_file(Path(__file__).resolve().parent/'static'/'icons'/'photo.ico',mimetype='image/vnd.microsoft.icon',conditional=True)

    @app.get('/api/delete-policy')
    def delete_policy():return jsonify(skip_trash=store.deletion_policy())

    @app.get('/api/catalog')
    def catalog():
        view=request.args.get('view','photos')
        if view not in {'photos','albums','favorites','recent','trash','shared'}:raise PhotoError('Неизвестный раздел')
        if view == 'shared' and not action_allowed(g.account, 'photo_view_shared'):abort(404)
        offset=request.args.get('offset',0,type=int);limit=request.args.get('limit',120,type=int)
        if offset is None or limit is None or offset<0 or not 1<=limit<=400:raise PhotoError('Некорректная страница')
        private_albums=private.list(g.account,request.cookies.get('lan_hub_auth',''))
        closed=any(a['id']==request.args.get('album','') for a in private_albums)
        data=store.catalog(g.account,view=view,album_id='' if closed else request.args.get('album',''),
                           query='' if closed else request.args.get('q','')[:200],offset=offset,limit=limit,
                           focus=request.args.get('focus',''),order=parse_file_order(request.args))
        data['private_albums']=private_albums
        sort=store.sort.model(g.account)
        if sort:data['albums'].append(sort);data['counts']['albums']+=1
        data['limits']={key:store.config()[key] for key in ('max_upload_mb','max_video_upload_mb','max_audio_upload_mb','max_cover_upload_mb','preview_size')}
        data['is_admin']=g.account['is_admin']
        return jsonify(data)

    @app.post('/api/search')
    def search():
        from photo_global_search import search as global_search
        return jsonify(global_search(store,private,g.account,request.cookies.get('lan_hub_auth',''),body()))

    @app.get('/api/sort/catalog')
    def sort_catalog():
        import re
        offset=request.args.get('offset',0,type=int);limit=request.args.get('limit',120,type=int);focus=request.args.get('focus','')
        if offset is None or offset<0 or limit is None or not 1<=limit<=400 or focus and not re.fullmatch(r'[a-f0-9]{32}',focus):raise PhotoError('Некорректная страница')
        return jsonify(store.sort.catalog(g.account,offset,limit,focus,request.args.get('refresh')=='1',
                                          order=parse_file_order(request.args)))

    @app.post('/api/albums')
    def create_album():
        data=body()
        shared=data.get('shared',False)
        if type(shared) is not bool:raise PhotoError('Некорректный тип альбома')
        require_action(g.account, CREATE_RULES['shared' if shared else 'personal'])
        album_id=store.create_album(g.account,data.get('name'),shared,data.get('sharing'))
        event('PHOTO_ALBUM_CREATED',album_id)
        return jsonify(id=album_id),201

    @app.post('/api/album-order')
    def album_order():
        import re
        ids=body().get('ids')
        if not isinstance(ids,list) or len(ids)>10000 or any(not isinstance(id,str) or id!='sort' and not re.fullmatch('[a-f0-9]{32}',id) for id in ids) or len(set(ids))!=len(ids):raise PhotoError('Некорректный порядок альбомов')
        available={a['id'] for a in store.catalog(g.account,view='albums',limit=1)['albums']}
        available.update(a['id'] for a in private.list(g.account,request.cookies.get('lan_hub_auth','')) if not a.get('deleted'))
        if store.sort.model(g.account):available.add('sort')
        if not set(ids)<=available:raise PhotoError('Список альбомов изменился. Обновите страницу',409)
        prefs=store.personal(g.account,lambda data:data.update(album_order=ids))
        return jsonify(album_order=prefs['album_order'])

    @app.patch('/api/albums/<album_id>')
    def rename_album(album_id):
        require_action(g.account, 'photo_rename_album')
        store.rename_album(g.account,album_id,body().get('name'))
        event('PHOTO_ALBUM_RENAMED',album_id)
        return jsonify(ok=True)

    @app.post('/api/albums/<album_id>/action')
    def album_action(album_id):
        data=body();action=data.get('action');encrypted=data.get('encrypted',False)
        if type(encrypted) is not bool or action not in ('trash','restore','purge'):raise PhotoError('Некорректное действие с альбомом')
        require_trash_action(g.account, action, album=True)
        if action=='purge' and type(data.get('skip_trash')) is not bool:raise PhotoError('Подтвердите текущий режим очистки корзины',409)
        vault=private if encrypted else None
        if action=='trash':store.album_trash.trash(g.account,album_id,vault)
        else:store.album_trash.change(g.account,album_id,action,vault,data.get('skip_trash'))
        if vault:vault.grants.revoke_album(g.account['user_id'],album_id)
        event('PHOTO_ALBUM_'+action.upper(),album_id);return jsonify(ok=True)

    @app.route('/api/albums/<album_id>/access',methods=['GET','PUT'])
    def access(album_id):
        if request.method=='PUT':
            store.set_access(g.account,album_id,body())
            event('PHOTO_ALBUM_ACCESS_CHANGED',album_id)
        return jsonify(store.access(g.account,album_id))

    @app.post('/api/albums/<album_id>/upload')
    def upload(album_id):
        store.ensure_space(request.content_length or 0)
        file=request.files.get('file')
        if file is None:raise PhotoError('Выберите фото, видео или аудио')
        photo_id=store.sort.upload(g.account,file,request.form.get('modified_at')) if album_id=='sort' else store.upload(g.account,album_id,file,modified_at=request.form.get('modified_at'))
        event('PHOTO_UPLOADED',album_id,photo_id)
        return jsonify(id=photo_id),201

    @app.route('/api/albums/<album_id>/cover',methods=['GET','POST'])
    def cover(album_id):
        if album_id=='sort':
            if store.sort.folder(g.account) is None:raise PhotoError('Альбом не найден',404)
            if request.method=='POST':raise PhotoError('В sort обложки не назначаются',403)
        if request.method=='POST':
            store.ensure_space(request.content_length or 0)
            if request.is_json:
                data=body()
                if set(data)!={'photo_id'} or not isinstance(data['photo_id'],str):raise PhotoError('Выберите файл для обложки')
                photo_id=store.upload(g.account,album_id,None,cover=True,source_photo=data['photo_id'])
            else:
                file=request.files.get('file')
                if file is None:raise PhotoError('Выберите обложку')
                photo_id=store.upload(g.account,album_id,file,cover=True)
            event('PHOTO_COVER_CHANGED',album_id,photo_id)
            return jsonify(ok=True)
        media=None if album_id=='sort' else store.cover(g.account,album_id)
        if media:
            return send_file(media[0],mimetype=media[1]['mime'],conditional=True)
        return Response('<svg xmlns="http://www.w3.org/2000/svg" width="360" height="280" viewBox="0 0 360 280"><rect width="360" height="280" fill="#282828"/><g stroke="#777" stroke-width="3" fill="none"><rect x="140" y="100" width="80" height="70" rx="8"/><path d="m140 155 25-25 25 25 15-15 15 15"/><circle cx="165" cy="118" r="5"/></g></svg>',mimetype='image/svg+xml')

    @app.get('/api/albums/<album_id>/photos/<photo_id>/<mode>')
    def media(album_id,photo_id,mode):
        if mode not in {'preview','view','download','playback','playback-status'}:raise PhotoError('Не найдено',404)
        if mode == 'download' and not action_allowed(g.account, 'photo_download'):
            raise PhotoError('Скачивание запрещено', 403)
        if album_id=='sort':
            if mode.startswith('playback'):raise PhotoError('В sort доступны оригиналы изображений',415)
            file,info=store.sort.resolve(g.account,photo_id)
        else:file,info=store.media(g.account,album_id,photo_id,thumbnail=mode=='preview',download=mode=='download',playback=mode.startswith('playback'))
        if mode=='playback-status':return jsonify(url=f'/api/albums/{album_id}/photos/{photo_id}/playback')
        response=send_file(file,mimetype=info['mime'],as_attachment=mode=='download',download_name=info['name'],conditional=True)
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Content-Security-Policy']="default-src 'none'; sandbox"
        if mode=='preview' and album_id!='sort' and request.args.get('v')==f"{info['modified_ns']}-{store.config()['preview_size']}":
            # Для версионированных обычных обложек используем действующее исключение кеша Common.
            response._video_catalog_artwork=True
            response.headers['Cache-Control']='private, max-age=86400'
            response.vary.add('Cookie')
        return response

    @app.post('/api/albums/<album_id>/photos/<photo_id>/action')
    def photo_action(album_id,photo_id):
        data=body();action=data.get('action')
        if album_id=='sort':
            if store.sort.folder(g.account) is None:raise PhotoError('Альбом не найден',404)
            if action!='move':raise PhotoError('Из sort можно перемещать файлы в обычные альбомы',403)
            moved=store.sort.move(g.account,photo_id,data.get('target'))
            event('PHOTO_MOVE',album_id,photo_id)
            return jsonify(ok=True,id=moved)
        require_trash_action(g.account, action)
        if action=='purge' and type(data.get('skip_trash')) is not bool:
            raise PhotoError('Подтвердите текущий режим очистки корзины',409)
        if action=='move':store.move(g.account,album_id,photo_id,data.get('target'))
        else:store.change_photo(g.account,album_id,photo_id,action,skip_trash=data.get('skip_trash') if action=='purge' else None)
        event('PHOTO_'+str(action).upper(),album_id,photo_id)
        return jsonify(ok=True)

    @app.post('/api/albums/<album_id>/photos/<photo_id>/favorite')
    def favorite(album_id,photo_id):
        if album_id=='sort':
            if store.sort.folder(g.account) is None:raise PhotoError('Альбом не найден',404)
            raise PhotoError('В sort нет избранного',403)
        return jsonify(favorites=store.favorite(g.account,album_id,photo_id,body().get('liked')))

    @app.post('/api/rescan')
    def rescan():
        store.maintenance()
        event('PHOTO_SCAN_COMPLETED')
        return jsonify(ok=True)

    @app.errorhandler(PhotoError)
    def photo_error(error):return jsonify(error=str(error),preparing=error.status==202),error.status

    @app.errorhandler(HTTPException)
    def http_error(error):
        if request.path.startswith('/api/'):
            text={404:'Не найдено',413:'Превышен размер загрузки',405:'Действие недоступно'}.get(error.code,'Не удалось обработать запрос')
            return jsonify(error=text),error.code
        if error.code==404:return render_template('404.html',page_title=get_service_title('photolan_404','СТРАНИЦА НЕ НАЙДЕНА')),404
        return error

    @app.errorhandler(OSError)
    @app.errorhandler(sqlite3.DatabaseError)
    def storage_error(error):
        log_event(SERVICE_ID,'PHOTO_STORAGE_ERROR',type(error).__name__,request.remote_addr or 'LOCAL')
        return jsonify(error='Хранилище фотографий недоступно. Проверьте диск и права доступа'),503

    return app


def maintenance_loop(store,stop,private=None):
    next_scan=next_cleanup=0
    while not stop.wait(min(store.config()['maintenance_interval_seconds'],store.config()['scan_interval_seconds'])):
        try:
            scan=time.monotonic()>=next_scan
            cleanup=time.monotonic()>=next_cleanup
            store.maintenance(scan=scan,cleanup=cleanup)
            if private:private.maintenance()
            if scan:next_scan=time.monotonic()+store.config()['scan_interval_seconds']
            if cleanup:next_cleanup=time.monotonic()+store.config()['maintenance_interval_seconds']
        except Exception as error:
            log_event(SERVICE_ID,'PHOTO_MAINTENANCE_ERROR',type(error).__name__,'LOCAL')


app=create_app()
if __name__=='__main__':
    stop=Event()
    try:
        with app.extensions['photo_store'].write():pass
    except Exception as error:
        log_event(SERVICE_ID,'PHOTO_RECOVERY_ERROR',str(error),'LOCAL')
    Thread(target=maintenance_loop,args=(app.extensions['photo_store'],stop,app.extensions['private_albums']),daemon=True).start()
    port=get_service_port(SERVICE_ID)
    log_service_started(SERVICE_ID,'0.0.0.0',port)
    try:app.run(host='0.0.0.0',port=port,threaded=True,debug=False)
    finally:stop.set();app.extensions['photo_duplicates'].close();app.extensions['private_albums'].close()
