"""Закрытые медиа доступны по HTTP, вся криптография выполняется в серверном процессе."""
from urllib.parse import quote,unquote
from flask import Blueprint,g,request,jsonify,Response,stream_with_context,send_file
from account_auth import resolve_session,can_access_service
from account_access_rules import action_allowed
from audit_logging import log_event
from photo_paths import PhotoError
from photo_order import parse_file_order
from photo_permissions import require_action, require_trash_action
from private_crypto import CHUNK,wipe
from private_store import PrivateStore


def install(app,store):
    vault=PrivateStore(store);bp=Blueprint('private_albums',__name__)
    app.extensions['private_albums']=vault
    session=lambda:request.cookies.get('lan_hub_auth','')
    def body():
        data=request.get_json(silent=True)
        if not isinstance(data,dict):raise PhotoError('Некорректный запрос')
        return data
    def phrase():
        # Запрос octet-stream обходится без кешей JSON и форм Flask и временной записи multipart.
        if request.mimetype!='application/octet-stream':raise PhotoError('Ожидается секретная фраза',415)
        return bytearray(request.stream.read(4097))
    def event(action,album):log_event('photolan',action,'album='+album,request.remote_addr or 'LOCAL')

    @bp.post('/api/private/create')
    def create():
        data=phrase()
        try:
            # Название передаётся отдельно. Название и пароль в журналы не записываются.
            album=vault.create(g.account,session(),unquote(request.headers.get('X-Album-Name','')),data)
        finally:wipe(data)
        event('PRIVATE_CREATED',album);return jsonify(id=album),201

    @bp.get('/api/private/status')
    def status():return jsonify(open=[album for album,_ in vault.folders(g.account) if vault.grants.has(vault.token(g.account,session(),album))])

    @bp.post('/api/private/<album>/unlock')
    def unlock(album):
        data=phrase()
        try:vault.unlock(g.account,session(),album,data)
        finally:wipe(data)
        event('PRIVATE_UNLOCKED',album);return jsonify(ok=True)

    @bp.post('/api/private/<album>/lock')
    def lock(album):vault.lock(g.account,session(),album);event('PRIVATE_LOCKED',album);return jsonify(ok=True)

    @bp.post('/api/private/<album>/active')
    def active(album):
        vault.folder(g.account,album)
        with vault.grants.use(vault.token(g.account,session(),album)):pass
        return jsonify(ok=True)

    @bp.get('/api/private/<album>/catalog')
    def catalog(album):
        view=request.args.get('view','photos');offset=request.args.get('offset',0,type=int)
        if view not in ('photos','albums','favorites','recent','trash') or offset is None or offset<0:raise PhotoError('Неизвестный раздел')
        return jsonify(vault.catalog(g.account,session(),album,view,request.args.get('q','')[:200],offset,
                                     request.args.get('focus',''),order=parse_file_order(request.args)))

    @bp.post('/api/private/<album>/search')
    def search(album):
        data=body();view=data.get('view','photos');offset=data.get('offset',0)
        if view not in ('photos','albums','favorites','recent','trash') or type(offset) is not int or offset<0 or not isinstance(data.get('q',''),str):raise PhotoError('Некорректный поиск')
        return jsonify(vault.catalog(g.account,session(),album,view,data.get('q','')[:200],offset,
                                     data.get('focus',''),order=parse_file_order(data)))

    @bp.post('/api/private/<album>/uploads')
    def begin(album):return jsonify(id=vault.begin(g.account,session(),album,body())),201

    @bp.put('/api/private/<album>/uploads/<upload>/<kind>/<int:index>')
    def chunk(album,upload,kind,index):
        if request.mimetype!='application/octet-stream':raise PhotoError('Ожидаются байты файла',415)
        data=bytearray(request.stream.read(CHUNK+1))
        try:vault.put(g.account,session(),album,upload,kind,index,data)
        finally:wipe(data)
        return jsonify(ok=True)

    @bp.post('/api/private/<album>/uploads/<upload>/finish')
    def finish(album,upload):
        id=vault.finish(g.account,session(),album,upload);event('PRIVATE_UPLOAD',album);return jsonify(id=id)

    @bp.delete('/api/private/<album>/uploads/<upload>')
    def abort(album,upload):vault.abort(g.account,session(),album,upload);return jsonify(ok=True)

    @bp.post('/api/private/<album>/action')
    def action(album):
        data=body();operation=data.get('action')
        if operation=='rename':
            require_action(g.account, 'photo_rename_album')
        else:
            require_trash_action(g.account, operation)
        if operation=='purge' and type(data.get('skip_trash')) is not bool:
            raise PhotoError('Подтвердите текущий режим очистки корзины',409)
        vault.mutate(g.account,session(),album,data);event('PRIVATE_CHANGED',album);return jsonify(ok=True)

    @bp.get('/api/private/<album>/files/<file_id>/<mode>')
    def media(album,file_id,mode):
        if mode not in ('view','preview','download'):raise PhotoError('Не найдено',404)
        if mode == 'download' and not action_allowed(g.account, 'photo_download'):
            raise PhotoError('Скачивание запрещено', 403)
        return stream(album,file_id,mode)

    @bp.route('/api/private/<album>/cover',methods=['GET','POST'])
    def cover(album):
        from private_cover import upload,from_file,info,PLACEHOLDER
        if request.method=='POST':
            store.ensure_space(request.content_length or 0)
            if request.is_json:
                data=body()
                if set(data)!={'photo_id'} or not isinstance(data['photo_id'],str):raise PhotoError('Выберите файл для обложки')
                from_file(vault,g.account,session(),album,data['photo_id'])
            else:
                file=request.files.get('file')
                if file is None:raise PhotoError('Выберите обложку')
                upload(vault,g.account,session(),album,file)
            event('PRIVATE_COVER_CHANGED',album)
            return jsonify(ok=True)
        folder=vault.folder(g.account,album);value=info(vault,folder)
        response=send_file(value['path'],mimetype=value['mime'],conditional=True) if value else Response(PLACEHOLDER,mimetype='image/svg+xml')
        response.headers['Cache-Control']='private, no-store, no-transform'
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Content-Security-Policy']="default-src 'none'; sandbox"
        return response

    def stream(album,file_id,mode):
        account=dict(g.account);cookie=session();token,folder,desc,row=vault.media(account,cookie,album,file_id,mode)
        size=desc['size'];bounds=range_bounds(request.headers.get('Range'),size)
        if bounds is None:return Response(status=416,headers={'Content-Range':f'bytes */{size}','Cache-Control':'private, no-store'})
        start,end,status=bounds
        headers={'Content-Type':'image/jpeg' if mode=='preview' else row['mime'],'Accept-Ranges':'bytes','Content-Length':str(max(0,end-start+1)),
                 'Cache-Control':'private, no-store, no-transform','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'none'; sandbox"}
        if status==206:headers['Content-Range']=f'bytes {start}-{end}/{size}'
        if mode=='download':headers['Content-Disposition']="attachment; filename*=UTF-8''"+quote(row['name'],safe='')
        if request.method=='HEAD':return Response(status=status,headers=headers)
        first=start//CHUNK;last=max(end,0)//CHUNK
        with vault.grants.use(token) as secret:initial=vault.read_part(secret,album,folder,desc,first)
        if not size:wipe(initial);return Response(b'',status=status,headers=headers)
        initial_holder=[initial];del initial
        @stream_with_context
        def chunks():
            buffer=initial_holder.pop()
            try:
                for index in range(first,last+1):
                    # Сессию и разрешение проверяем между частями ограниченного размера.
                    current=resolve_session(cookie)
                    if not current or current['user_id']!=account['user_id'] or not can_access_service(current,'photolan'):
                        vault.grants.revoke(token);raise PhotoError('Сессия завершена',401)
                    if index!=first:
                        with vault.grants.use(token) as secret:buffer=vault.read_part(secret,album,folder,desc,index)
                    begin=start-index*CHUNK if index==first else 0;stop=end-index*CHUNK+1 if index==last else len(buffer)
                    for pos in range(begin,stop,256*1024):
                        if not vault.grants.touch(token):raise PhotoError('Альбом заблокирован',423)
                        yield bytes(memoryview(buffer)[pos:min(stop,pos+256*1024)])
                    wipe(buffer);buffer=None
            finally:wipe(buffer)
        response=Response(chunks(),status=status,headers=headers)
        response.call_on_close(lambda:wipe(initial_holder.pop()) if initial_holder else None)
        return response

    app.register_blueprint(bp)
    @app.after_request
    def clear_invalid_session(response):
        if response.status_code==401 or response.status_code==403 and response.is_json and (response.get_json(silent=True) or {}).get('code')=='csrf_failed':vault.grants.revoke_session(session())
        return response
    return vault


def range_bounds(header,size):
    if not header:return 0,size-1,200
    if len(header)>200:return None
    import re
    match=re.fullmatch(r'bytes=(\d*)-(\d*)',header)
    if not match or not size or not any(match.groups()):return None
    if not match[1]:
        suffix=int(match[2])
        if suffix<=0:return None
        start=max(0,size-suffix);end=size-1
    else:start=int(match[1]);end=min(size-1,int(match[2])) if match[2] else size-1
    if start<0 or start>=size or end<start:return None
    return start,end,206


def limit():
    if request.path.startswith('/api/private/'):
        request.max_content_length=CHUNK+1 if request.method=='PUT' else 128*1024
