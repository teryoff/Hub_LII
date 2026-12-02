"""Объединяем доступные обычные альбомы и открытые закрытые каталоги текущей сессии."""
import re
from photo_paths import PhotoError


def search(store, vault, account, session, data):
    query=data.get('q','');offset=data.get('offset',0);limit=data.get('limit',120);focus=data.get('focus','')
    if (not isinstance(query,str) or not query.strip() or len(query)>200
            or type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=400
            or not isinstance(focus,str) or focus and not re.fullmatch(r'[a-f0-9]{32}',focus)):
        raise PhotoError('Некорректный поиск')
    # Для общей отсортированной страницы достаточно начальных результатов каждого источника.
    # При поиске не читаем превью и оригиналы и не расшифровываем закрытые каталоги.
    prefix=2**63-1 if focus else offset+limit
    result=store.catalog(account,query=query.strip(),limit=prefix,all_accessible=True)
    rows=result['photos'];total=result['total'];favorites=set(result['favorites'])
    sort=store.sort.model(account)
    if sort:
        found=store.sort.catalog(account,limit=prefix,query=query.strip())
        rows.extend(found['photos']);total+=found['total'];result['albums'].append(found['sort_album'])
    albums=vault.list(account,session)
    for album in albums:
        if not album['unlocked'] or album.get('deleted'):continue
        try:
            found=vault.catalog(account,session,album['id'],query=query.strip(),limit=prefix)
        except PhotoError as error:
            if error.status not in (404,423):raise
            album['unlocked']=False;album['photo_count']=0
            album['permissions']=dict.fromkeys(album['permissions'],False)
            continue
        rows.extend(found['photos']);total+=found['total'];favorites.update(found['favorites'])
    rows.sort(key=lambda item:item['added'],reverse=True)
    if focus:
        index=next((index for index,item in enumerate(rows) if item['id']==focus),None)
        if index is not None:offset=index//limit*limit
    result.update(photos=rows[offset:offset+limit],total=total,offset=offset,
                  has_more=offset+limit<total,favorites=list(favorites),private_albums=albums)
    result['limits']={key:store.config()[key] for key in ('max_upload_mb','max_video_upload_mb','max_audio_upload_mb','max_cover_upload_mb','preview_size')}
    result['is_admin']=account['is_admin']
    return result
