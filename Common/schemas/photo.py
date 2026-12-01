from .fields import obj, text, integer, boolean, array, Field

CONFIG = obj({
    'photo_folder': text(default=''),
    'trash_folder': text(default=''),
    'skip_trash': boolean(default=True),
    'min_free_disk_gb': Field((int,float), default=20, minimum=0, maximum=1048576),
    'max_upload_mb': integer(default=400, minimum=1, maximum=1048576),
    'max_cover_upload_mb': integer(default=100, minimum=1, maximum=4096),
    'max_video_upload_mb': integer(default=6144, minimum=1, maximum=1048576),
    'max_audio_upload_mb': integer(default=400, minimum=1, maximum=1048576),
    'video_cache_mb': integer(default=4096, minimum=16, maximum=1048576),
    'video_prepare_timeout_seconds': integer(default=200, minimum=60, maximum=86400),
    'preview_size': integer(default=768, minimum=128, maximum=2048),
    'scan_interval_seconds': integer(default=300, minimum=10),
    'maintenance_interval_seconds': integer(default=300, minimum=10),
})
PERSONAL = obj({
    'favorites': array(text(nonempty=True), default=[], max_items=100000),
    'album_order': array(text(nonempty=True), default=[], max_items=10000, unique=lambda value:value),
    'trash': obj({'auto_cleanup_enabled': boolean(default=True),
                  'retention_days': integer(default=20, minimum=1, maximum=36500)}, default={}),
})
