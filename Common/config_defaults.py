"""Начальные настройки для чистой установки без личных записей и путей действующей установки."""
from copy import deepcopy
from werkzeug.security import generate_password_hash
from config_catalog_defaults import SITES_DEFAULT, SERVICE_TITLES_DEFAULT

CHATLAN_CONFIG_DEFAULT = {
    'models_folder': '',
    'default_model': '',
    'llama_server': 'llama-server',
    'context_tokens': 8192,
    'response_tokens': 1024,
    'gpu_layers': 0,
    'devices': [],
    'gpu_split': [],
    'web_search': True,
}

# При восстановлении используются дефолты чистой сборки: пустые подключения, отключённый пример диска,
# стандартные карточки сервисов и админ по умолчанию. Настроенные значения сохраняются.
SERVICE_DEFAULTS = {
    "photolan": {"photo_folder": "", "trash_folder": "", "skip_trash": True, "min_free_disk_gb": 20, "max_upload_mb": 400, "max_cover_upload_mb": 100, "max_video_upload_mb": 6144, "max_audio_upload_mb": 400,
                 "video_cache_mb": 4096, "video_prepare_timeout_seconds": 200, "preview_size": 768,
                 "scan_interval_seconds": 300, "maintenance_interval_seconds": 300},
    "animelan": {"anime_folders": [], "hidden_folders": [], "ffprobe_path": "",
        "ffmpeg_path": "", "audio_cache_mb": 4096},
    "filmlan": {"film_folders": [], "hidden_folders": [], "ffprobe_path": "",
        "ffmpeg_path": "", "audio_cache_mb": 4096},
    "youtubelan": {"youtube_folders": [], "hidden_folders": [], "ffprobe_path": "",
        "ffmpeg_path": "", "audio_cache_mb": 4096},
    "musiclan": {
        "music_folder": "",
        "albums_folder": "",
        "artists_folder": "",
        "playlists_folder": "",
        "podcasts_books_folder": "",
        "extra_folders": [],
    },
    "sharelan": {"share_folder": "", "trash_folder": "", "max_total_gb": 0, "skip_trash": False},
    "zimlan": {"zim_folder": ""},
    "ttlan": {"tiktok_folders": []},
    "camlan": {
        "camera_mode": "STREAM",
        "camera_width": 1920,
        "camera_height": 1080,
        "camera_fps": 30,
        "jpeg_quality": 82,
        "detecter_folder": "",
        "continuous_recording_folder": "",
        "camera_archive_bindings": {},
        "save_before_seconds": 15,
        "save_after_seconds": 15,
        "max_records": 150,
        "motion_min_area": 3000,
        "motion_box_color": "#00FF00",
        "ip_cameras": [],
    },
}

CONFIG_DEFAULT = {
    service_id: deepcopy(SERVICE_DEFAULTS[service_id])
    for service_id in (
        "animelan",
        "filmlan",
        "youtubelan",
        "musiclan",
        "ttlan",
        "sharelan",
        "zimlan",
        "photolan",
    )
}

CAMLAN_CONFIG_DEFAULT = SERVICE_DEFAULTS['camlan']

LYDKA_CONFIG_DEFAULT = {
    "active_wheel_id": "main",
    "wheels": [
        {
            "id": "main",
            "name": "MAIN WHEEL",
            "choices": [],
        }
    ],
}

MUSICLAN_USER_CONFIG_DEFAULT = {
    'likes': {'schema_version': 2, 'tracks': [], 'shortcuts': []},
    'blacklist': [],
    'equalizer': {
        'enabled': True,
        'preamp_db': -3,
        'bands': {str(hz): 0 for hz in (31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000)},
    },
}

PHOTOLAN_USER_CONFIG_DEFAULT = {
    'favorites': [],
    'album_order': [],
    'trash': {'auto_cleanup_enabled': True, 'retention_days': 20},
}

SETTINGS_DEFAULT = {
    "domains": {},
    "hub": {
        "host": "0.0.0.0",
        "port": 666,
    },
    "network": {
        "server": "",
        "lan_prefix": "",
    },
    "pass": False,
    "startup_guard": {
        "file": "z.jpg",
        "size": 456427,
    },
    "ui": {
        "refresh_ms": 80,
        "favicon_interval_ms": 700,
    },
}

DRIVELAN_CONFIG_DEFAULT = {
    "roots": [],
    "default_root": "",
    "discover_host_drives": False,
    "max_upload_mb": 4096,
    "download_zip_threshold_mb": 30,
    "max_preview_mb": 300,
    "preview_text_kb": 512,
    "max_text_edit_kb": 2048,
    "read_only": False,
    "trash_folder": "",
    "skip_trash": True,
}

FINANCELAN_CONFIG_DEFAULT = {
    "company_name": 'ООО "ФИНАНСОВЫЙ ПРОЕБ"',
    "currency": "₽",
    "categories": [
        "Доход", "Еда", "Продукты", "Доставка еды", "Кафе",
        "Транспорт", "Такси", "Бензин", "Дом", "Коммуналка",
        "Аренда", "Ремонт", "Подписки", "Интернет", "Связь",
        "Развлечения", "Игры", "Кино", "Музыка", "Техника",
        "Компьютер", "Гаджеты", "Здоровье", "Аптека", "Врачи",
        "Одежда", "Подарки", "Животные", "Обучение", "Работа",
        "Налоги", "Кредиты", "Долги", "Накопления", "Инвестиции",
        "Путешествия", "Маркетплейсы", "Наличные", "Банк", "Прочее",
    ],
    "transactions": [],
    "subscriptions": [],
    "goals": [],
    "loans": [],
}

NOTELAN_CONFIG_DEFAULT = {
    "notes": [],
}

# Здесь только данные TT для конкретного аккаунта. Общие папки медиа остаются в config.json.
TTLAN_USER_CONFIG_DEFAULT = {"likes": [], "blacklist": []}
DRIVELAN_USER_CONFIG_DEFAULT = {"taskbar_pins": []}

WHOLAN_CONFIG_DEFAULT = {
    "scan_interval_seconds": 30,
    "subnets": [],
    "registered_devices": [],
    "unregistered_devices": [],
    "deleted_devices": [],
}

INFOLAN_CONFIG_DEFAULT = {
    "wakelan": {"devices": []},
    "clients": {},
    "agents": {},
    "server": {"disks": [], "agent_port": 669, "disk_usage_graph": False,
               "disk_health_interval_seconds": 36000, "disk_health_autostart": False},
}

INFOLAN_DISK_HEALTH_DEFAULT = {"signature": "", "checked_at": 0, "disks": []}

HOMELAN_ZIGBEE_DEFAULT = {"enabled": False, "host": "", "port": 1883,
    "base_topic": "zigbee2mqtt", "tls": False, "health_interval": 30, "health_timeout": 90}
HOMELAN_LAN_DEFAULT = {"poll_interval": 5, "button_poll_interval": 0.2, "timeout": 2, "discovery_port": 668, "device_http_port": 667}
HOMELAN_PROCESS_DEFAULT = {"mode": "external", "executable": "", "arguments": [], "cwd": "",
    "startup_timeout": 90, "restart_initial": 2, "restart_max": 60, "stable_seconds": 120, "environment": {}}
HOMELAN_UPDATES_DEFAULT = {"enabled": False, "automatic": False, "root": "", "active_slot": "", "target": "",
    "health_seconds": 10, "health_timeout": 180, "releases": [],
    "bundled_release": "linux-x64-z2m-2_14_1-mosquitto-2_0_22"}
HOMELAN_CONFIG_DEFAULT = {
    "schema_version": 1, "rooms": [], "devices": [], "zigbee_removed": {},
    "installation": {"requested": False, "coordinator": "", "coordinator_port": 6638},
    "integrations": {"zigbee": HOMELAN_ZIGBEE_DEFAULT, "lan": HOMELAN_LAN_DEFAULT}, "profiles": {}, "scenarios": [], "graphs": [], "api_sources": [],
    "supervisor": {"broker": HOMELAN_PROCESS_DEFAULT, "zigbee": HOMELAN_PROCESS_DEFAULT},
    "updates": HOMELAN_UPDATES_DEFAULT,
}
HOMELAN_RUNTIME_DEFAULT = {"schema_version": 1, "devices": {}, "commands": {},
    "scenario_runs": {}, "scenario_schedule": {}, "scenario_events": {}, "api_sources": {},
    "zigbee_pairing": {"must_close": False}}
HOMELAN_SECRETS_DEFAULT = {"schema_version": 1, "mqtt": {"username": "", "password": ""},
                           "device_tokens": {}, "api_headers": {},
                           "alerts": {"servers": []}}
# Отдельные файлы конфигурации. Адаптеры по-прежнему используют представление HOMELAN_CONFIG_DEFAULT.
HOMELAN_SETTINGS_DEFAULT = {key: deepcopy(value) for key, value in HOMELAN_CONFIG_DEFAULT.items()
    if key not in {'rooms', 'devices', 'profiles', 'zigbee_removed', 'scenarios', 'graphs', 'api_sources', 'firebase'}}
HOMELAN_SETTINGS_DEFAULT['storage_version'] = 2
HOMELAN_DEVICES_DEFAULT = {'schema_version': 1, 'devices': [], 'profiles': {}, 'zigbee_removed': {}}
HOMELAN_ROOMS_DEFAULT = {'schema_version': 1, 'rooms': []}
HOMELAN_SCENARIOS_DEFAULT = {'schema_version': 1, 'scenarios': [], 'graphs': [], 'api_sources': []}
# Встроен только документированный стартовый пароль. Каждый процесс вычисляет хеш с новой солью.
# При восстановлении заполняются недостающие поля. Хеш существующего администратора сохраняется.
HUB_ACCOUNTS_DEFAULT = {"schema_version": 1, "users": {
    "admin": {"user_id": "admin", "username": "admin",
              "password_hash": generate_password_hash("8==D"),
              "is_admin": True, "logout_disabled": False, "allowed_services": []}
}}
HUB_SESSIONS_DEFAULT = {"schema_version": 1, "sessions": {}, "generation": 0, "handoffs": {}}
HUB_RUNTIME_DEFAULT = {"started_projects": []}
BOARDLAN_DRAWING_DEFAULT = {"schema_version": 1, "generation": 0, "revision": 0, "strokes": []}
