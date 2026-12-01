"""Shared template values for links between independently served applications."""
from common_config import load_named_config
from service_addresses import service_url


def hub_port():
    return load_named_config("settings")["hub"]["port"]


def install_service_links(app):
    @app.context_processor
    def service_link_values():
        return {"hub_port": hub_port, "hub_url": lambda: service_url('hub', '/'),
                "service_url": service_url}
