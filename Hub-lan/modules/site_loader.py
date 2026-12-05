"""Для чтения реестра готовность всех сервисов к запуску не требуется."""
import sys
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[2] / 'Common'))
from common_config import PROJECT_ROOT, load_sites as common_load_sites

def load_sites(*, include_category_ids: bool = False):
    from modules.module_manager import module_files_available
    return [site for site in common_load_sites(include_category_ids=include_category_ids) if site.get('enabled', True)
            and ('hub_module' not in site or module_files_available(PROJECT_ROOT, site))]
